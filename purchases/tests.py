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


NETTO_PAPER_TEXT = """Netto Marken-Discount
WWW.NETTO-ONLINE.DE
EUR
   2 x 2,10
Joghurt 250g                    4,20 B
Mopro_Rabatt                   -0,40
SUMME [2]                       3,80
Kartenzahlung                   3,80
Datum 15.10.2026 10:11 Uhr
SUMME € 3,80
1234  002  0123  90123456  10:11  15.10.26
"""

REWE_TEXT = """REWE Markt GmbH
Musterweg 99
12345 Musterstadt
EUR
Naturjoghurt 500g              4,98 B
  2 Stk x 2,49
Kartoffeln 1kg                 3,69 A
  3 Stk x 1,23
-----------------------
SUMME EUR                       8,67
Kartenzahlung                   8,67
06.10.2026 14:29 Bon-Nr.:0123
Markt:2222 Kasse:8 Bed.:123456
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


ALDI_TEXT = """ALDI SÜD
Beispielstraße 7b
12345 Musterstadt
EUR
123456 Limonade 4x0,5l     2,36 B
4 x 0,25
12345678 Pfand            1,00 B
Einwegpfand              -0,25 B
234567 Milch 1l          1,09 A
345678 Wasser 0,75lx2    1,28 B
K-U-N-D-E-N-B-E-L-E-G
Kartenzahlung
Betrag 5,48 EUR
S u m m e                5,48
*1122 XY30/001/020 08.03.26 18:47
"""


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
    def test_full_crate_label_is_deposit(self):
        text = BON_TEXT.replace(
            "Dosenpfand                         0,25 A",
            "        2 x 3,30\nTraeg.voll 12x0,7/0,75l              6,60 A",
        ).replace("4,11", "10,46")
        parsed = parse_netto(text)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.total, Decimal("10.46"))
        crate = parsed.lines[4]
        self.assertEqual((crate.kind, crate.amount, crate.quantity, crate.unit_price), (
            ReceiptLine.Kind.DEPOSIT, Decimal("6.60"), Decimal("2"), Decimal("3.30"),
        ))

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

    def test_netto_gratis_offsets_the_immediately_preceding_product_at_the_same_price(self):
        text = SECOND_TEXT.replace("SUMME [1]                          1,99", "GRATIS -1,99 B\nSUMME [2] 0,00")
        parsed = parse_netto(text)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.total, Decimal("0.00"))
        product, discount = parsed.lines
        self.assertEqual(product.amount, Decimal("1.99"))
        self.assertEqual(product.discount_amount, Decimal("-1.99"))
        self.assertTrue(product.discounted)
        self.assertEqual((discount.kind, discount.amount), (ReceiptLine.Kind.DISCOUNT, Decimal("-1.99")))

    def test_netto_gratis_stays_separate_without_matching_adjacent_product(self):
        for rows, total in (
            ("GRATIS -1,99 B\nMusterware 1,99 B", "0,00"),
            ("Musterware 1,99 B\nGRATIS -0,99 B", "1,00"),
            ("Musterware 1,99 B\nAndere Ware 2,49 B\nGRATIS -1,99 B", "2,49"),
            ("Musterware 1,99 B\n\nGRATIS -1,99 B", "0,00"),
            ("Musterware 1,99 B\nGRATIS -1,99 B\nRabatt: Musterware -0,20\nAndere Ware 2,49 B", "2,29"),
        ):
            with self.subTest(rows=rows):
                text = SECOND_TEXT.replace("Naturjoghurt 450g                   1,99 B", rows).replace(
                    "SUMME [1]                          1,99", f"SUMME {total}",
                )
                parsed = parse_netto(text)
                self.assertEqual(parsed.review_reasons, [])
                self.assertTrue(any(line.kind == ReceiptLine.Kind.DISCOUNT for line in parsed.lines))
                self.assertFalse(any(line.discounted for line in parsed.lines))

    def test_bad_total_and_unknown_zero_value_position_remain_reviewable(self):
        mismatch = parse_netto(BON_TEXT.replace("SUMME [3]                          4,11", "SUMME [3] 4,12"))
        unknown = parse_netto(BON_TEXT.replace("SUMME", "unbekannte Position\nSUMME"))
        self.assertTrue(mismatch.review_reasons)
        self.assertTrue(unknown.review_reasons)

    def test_paper_bon_keeps_full_identity_and_validates_repeated_total(self):
        parsed = parse_receipt(NETTO_PAPER_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.branch, "Filiale 1234")
        self.assertEqual(parsed.receipt_number, "1234/002/90123456")
        self.assertEqual(parsed.purchase_date.isoformat(), "2026-10-15")
        self.assertEqual(parsed.total, Decimal("3.80"))
        dairy, discount = parsed.lines
        self.assertEqual((dairy.quantity, dairy.unit_price), (2, Decimal("2.10")))
        self.assertEqual(discount.kind, ReceiptLine.Kind.DISCOUNT)
        mismatch = parse_receipt(NETTO_PAPER_TEXT.replace("SUMME € 3,80", "SUMME € 3,81"))
        self.assertTrue(mismatch.review_reasons)
        conflicting_date = parse_receipt(NETTO_PAPER_TEXT.replace("Datum 15.10.", "Datum 16.10."))
        self.assertTrue(conflicting_date.review_reasons)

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


class ReweParserTests(SimpleTestCase):
    def test_paper_layout_preserves_line_amount_and_validates_trailing_quantity(self):
        parsed = parse_receipt(REWE_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.merchant, Receipt.Merchant.REWE)
        self.assertEqual(parsed.branch, "Markt 2222, Musterweg 99, 12345 Musterstadt")
        self.assertEqual(parsed.receipt_number, "2222/8/0123")
        self.assertEqual(parsed.purchase_date.isoformat(), "2026-10-06")
        self.assertEqual(parsed.total, Decimal("8.67"))
        yogurt, potatoes = parsed.lines
        self.assertEqual((yogurt.quantity, yogurt.unit_price, yogurt.amount), (2, Decimal("2.49"), Decimal("4.98")))
        self.assertEqual((potatoes.quantity, potatoes.unit_price, potatoes.amount), (3, Decimal("1.23"), Decimal("3.69")))
        self.assertEqual(
            yogurt.source_text, "\n".join(REWE_TEXT.splitlines()[yogurt.source_start - 1:yogurt.source_end]),
        )

    def test_mismatch_and_unattached_quantities_require_review(self):
        for malformed in (
            REWE_TEXT.replace("2 Stk x 2,49", "3 Stk x 2,49"),
            REWE_TEXT.replace("3 Stk x 1,23", "O Stk x 1,23"),
            REWE_TEXT.replace("EUR\n", "EUR\n2 Stk x 2,49\n", 1),
            REWE_TEXT.replace("SUMME EUR                       8,67", "SUMME EUR 8,68"),
        ):
            with self.subTest(malformed=malformed):
                self.assertTrue(parse_receipt(malformed).review_reasons)

    def test_other_issuer_or_ambiguous_register_does_not_confirm(self):
        unknown = parse_receipt(REWE_TEXT.replace("REWE Markt GmbH", "Anderer Händler") + "REWE Markt GmbH\n")
        self.assertEqual(unknown.merchant, "")
        self.assertTrue(unknown.review_reasons)
        conflicting = parse_receipt(REWE_TEXT + "Markt:2222 Kasse:9 Bed.:123456\n")
        self.assertTrue(conflicting.review_reasons)
        self.assertEqual(conflicting.receipt_number, "")


class AldiSuedParserTests(SimpleTestCase):
    def test_scanned_layout_keeps_sku_in_source_and_reconciles_deposits(self):
        parsed = parse_receipt(ALDI_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.merchant, Receipt.Merchant.ALDI_SUED)
        self.assertEqual(parsed.branch, "Beispielstraße 7b, 12345 Musterstadt")
        self.assertEqual(parsed.purchase_date.isoformat(), "2026-03-08")
        self.assertEqual(parsed.receipt_number, "XY30/001/020/1122")
        self.assertEqual(parsed.total, Decimal("5.48"))
        lemonade, deposit, refund, milk, water = parsed.lines
        self.assertEqual(lemonade.description, "Limonade 4x0,5l")
        self.assertEqual((lemonade.pack_size, lemonade.pack_unit), (2, "l"))
        self.assertEqual((deposit.quantity, deposit.unit_price, deposit.amount), (4, Decimal("0.25"), 1))
        self.assertEqual(deposit.source_text, "\n".join(ALDI_TEXT.splitlines()[5:7]))
        self.assertEqual((refund.kind, refund.amount), (ReceiptLine.Kind.DEPOSIT, Decimal("-0.25")))
        self.assertEqual((milk.pack_size, water.pack_size), (1, Decimal("1.50")))

    def test_mismatch_and_ambiguous_identity_require_review(self):
        for malformed in (
            ALDI_TEXT.replace("4 x 0,25", "3 x 0,25"),
            ALDI_TEXT.replace("S u m m e                5,48", "Summe 5,49"),
            ALDI_TEXT + "*2000 XY30/001/020 09.03.26 18:47\n",
        ):
            with self.subTest(malformed=malformed):
                self.assertTrue(parse_receipt(malformed).review_reasons)
        self.assertEqual(parse_receipt(ALDI_TEXT.replace("ALDI SÜD", "ALDI Nord")).merchant, "")


class ReceiptImportTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("test-owner")

    def test_aldi_scan_saves_confirmed_receipt_and_merchant_scoped_alias(self):
        receipt, created = import_scanned_receipt(self.owner, "scan.txt", ALDI_TEXT, "aldi-1")
        self.assertTrue(created)
        self.assertTrue(receipt.reconciled)
        self.assertEqual(receipt.merchant, Receipt.Merchant.ALDI_SUED)
        self.assertEqual(receipt.lines.first().product.aliases.first().merchant, Receipt.Merchant.ALDI_SUED)
        _, created = import_scanned_receipt(self.owner, "scan.txt", ALDI_TEXT, "aldi-1")
        self.assertFalse(created)

    def test_rewe_scan_keeps_merchant_evidence_and_reviews_same_market_register_and_bon(self):
        first, _ = import_scanned_receipt(self.owner, "scan.txt", REWE_TEXT, "rewe-1")
        self.assertTrue(first.reconciled)
        self.assertEqual(first.merchant, Receipt.Merchant.REWE)
        self.assertEqual(first.merchant_source, Receipt.ParseSource.SCAN)
        self.assertEqual(first.lines.first().product.aliases.first().merchant, Receipt.Merchant.REWE)
        copy, _ = import_scanned_receipt(
            self.owner, "copy.txt", REWE_TEXT.replace("Kartenzahlung", "EC-Zahlung"), "rewe-copy",
        )
        self.assertEqual(copy.status, Receipt.Status.REVIEW)
        self.assertIn("dieselbe Bonkennung für REWE", copy.review_reason)
        another_market, _ = import_scanned_receipt(
            self.owner, "another.txt", REWE_TEXT.replace("Markt:2222", "Markt:3333"), "rewe-2",
        )
        self.assertTrue(another_market.reconciled)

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
        review_lines = list(possible_copy.lines.values_list("pk", "description", "product_id"))
        with self.assertRaisesRegex(ReceiptInputError, "Die gespeicherten Daten bleiben erhalten"):
            reparse_receipt(possible_copy)
        self.assertEqual(
            list(possible_copy.lines.values_list("pk", "description", "product_id")), review_lines,
        )

    @patch("purchases.services.extract_pdf_text", return_value=BON_TEXT)
    def test_incomplete_reparse_preserves_confirmed_receipts_from_all_sources(self, extract):
        pdf, _ = import_receipt(self.owner, "beleg.pdf", b"%PDF-1.4 example")
        assisted, _ = import_assisted_receipt(self.owner, "beleg.txt", SECOND_TEXT, "assisted")
        scan, _ = import_scanned_receipt(self.owner, "beleg.txt", ALDI_TEXT, "scan")
        extract.return_value = BON_TEXT.replace("SUMME [3]                          4,11", "SUMME [3] 4,12")
        Receipt.objects.filter(pk=assisted.pk).update(original_text=SECOND_TEXT.replace("1,99 B", "1,98 B"))
        Receipt.objects.filter(pk=scan.pk).update(original_text="ALDI SÜD\nEinkauf 8,40\nSumme 8,40")

        for receipt in (pdf, assisted, scan):
            with self.subTest(source=receipt.parse_source):
                original = Receipt.objects.values().get(pk=receipt.pk)
                lines = list(receipt.lines.values())
                self.assertEqual(original["status"], Receipt.Status.CONFIRMED)
                self.assertTrue(lines)
                with self.assertRaisesRegex(ReceiptInputError, "Die gespeicherten Daten bleiben erhalten"):
                    reparse_receipt(receipt)
                self.assertEqual(Receipt.objects.values().get(pk=receipt.pk), original)
                self.assertEqual(list(receipt.lines.values()), lines)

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

    @patch("purchases.services.extract_pdf_text")
    def test_reparse_can_confirm_pdf_after_extraction_problem_is_fixed(self, extract):
        extract.side_effect = [PdfExtractionError("Keine Textschicht."), BON_TEXT]
        receipt, _ = import_receipt(self.owner, "beleg.pdf", b"%PDF-1.4 example")
        self.assertEqual(receipt.status, Receipt.Status.REVIEW)
        self.assertTrue(reparse_receipt(receipt).reconciled)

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

    def test_reparse_refuses_to_drop_a_manual_assignment_when_source_row_disappears(self):
        receipt, _ = import_assisted_receipt(self.owner, "beleg.pdf", BON_TEXT, "manual-row")
        line = receipt.lines.get(position=1)
        original_product = line.product
        assign_product(line, original_product)
        parsed = parse_netto(BON_TEXT)
        parsed.lines = parsed.lines[1:]

        with patch("purchases.services.parse_netto", return_value=parsed):
            with self.assertRaisesRegex(ReceiptInputError, "Die gespeicherten Daten bleiben erhalten"):
                reparse_receipt(receipt)

        line.refresh_from_db()
        self.assertEqual(line.product, original_product)
        self.assertEqual(line.description, "Naturjoghurt 500g")
        self.assertTrue(line.manual_assignment)

    def test_reparse_refuses_to_overwrite_a_manually_corrected_position(self):
        receipt, _ = import_assisted_receipt(self.owner, "beleg.pdf", BON_TEXT, "corrected-row")
        line = receipt.lines.get(position=1)
        line.description = "Manuell korrigierter Joghurt"
        line.save(update_fields=["description"])

        with patch("purchases.services.parse_netto", return_value=parse_netto(BON_TEXT)):
            with self.assertRaisesRegex(ReceiptInputError, "von der Neuauswertung ab"):
                reparse_receipt(receipt)

        line.refresh_from_db()
        self.assertEqual(line.description, "Manuell korrigierter Joghurt")

    def test_reparse_detects_duplicate_source_rows_before_deleting_existing_lines(self):
        receipt, _ = import_assisted_receipt(self.owner, "beleg.pdf", BON_TEXT, "duplicate-row")
        original_lines = list(receipt.lines.values_list("pk", "description", "product_id"))
        parsed = parse_netto(BON_TEXT)
        parsed.lines.append(parsed.lines[0])

        with patch("purchases.services.parse_netto", return_value=parsed):
            with self.assertRaisesRegex(ReceiptInputError, "von der Neuauswertung ab"):
                reparse_receipt(receipt)

        self.assertEqual(
            list(receipt.lines.values_list("pk", "description", "product_id")), original_lines,
        )

    def test_reparse_detects_duplicate_existing_source_keys_before_deleting_lines(self):
        receipt, _ = import_assisted_receipt(self.owner, "beleg.pdf", BON_TEXT, "duplicate-existing-key")
        first, second = list(receipt.lines.order_by("position"))[:2]
        second.source_start = first.source_start
        second.source_end = first.source_end
        second.source_text = first.source_text
        second.save(update_fields=["source_start", "source_end", "source_text"])
        original_lines = list(receipt.lines.values_list("pk", "source_start", "source_end", "source_text"))

        with patch("purchases.services.parse_netto", return_value=parse_netto(BON_TEXT)):
            with self.assertRaisesRegex(ReceiptInputError, "doppelte Quellenangaben"):
                reparse_receipt(receipt)

        self.assertEqual(
            list(receipt.lines.values_list("pk", "source_start", "source_end", "source_text")),
            original_lines,
        )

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

    @patch("purchases.gmail._credentials")
    @patch("purchases.gmail.AuthorizedSession")
    @patch("purchases.gmail._api_get")
    def test_payback_uses_latest_balance_even_after_redemption(self, get, session, credentials):
        def message(timestamp, points):
            html = f"Dein °Punktestand beträgt jetzt: {points} °P"
            return {"internalDate": str(timestamp), "payload": {
                "headers": [{"name": "From", "value": "PAYBACK Service <service@payback.de>"}],
                "mimeType": "multipart/alternative",
                "parts": [{"mimeType": "text/html", "body": {
                    "data": base64.urlsafe_b64encode(html.encode()).decode().rstrip("="),
                }}],
            }}

        get.side_effect = [
            {"messages": [{"id": "new"}, {"id": "old"}]}, message(2000, 14), message(1000, 12),
            {"messages": [{"id": "new"}, {"id": "redeemed"}]}, message(3000, 0),
        ]
        self.assertEqual(sync_mailbox(self.connection), (0, 0))
        self.assertIn("from:service@payback.de", get.call_args_list[0].args[3]["q"])
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.payback_points, 14)
        self.assertEqual(sync_mailbox(self.connection), (0, 0))
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.payback_points, 0)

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
        with self.assertRaisesRegex(ReceiptInputError, 'MIME-Teilkennung'):
            reparse_receipt(legacy)
        legacy.refresh_from_db()
        self.assertEqual(legacy.status, Receipt.Status.REVIEW)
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
