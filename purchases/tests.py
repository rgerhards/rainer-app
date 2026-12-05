import base64
import shutil
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from .gmail import SENDER, GmailImportError, _matches_sender, sync_mailbox
from .models import GmailAttachment, GmailConnection, GmailProcessedMessage, Product, Receipt, ReceiptLine
from .parser import PdfExtractionError, extract_pdf_text, parse_netto, parse_receipt
from .services import (
    DIFFERENT_ORIGINAL,
    ReceiptInputError,
    assign_product,
    gmail_source_id,
    import_assisted_receipt,
    import_receipt,
    import_scanned_receipt,
    reparse_receipt,
)

BON_TEXT = """*** eBon ***
NETTO
Filiale 1000
WWW.NETTO-ONLINE.DE
                                    EUR
      2 x        1,99
Naturjoghurt 500g                   3,98 B
Rabatt: Naturjoghurt 500g           -0,20
Birnen Lose                        0,93 B
   0,466 kg x     1,99 EUR/kg
Einwegleergut 19%                   -0,25 A
Dosenpfand                         0,25 A
Rueckgabe Schokolade                -0,50 B
Rabatt                             -0,10
SUMME [3]                          4,11
Kartenzahlung EUR                   4,11
Datum        Uhrzeit
04.12.26     09:34
Filiale      Pos   Bed     Bon-Nr.
0001000      001   2345670012
"""

SECOND_TEXT = """*** eBon ***
NETTO
WWW.NETTO-ONLINE.DE
                                    EUR
Naturjoghurt 450g                   1,99 B
SUMME [1]                          1,99
Datum        Uhrzeit
05.12.26     09:34
Filiale      Pos   Bed     Bon-Nr.
0001000      001   234567  0013
"""


EDEKA_TEXT = """EDEKA
E-Center Beispielmarkt
Musterweg 99
12345 Musterstadt
EUR
Naturjoghurt 500g  1,99 € x 2  3,98 B
Apfelsaft              1,89 A
Flaschenpfand          0,25*A
LEERGUT EINW.ALLG.    -2,50*B
Rückgabe Schokolade   -0,50 B
Posten: 6
SUMME € 3,12
EC-Cash € 3,12
-K-U-N-D-E-N-B-E-L-E-G-
E-Center Beispielmarkt
Datum 04.12.26 09:34 Uhr
"""

EDEKA_REFUND_TEXT = EDEKA_TEXT.replace(
    EDEKA_TEXT.split("EUR\n", 1)[1].split("Posten:", 1)[0],
    "LEERGUT EINW.ALLG.    -2,50*B\n",
).replace("Posten: 6", "Posten: 1").replace("3,12", "-2,50")


def synthetic_pdf(text):
    line_stream = []
    for line in text.splitlines():
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        line_stream.append(f"({escaped}) Tj T*")
    stream = ("BT /F1 10 Tf 12 TL 35 765 Td\n" + "\n".join(line_stream) + "\nET\n").encode("ascii")
    pdf_objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ]
    document = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(pdf_objects, start=1):
        offsets.append(len(document))
        document.extend(b"%d 0 obj\n%s\nendobj\n" % (index, obj))
    xref_offset = len(document)
    document.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        document.extend(b"%010d 00000 n \n" % offset)
    document.extend(b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref_offset)
    return bytes(document)


class NettoParserTests(SimpleTestCase):
    def test_gmail_extraction_notice_and_first_page_marker(self):
        wrapped = (
            "The inline attachment extraction is incomplete. Use extraction_file_uri for the complete "
            "content and images as JSON, or file_uri for the original attachment.\n\n"
            "<PARSED TEXT FOR PAGE: 1 / 1>\n\n" + BON_TEXT
        )
        self.assertTrue(parse_netto(wrapped).is_netto)
        self.assertFalse(parse_netto(wrapped.replace("PAGE: 1 / 1", "PAGE: 2 / 2")).is_netto)
        self.assertFalse(parse_netto("Arbitrary preamble\n" + BON_TEXT).is_netto)

    def test_identifies_issuer_from_header_variants(self):
        body = SECOND_TEXT.split("WWW.NETTO-ONLINE.DE\n", 1)[1]
        for header in (
            "*** eBon ***\nNETTO\nFiliale 3315\nWWW.NETTO-ONLINE.DE",
            "*** eBon *** NETTO Filiale 3315 WWW.NETTO-ONLINE.DE",
            "NETTO\nWWW.NETTO-ONLINE.DE",
            "Netto Marken-Discount",
        ):
            with self.subTest(header=header):
                parsed = parse_netto(header + "\n" + body)
                self.assertTrue(parsed.is_netto)
                self.assertEqual(parsed.review_reasons, [])

    def test_product_and_footer_mentions_do_not_identify_issuer(self):
        text = SECOND_TEXT.replace("\nNETTO\n", "\nAnderer Händler\n").replace(
            "Naturjoghurt", "Netto Naturjoghurt",
        )
        parsed = parse_netto(text + "\nNETTO\nWWW.NETTO-ONLINE.DE\n")
        self.assertFalse(parsed.is_netto)
        self.assertIn("Händler im Belegkopf nicht eindeutig erkannt.", parsed.review_reasons)

    def test_amount_asterisk_before_tax_letter_reconciles(self):
        text = SECOND_TEXT.replace("Naturjoghurt 450g                   1,99 B", "\n".join((
            "Traeg.voll 12x0,7/0,75l   6,60* A",
            "Knotenbeutel             0,02* A",
            "Meine Familie und ich    3,90* B",
        ))).replace("SUMME [1]                          1,99", "SUMME [3]   10,52")
        parsed = parse_netto(text)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.total, Decimal("10.52"))
        self.assertEqual([line.amount for line in parsed.lines], [Decimal("6.60"), Decimal("0.02"), Decimal("3.90")])
        self.assertIn("6,60* A", parsed.lines[0].source_text)

    def test_positions_reconcile_and_discount_attribution_has_provenance(self):
        parsed = parse_netto(BON_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.total, Decimal("4.11"))
        self.assertEqual(parsed.receipt_number, "1000/001/0012")
        self.assertEqual(parsed.purchase_date.isoformat(), "2026-12-04")
        product, discount, weighed, deposit_return, deposit, returned, basket = parsed.lines
        self.assertEqual((product.quantity, product.pack_size, product.pack_unit), (2, 500, "g"))
        self.assertEqual(product.discount_amount, Decimal("-0.20"))
        self.assertTrue(product.discounted)
        self.assertIn("2 x", product.source_text)
        self.assertEqual(discount.kind, ReceiptLine.Kind.DISCOUNT)
        self.assertEqual((weighed.quantity, weighed.quantity_unit), (Decimal(".466"), "kg"))
        self.assertIn("EUR/kg", weighed.source_text)
        self.assertEqual((deposit_return.kind, deposit.kind), (ReceiptLine.Kind.DEPOSIT, ReceiptLine.Kind.DEPOSIT))
        self.assertEqual(returned.kind, ReceiptLine.Kind.RETURN)
        self.assertEqual(basket.kind, ReceiptLine.Kind.DISCOUNT)

    def test_bad_total_and_unknown_zero_value_position_remain_reviewable(self):
        mismatch = parse_netto(BON_TEXT.replace("SUMME [3]                          4,11", "SUMME [3] 4,12"))
        unknown = parse_netto(BON_TEXT.replace("SUMME", "unbekannte Position\nSUMME"))
        self.assertTrue(mismatch.review_reasons)
        self.assertTrue(unknown.review_reasons)

    @skipUnless(all(shutil.which(x) for x in ("prlimit", "bwrap", "pdftotext")), "PDF-Sandbox fehlt")
    def test_sandbox_extracts_real_pdf(self):
        text = extract_pdf_text(synthetic_pdf(BON_TEXT))
        parsed = parse_netto(text)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.total, Decimal("4.11"))


class EdekaParserTests(SimpleTestCase):
    def test_scanned_layout_reconciles_and_keeps_source_lines(self):
        parsed = parse_receipt(EDEKA_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.merchant, Receipt.Merchant.EDEKA)
        self.assertEqual(parsed.branch, "E-Center Beispielmarkt, Musterweg 99, 12345 Musterstadt")
        self.assertEqual(parsed.purchase_date.isoformat(), "2026-12-04")
        self.assertEqual(parsed.receipt_number, "")
        self.assertEqual(parsed.total, Decimal("3.12"))
        yogurt, juice, deposit, refund, returned = parsed.lines
        self.assertEqual(yogurt.quantity, 2)
        self.assertEqual(yogurt.unit_price, Decimal("1.99"))
        self.assertEqual(yogurt.description, "Naturjoghurt 500g")
        self.assertEqual(EDEKA_TEXT.splitlines()[yogurt.source_start - 1], yogurt.source_text)
        self.assertEqual((deposit.kind, deposit.amount), (ReceiptLine.Kind.DEPOSIT, Decimal("0.25")))
        self.assertEqual((refund.kind, refund.amount), (ReceiptLine.Kind.DEPOSIT, Decimal("-2.50")))
        self.assertEqual((returned.kind, returned.amount), (ReceiptLine.Kind.RETURN, Decimal("-0.50")))

    def test_negative_receipt_is_valid_and_count_errors_need_review(self):
        refund = parse_receipt(EDEKA_REFUND_TEXT)
        self.assertEqual(refund.review_reasons, [])
        self.assertEqual(refund.total, Decimal("-2.50"))
        self.assertTrue(parse_receipt(EDEKA_TEXT.replace("x 2", "x 3")).review_reasons)
        self.assertTrue(parse_receipt(EDEKA_TEXT.replace("x 2", "x O")).review_reasons)
        self.assertTrue(parse_receipt(EDEKA_TEXT.replace("SUMME € 3,12", "SUMME € 3,13")).review_reasons)

    def test_footer_or_product_mentions_do_not_attribute_merchant(self):
        text = EDEKA_TEXT.replace("EDEKA\nE-Center Beispielmarkt\n", "Anderer Händler\n", 1)
        parsed = parse_receipt(text.replace("Apfelsaft", "EDEKA Apfelsaft"))
        self.assertEqual(parsed.merchant, "")
        self.assertEqual(parsed.branch, "")
        self.assertTrue(parsed.review_reasons)


class ReceiptImportTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("test-owner")

    @patch("purchases.services.extract_pdf_text", return_value=BON_TEXT)
    def test_file_duplicates_and_potential_duplicate_receipt_numbers(self, extract):
        first, created = import_receipt(self.owner, "tagesbon.pdf", b"%PDF-1.4 test document")
        repeat, again = import_receipt(self.owner, "anderer-name.pdf", b"%PDF-1.4 test document")
        self.assertEqual(first.pk, repeat.pk)
        self.assertTrue(created)
        self.assertFalse(again)
        self.assertTrue(first.reconciled)
        self.assertEqual(first.merchant, Receipt.Merchant.NETTO)
        self.assertEqual(first.merchant_source, Receipt.ParseSource.PDF)
        self.assertEqual(first.branch, "Filiale 1000")
        self.assertEqual(first.gmail_sender, "")
        self.assertEqual(extract.call_count, 1)
        possible, created = import_receipt(self.owner, "neuer-export.pdf", b"%PDF-1.4 second export")
        self.assertTrue(created)
        self.assertEqual(possible.status, Receipt.Status.REVIEW)
        self.assertIn("Bonkennung", possible.review_reason)

    def test_assisted_idempotency_and_original_attachment(self):
        first, created = import_assisted_receipt(self.owner, "tagesbon.pdf", BON_TEXT, "message-1/part-2")
        self.assertTrue(created)
        self.assertFalse(first.has_pdf)
        self.assertEqual(first.merchant, Receipt.Merchant.NETTO)
        self.assertEqual(first.merchant_source, Receipt.ParseSource.ASSISTED)
        self.assertEqual(first.gmail_sender, "")
        replay, created = import_assisted_receipt(
            self.owner, "tagesbon.pdf", BON_TEXT, "message-1/part-2", data=b"%PDF-1.4 test document"
        )
        self.assertEqual(replay.pk, first.pk)
        self.assertFalse(created)
        self.assertTrue(replay.has_pdf)
        self.assertTrue(replay.reconciled)
        self.assertEqual(replay.merchant_source, Receipt.ParseSource.ASSISTED)
        repeated_file, created = import_receipt(self.owner, "tagesbon.pdf", b"%PDF-1.4 test document")
        self.assertFalse(created)
        self.assertEqual(repeated_file.pk, first.pk)

    @patch("purchases.services.extract_pdf_text", return_value=SECOND_TEXT)
    def test_conflicting_assisted_replay_and_stale_reparse_keep_authoritative_pdf(self, extract):
        source_id = gmail_source_id("msg", "Netto_Kassenbon_TEST.pdf")
        stale, _ = import_assisted_receipt(self.owner, "test.pdf", BON_TEXT, source_id)
        with self.assertRaises(ReceiptInputError):
            import_assisted_receipt(self.owner, "test.pdf", SECOND_TEXT, source_id)
        current, created = import_receipt(
            self.owner, "test.pdf", b"%PDF-1.4 example", assisted_source_id=source_id,
        )
        self.assertFalse(created)
        self.assertEqual(current.pk, stale.pk)
        reparsed = reparse_receipt(stale)
        self.assertEqual(reparsed.parse_source, Receipt.ParseSource.PDF)
        self.assertEqual(reparsed.merchant_source, Receipt.ParseSource.PDF)
        self.assertEqual(reparsed.total, Decimal("1.99"))
        self.assertEqual(extract.call_count, 2)
        same, created = import_assisted_receipt(self.owner, "test.pdf", BON_TEXT, source_id)
        self.assertFalse(created)
        self.assertEqual(same.total, Decimal("1.99"))
        with self.assertRaises(ReceiptInputError):
            import_assisted_receipt(self.owner, "test.pdf", SECOND_TEXT, source_id)

    @patch("purchases.services.extract_pdf_text", return_value=BON_TEXT.replace("\nNETTO\n", "\nUnbekannt\n"))
    def test_netto_filename_without_issuer_is_reviewable(self, extract):
        filename = "Netto_Kassenbon_TEST.pdf"
        receipt, _ = import_receipt(self.owner, filename, b"%PDF-1.4 example")
        self.assertEqual(receipt.status, Receipt.Status.REVIEW)
        self.assertIn("Händler im Belegkopf", receipt.review_reason)
        self.assertEqual(receipt.merchant, "")
        self.assertEqual(receipt.merchant_source, "")
        self.assertEqual(receipt.gmail_sender, "")

    def test_scan_repeat_and_conflict_preserve_original_evidence(self):
        data = b"%PDF-1.4 synthetic scan original"
        receipt, created = import_scanned_receipt(self.owner, "scan.pdf", EDEKA_TEXT, "scan-001", data)
        self.assertTrue(created)
        self.assertTrue(receipt.reconciled)
        self.assertEqual(receipt.merchant_source, Receipt.ParseSource.SCAN)
        self.assertEqual(receipt.parse_source, Receipt.ParseSource.SCAN)
        self.assertEqual(receipt.gmail_sender, "")
        self.assertEqual(bytes(receipt.pdf), data)
        self.assertEqual(receipt.original_text, EDEKA_TEXT)
        repeat, created = import_scanned_receipt(self.owner, "scan.pdf", EDEKA_TEXT, "scan-001", data)
        self.assertEqual(repeat.pk, receipt.pk)
        self.assertFalse(created)
        with self.assertRaises(ReceiptInputError):
            import_scanned_receipt(self.owner, "scan.pdf", EDEKA_REFUND_TEXT, "scan-001", data)
        reparsed = reparse_receipt(receipt)
        self.assertTrue(reparsed.reconciled)
        self.assertEqual(reparsed.merchant_source, Receipt.ParseSource.SCAN)
        possible_copy, _ = import_scanned_receipt(self.owner, "scan.txt", EDEKA_TEXT, "scan-002")
        self.assertEqual(possible_copy.status, Receipt.Status.REVIEW)

    @patch("purchases.services.extract_pdf_text", side_effect=PdfExtractionError("Keine Textschicht."))
    def test_transcription_enriches_existing_pdf_without_text_layer(self, extract):
        data = b"%PDF-1.4 synthetic scan original"
        uploaded, _ = import_receipt(self.owner, "scan.pdf", data)
        self.assertEqual(uploaded.status, Receipt.Status.REVIEW)
        receipt, created = import_scanned_receipt(self.owner, "scan.pdf", EDEKA_TEXT, "scan-001", data)
        self.assertFalse(created)
        self.assertEqual(receipt.pk, uploaded.pk)
        self.assertEqual(receipt.merchant_source, Receipt.ParseSource.SCAN)
        self.assertTrue(receipt.reconciled)
        self.assertEqual(extract.call_count, 1)

    def test_product_aliases_are_merchant_scoped_with_explicit_cross_merchant_mapping(self):
        netto, _ = import_assisted_receipt(self.owner, "netto.pdf", BON_TEXT, "netto-source")
        edeka, _ = import_scanned_receipt(self.owner, "scan.txt", EDEKA_TEXT, "scan-001")
        netto_line = netto.lines.get(position=1)
        edeka_line = edeka.lines.get(position=1)
        self.assertEqual(netto_line.description, edeka_line.description)
        self.assertNotEqual(netto_line.product_id, edeka_line.product_id)
        assign_product(edeka_line, netto_line.product, remember=True)
        later, _ = import_scanned_receipt(
            self.owner, "scan2.txt", EDEKA_TEXT.replace("04.12.26", "05.12.26"), "scan-002",
        )
        self.assertEqual(later.lines.get(position=1).product_id, netto_line.product_id)
        self.assertEqual(
            reparse_receipt(netto).lines.get(position=1).product_id, netto_line.product_id,
        )

    def test_pack_size_comparison_preserves_confirmed_manual_assignment(self):
        undiscounted = BON_TEXT.replace("Rabatt: Naturjoghurt 500g           -0,20\n", "").replace("4,11", "4,31")
        original, _ = import_assisted_receipt(self.owner, "erster-bon.pdf", undiscounted, "first")
        latest, _ = import_assisted_receipt(self.owner, "zweiter-bon.pdf", SECOND_TEXT, "second")
        first_line = original.lines.get(position=1)
        latest_line = latest.lines.get(position=1)
        product = first_line.product
        self.assertNotEqual(product, latest_line.product)
        assign_product(latest_line, product, remember=True, pack_size=Decimal("450"), pack_unit="g")
        latest_line = reparse_receipt(latest).lines.get(position=1)
        self.assertEqual(latest_line.product, product)
        self.assertEqual(latest_line.price_per_pack, Decimal("1.99"))
        self.assertEqual(first_line.normalized_unit_price, Decimal("3.98"))
        self.assertEqual(latest_line.normalized_unit_price.quantize(Decimal(".01")), Decimal("4.42"))
        delta = (latest_line.normalized_unit_price / first_line.normalized_unit_price - 1) * 100
        self.assertEqual(delta.quantize(Decimal(".1")), Decimal("11.1"))

    def test_owner_scope_and_non_product_remapping(self):
        receipt, _ = import_assisted_receipt(self.owner, "test.pdf", BON_TEXT, "one")
        stranger = get_user_model().objects.create_user("another-owner")
        product = Product.objects.create(owner=stranger, name="Unrelated")
        with self.assertRaises(ValueError):
            assign_product(receipt.lines.get(position=1), product)
        with self.assertRaises(ValueError):
            assign_product(receipt.lines.get(position=2), None)


class GmailImportTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user("test-owner")
        self.connection = GmailConnection.objects.create(
            owner=owner, mailbox="example@example.invalid", encrypted_credentials=b"placeholder"
        )

    def test_matches_only_a_single_exact_from_address(self):
        self.assertTrue(_matches_sender([{"name": "From", "value": f"Netto <{SENDER.upper()}>"}]))
        for sender in (f"{SENDER}, other@example.invalid", f"Netto <{SENDER}.example.invalid>"):
            with self.subTest(sender=sender):
                self.assertFalse(_matches_sender([{"name": "From", "value": sender}]))
        self.assertFalse(_matches_sender([{"name": "From", "value": SENDER}] * 2))

    @patch("purchases.gmail._credentials")
    @patch("purchases.gmail.AuthorizedSession")
    @patch("purchases.services.extract_pdf_text", return_value=BON_TEXT)
    @patch("purchases.gmail._api_get")
    def test_pagination_incremental_retry_and_dedup(self, get, extractor, session, credentials):
        data = b"%PDF-1.4 example"
        encoded = base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
        fail_once = True
        calls = []

        def fake_api(_session, path, _deadline, params=None):
            nonlocal fail_once
            calls.append((path, params))
            if path == "messages":
                if params.get("pageToken"):
                    return {"messages": [{"id": "second"}]}
                return {"messages": [{"id": "first"}], "nextPageToken": "next"}
            if path == "messages/second" and fail_once:
                fail_once = False
                raise GmailImportError("Simulierter Verbindungsfehler")
            return {"payload": {
                "headers": [{"name": "From", "value": "Netto <info@kundenkonto.netto-online.de>"}],
                "parts": [
                    {"partId": "0", "mimeType": "text/plain", "filename": "", "body": {}},
                    {
                        "partId": "1", "mimeType": "application/pdf", "filename": "Netto_Kassenbon_TEST.pdf",
                        "body": {"size": len(data), "data": encoded},
                    },
                ],
            }}

        get.side_effect = fake_api
        with self.assertRaises(GmailImportError):
            sync_mailbox(self.connection)
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.cursor)
        self.assertEqual(Receipt.objects.count(), 1)
        calls.clear()
        self.assertEqual(sync_mailbox(self.connection), (0, 0))
        self.assertNotIn("messages/first", [path for path, _ in calls])
        self.assertEqual(GmailAttachment.objects.count(), 2)
        self.assertEqual(Receipt.objects.count(), 1)
        receipt = Receipt.objects.get()
        self.assertEqual(receipt.gmail_sender, SENDER)
        self.assertEqual(receipt.merchant, Receipt.Merchant.NETTO)
        self.assertEqual(receipt.merchant_source, Receipt.ParseSource.PDF)
        self.assertEqual(extractor.call_count, 1)
        self.connection.refresh_from_db()
        self.assertIsNotNone(self.connection.last_success)
        calls.clear()
        self.assertEqual(sync_mailbox(self.connection), (0, 0))
        self.assertIn(" after:", calls[0][1]["q"])
        self.assertEqual([path for path, _ in calls], ["messages", "messages"])

    def _duplicate_name_payload(self):
        def part(number):
            data = f"%PDF-1.4 test document {number}".encode("ascii")
            return {
                "partId": str(number), "mimeType": "application/pdf", "filename": "Netto_Kassenbon_TEST.pdf",
                "body": {"size": len(data), "data": base64.urlsafe_b64encode(data).decode("ascii")},
            }

        payload = {
            "headers": [{"name": "From", "value": "Netto <info@kundenkonto.netto-online.de>"}],
            "parts": [part(1), part(2)],
        }
        return lambda _session, path, _deadline, _params=None: (
            {"messages": [{"id": "duplicate-names"}]} if path == "messages" else {"payload": payload}
        )

    @patch("purchases.gmail._credentials")
    @patch("purchases.gmail.AuthorizedSession")
    @patch("purchases.services.extract_pdf_text", side_effect=[BON_TEXT, SECOND_TEXT])
    @patch("purchases.gmail._api_get")
    def test_same_filename_uses_part_id_and_legacy_chat_receipt_remains_review(self, get, extract, session, auth):
        get.side_effect = self._duplicate_name_payload()
        filename = "Netto_Kassenbon_TEST.pdf"
        message = "duplicate-names"
        owner = self.connection.owner
        legacy_id = gmail_source_id(message, filename)
        first_id = gmail_source_id(message, filename, "1")
        second_id = gmail_source_id(message, filename, "2")
        legacy, _ = import_assisted_receipt(owner, filename, BON_TEXT, legacy_id)
        other, _ = import_assisted_receipt(owner, filename, SECOND_TEXT, second_id)
        self.assertEqual(legacy.status, Receipt.Status.CONFIRMED)

        self.assertEqual(sync_mailbox(self.connection), (1, 0))
        legacy.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(reparse_receipt(legacy).status, Receipt.Status.REVIEW)
        self.assertIn("MIME-Teilkennung", legacy.review_reason)
        self.assertFalse(legacy.has_pdf)
        self.assertTrue(other.has_pdf)
        self.assertEqual(other.parse_source, Receipt.ParseSource.PDF)
        first = Receipt.objects.get(assisted_source_id=first_id)
        self.assertTrue(first.has_pdf)
        self.assertEqual(first.total, Decimal("4.11"))
        self.assertEqual(Receipt.objects.filter(status=Receipt.Status.CONFIRMED).count(), 2)
        self.assertEqual(GmailAttachment.objects.filter(receipt__isnull=False).count(), 2)
        self.assertEqual(sync_mailbox(self.connection, full=True), (0, 0))
        self.assertEqual(extract.call_count, 2)
        self.assertEqual(Receipt.objects.count(), 3)
        with self.assertRaises(ReceiptInputError):
            import_assisted_receipt(owner, filename, BON_TEXT, legacy_id, data=b"%PDF-1.4 test document 1")

    @patch("purchases.gmail._credentials")
    @patch("purchases.gmail.AuthorizedSession")
    @patch("purchases.services.extract_pdf_text", side_effect=[BON_TEXT, SECOND_TEXT])
    @patch("purchases.gmail._api_get")
    def test_full_sync_recovers_record_rejected_by_legacy_filename_identity(self, get, extract, session, auth):
        get.side_effect = self._duplicate_name_payload()
        filename = "Netto_Kassenbon_TEST.pdf"
        message = "duplicate-names"
        first, _ = import_receipt(
            self.connection.owner, filename, b"%PDF-1.4 test document 1",
            assisted_source_id=gmail_source_id(message, filename),
        )
        GmailProcessedMessage.objects.create(connection=self.connection, message_id=message)
        GmailAttachment.objects.create(
            connection=self.connection, message_id=message, part_id="1", receipt=first,
        )
        rejected = GmailAttachment.objects.create(
            connection=self.connection, message_id=message, part_id="2", rejection=DIFFERENT_ORIGINAL,
        )
        self.assertEqual(sync_mailbox(self.connection), (0, 0))
        self.assertEqual(sync_mailbox(self.connection, full=True), (1, 0))
        first.refresh_from_db()
        self.assertEqual(first.gmail_sender, SENDER)
        rejected.refresh_from_db()
        self.assertEqual(rejected.rejection, "")
        self.assertEqual(rejected.receipt.total, Decimal("1.99"))
        self.assertEqual(Receipt.objects.filter(status=Receipt.Status.CONFIRMED).count(), 2)
        with self.assertRaises(ReceiptInputError):
            import_assisted_receipt(
                self.connection.owner, filename, BON_TEXT, gmail_source_id(message, filename),
            )
