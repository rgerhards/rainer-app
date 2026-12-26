from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from .models import Receipt
from .parser import parse_receipt
from .services import import_scanned_receipt


SPORT_WOELL_TEXT = """Sport Wöll
Tristenaustraße 3
A-6213 Pertisau
07/02/2025
Bon 12001
  1x Skisocken 14,50
Summe 14,50
"""


class SportWoellParserTests(SimpleTestCase):
    def test_reads_branch_date_receipt_number_amount_and_source(self):
        parsed = parse_receipt(SPORT_WOELL_TEXT)

        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.merchant, Receipt.Merchant.SPORT_WOELL)
        self.assertEqual(parsed.branch, "Tristenaustraße 3, A-6213 Pertisau")
        self.assertEqual(parsed.purchase_date, date(2025, 2, 7))
        self.assertEqual(parsed.receipt_number, "12001")
        self.assertEqual(parsed.total, Decimal("14.50"))
        item, = parsed.lines
        self.assertEqual((item.kind, item.description, item.quantity_unit), ("product", "Skisocken", "St"))
        self.assertEqual((item.quantity, item.unit_price, item.amount), (Decimal("1"), parsed.total, parsed.total))
        self.assertEqual((item.source_start, item.source_end), (6, 6))
        self.assertEqual(item.source_text, "  1x Skisocken 14,50")

    def test_accepts_time_and_footer(self):
        text = SPORT_WOELL_TEXT.replace("Bon 12001\n", "Bon 12001\nZeit: 15:04\n") + "Vielen Dank!\n"
        parsed = parse_receipt(text)

        self.assertEqual(parsed.review_reasons, [])
        self.assertEqual(parsed.lines[0].source_start, 7)

    def test_uncertain_transcriptions_need_review(self):
        for text in (
            SPORT_WOELL_TEXT.replace("A-6213 Pertisau", "A-6213 Beispielort"),
            SPORT_WOELL_TEXT.replace("07/02/2025", "30/02/2025"),
            SPORT_WOELL_TEXT.replace("Bon 12001\n", ""),
            SPORT_WOELL_TEXT.replace("1x Skisocken", "2x Skisocken"),
            SPORT_WOELL_TEXT.replace("Summe 14,50", "Summe 14,49"),
            SPORT_WOELL_TEXT + "Summe 14,50\n",
        ):
            with self.subTest(text=text):
                parsed = parse_receipt(text)
                self.assertEqual(parsed.merchant, Receipt.Merchant.SPORT_WOELL)
                self.assertTrue(parsed.review_reasons)


class SportWoellImportTests(TestCase):
    def test_import_keeps_separate_scans_and_is_idempotent(self):
        owner = get_user_model().objects.create_user("test-sport-woell")
        first, created = import_scanned_receipt(owner, "first.txt", SPORT_WOELL_TEXT, "sample-first")

        self.assertTrue(created)
        self.assertTrue(first.reconciled)
        self.assertEqual(first.merchant_source, Receipt.ParseSource.SCAN)
        self.assertEqual(first.lines.first().product.aliases.first().merchant, Receipt.Merchant.SPORT_WOELL)

        second_text = SPORT_WOELL_TEXT.replace("12001", "12002").replace("Skisocken", "Trinkflasche")
        second, created = import_scanned_receipt(owner, "second.txt", second_text, "sample-second")

        self.assertTrue(created)
        self.assertTrue(second.reconciled)
        self.assertNotEqual(first.pk, second.pk)
        retried, created = import_scanned_receipt(owner, "first.txt", SPORT_WOELL_TEXT, "sample-first")
        self.assertFalse(created)
        self.assertEqual(retried.pk, first.pk)
