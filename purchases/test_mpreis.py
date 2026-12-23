from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account

from .models import Receipt
from .parser import parse_receipt
from .services import import_scanned_receipt, reparse_receipt


MPREIS_TEXT = """MPREIS Warenvertriebs GmbH
6176 Völs, Landesstraße 16
Filiale MPREIS 8123
6020 Innsbruck, Musterweg 1
Verkaufsbon Menge EH Preis Wert S
Laugenbrötchen 3er 1,39 B
Laugenstange 2 ST 0,49 0,98 B
Sonnensemmel 2 ST 0,23 0,46 H
Chilliwurzerl 1 ST 3,49 3,49 B
Alpq prick. 6x1,5l 1 TY 5,10 5,10 A
+ Pfandgebinde 1 TY 1,50 1,50*J
ENDSUMME 12,92 €
KARTENZAHLUNG EUR 12,92
Visa Credit
Steuern NETTO MWST BRUTTO
J 0,0% 1,50 0,00 1,50
B 10,0% 5,33 0,53 5,86
A 20,0% 4,25 0,85 5,10
H 4,9% 0,44 0,02 0,46
4 Tiroler Produkt(e) für € 9,05
FIL/KAS/BON DATUM ZEIT BED/GL
8123/101/001234 10.04.25 10:50 12345/01"""


class MpreisParserTests(SimpleTestCase):
    def test_branch_date_amounts_and_deposit(self):
        for store in ("8123", "8234"):
            text = MPREIS_TEXT.replace("8123", store)
            if store == "8234":
                text = text.replace("8234\n", "8234 Tel.: +43 1234\n").replace("ENDSUMME", "----------\nENDSUMME")
            parsed = parse_receipt(text)
            self.assertEqual(parsed.review_reasons, [])
            self.assertEqual(parsed.purchase_date, date(2025, 4, 10))
            self.assertEqual(parsed.receipt_number, f"{store}/101/001234")
            self.assertIn("6020 Innsbruck", parsed.branch)
            self.assertEqual(len(parsed.lines), 6)
            self.assertEqual(parsed.lines[1].quantity, 2)
            self.assertEqual(parsed.lines[1].unit_price, Decimal("0.49"))
            self.assertEqual(parsed.lines[4].pack_size, 9)
            self.assertEqual(parsed.lines[5].kind, "deposit")
            self.assertEqual(parsed.lines[5].amount, Decimal("1.50"))

    def test_uncertain_transcriptions_require_review(self):
        for before, after in (
            ("8123/101", "8222/101"), ("0,49", "0,44"), ("2 ST", "2 XX"),
            ("5,86", "5,85"), ("EUR 12,92", "EUR 12,93"), ("12,92 €", "12,93 €"),
            ("10.04.25", "31.04.25"), ("Filiale MPREIS", "Filiale"),
        ):
            with self.subTest(before=before):
                self.assertTrue(parse_receipt(MPREIS_TEXT.replace(before, after)).review_reasons)


class MpreisImportTests(TestCase):
    def test_scan_is_confirmed_and_can_be_selected_by_merchant(self):
        owner = get_user_model().objects.create_user("test-mpreis")
        account = Account.objects.create(user=owner)
        receipt, created = import_scanned_receipt(owner, "scan.txt", MPREIS_TEXT, "sample-mpreis")
        self.assertTrue(created)
        self.assertTrue(receipt.reconciled)
        self.assertEqual(receipt.merchant_source, Receipt.ParseSource.SCAN)
        self.assertEqual(receipt.lines.first().product.aliases.first().merchant, Receipt.Merchant.MPREIS)
        _, created = import_scanned_receipt(owner, "scan.txt", MPREIS_TEXT, "sample-mpreis")
        self.assertFalse(created)
        self.assertEqual(receipt.lines.last().description, "Pfandgebinde")

        Receipt.objects.filter(pk=receipt.pk).update(merchant="", merchant_source="")
        refreshed = reparse_receipt(receipt)
        self.assertEqual(refreshed.merchant, Receipt.Merchant.MPREIS)
        self.assertEqual(refreshed.pk, receipt.pk)
        self.assertTrue(refreshed.reconciled)

        self.client.force_login(owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        overview = reverse("purchases:overview")
        month = {"monat": "2025-04"}
        response = self.client.get(overview, month)
        self.assertEqual(response.context["summary"]["count"], 0)
        response = self.client.get(overview, {**month, "haendler": "mpreis"})
        self.assertContains(response, "Nur MPREIS")
        self.assertEqual(receipt.total, Decimal("12.92"))
        self.assertEqual(response.context["summary"]["amount"], Decimal("11.42"))
        self.assertEqual(response.context["summary"]["deposit_paid"], Decimal("1.50"))
        self.assertEqual([row["receipt"].pk for row in response.context["receipt_rows"]], [receipt.pk])
