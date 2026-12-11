from datetime import date
from decimal import Decimal
import re

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Account

from .models import Receipt
from .parser import parse_receipt
from .services import import_scanned_receipt


COLOSSEO_TEXT = """Ristorante
COLOSSEO
Beispielstraße 52
D-12345 Musterstadt
Tel. 01234 - 987654
-------------------
Tisch: 4 Gast    Datum:09/04/2025 13:15
Rechnung Nr. 947
St.Nr. DE123456789    Manager
-------------------
 2 Pizza Funghi      8.00     16.00
-------------------
 1 Mineralwasser    2.50      2.50
-------------------
Netto 7.0%  14.95    enth.MwSt: 1.05
Netto 19.0%  2.10    enth.MwSt: 0.40
===================
Summe Eur 18.50
Bar 18.50
Arrivederci
"""


class ColosseoParserTests(SimpleTestCase):
    def test_colosseo_reads_date_invoice_items_and_total(self):
        parsed = parse_receipt(COLOSSEO_TEXT)
        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.merchant, Receipt.Merchant.COLOSSEO)
        self.assertEqual(parsed.branch, "Beispielstraße 52, D-12345 Musterstadt")
        self.assertEqual(parsed.purchase_date, date(2025, 4, 9))
        self.assertEqual(parsed.receipt_number, "947")
        self.assertEqual(parsed.total, Decimal("18.50"))
        pizza, water = parsed.lines
        self.assertEqual((pizza.description, pizza.quantity_unit), ("Pizza Funghi", "St"))
        self.assertEqual((pizza.quantity, pizza.unit_price, pizza.amount), (Decimal(2), Decimal(8), Decimal(16)))
        self.assertEqual(pizza.source_start, pizza.source_end)
        self.assertEqual(pizza.source_text, COLOSSEO_TEXT.splitlines()[pizza.source_start - 1])
        self.assertEqual((water.description, water.amount), ("Mineralwasser", Decimal("2.50")))
        comma_amounts = re.sub(r"(?<=\d)\.(?=\d)", ",", COLOSSEO_TEXT)
        self.assertEqual(parse_receipt(comma_amounts).review_reasons, [])

    def test_uncertain_transcriptions_need_review(self):
        for text in (
            COLOSSEO_TEXT.replace("16.00", "17.00"),
            COLOSSEO_TEXT.replace("Summe Eur 18.50", "Summe Eur 18.49"),
            COLOSSEO_TEXT.replace("enth.MwSt: 0.40", "enth.MwSt: 0.20"),
            COLOSSEO_TEXT.replace("09/04/2025", "31/04/2025"),
            COLOSSEO_TEXT.replace("Rechnung Nr. 947", "Rechnung Nr. 947\nRechnung Nr. 948"),
            COLOSSEO_TEXT.replace("8.00     16.00", "16.00"),
        ):
            with self.subTest(text=text):
                self.assertTrue(parse_receipt(text).review_reasons)

    def test_legacy_short_transcription_is_not_accepted(self):
        parsed = parse_receipt("Ristorante COLOSSEO\n09/04/2025 13:15\n1 Pizza 18,50\nSumme Eur 18,50\n")
        self.assertTrue(parsed.review_reasons)
        self.assertEqual(parsed.lines, [])


class ColosseoImportTests(TestCase):
    def test_scan_is_confirmed_and_can_be_selected_by_merchant(self):
        owner = get_user_model().objects.create_user("test-colosseo")
        account = Account.objects.create(user=owner)
        receipt, created = import_scanned_receipt(owner, "scan.txt", COLOSSEO_TEXT, "sample-colosseo")
        self.assertTrue(created)
        self.assertTrue(receipt.reconciled)
        self.assertEqual(receipt.merchant_source, Receipt.ParseSource.SCAN)
        self.assertEqual(receipt.lines.first().product.aliases.first().merchant, Receipt.Merchant.COLOSSEO)
        _, created = import_scanned_receipt(owner, "scan.txt", COLOSSEO_TEXT, "sample-colosseo")
        self.assertFalse(created)

        self.client.force_login(owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        overview = reverse("purchases:overview")
        month = {"monat": "2025-04"}
        response = self.client.get(overview, month)
        self.assertEqual(response.context["summary"]["count"], 0)
        response = self.client.get(overview, {**month, "haendler": "colosseo"})
        self.assertContains(response, "Nur Ristorante Colosseo")
        self.assertEqual(response.context["summary"]["amount"], Decimal("18.50"))
        self.assertEqual([row["receipt"].pk for row in response.context["receipt_rows"]], [receipt.pk])
