from datetime import time

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Receipt
from .parser import parse_receipt
from .services import import_scanned_receipt, reparse_receipt


SAMPLE = """Gasthof Dorfwirt
A-6213 Pertisau 31a
Rechnung 123 10.02.2025 13:15
2x Nudeln 8,00 16,00
1x Wasser 3,00 3,00
Summe 19,00"""


class RestaurantScanTests(TestCase):
    def test_visit_and_dish_survive_reparse(self):
        owner = get_user_model().objects.create_user("test-visit")
        receipt, _ = import_scanned_receipt(owner, "sample.txt", SAMPLE, "test-visit")
        self.assertTrue(receipt.reconciled)
        self.assertEqual(receipt.restaurant.owner, owner)
        self.assertEqual(receipt.receipt_time, time(13, 15))
        self.assertIsNone(receipt.rating)
        self.assertIsNone(receipt.rating_comment)
        receipt.lines.filter(position=1).update(is_main_dish=True, rating=4, rating_comment="Gut")
        updated = reparse_receipt(receipt)
        self.assertEqual(updated.restaurant_id, receipt.restaurant_id)
        dish, drink = updated.lines.all()
        self.assertEqual((dish.is_main_dish, dish.rating, dish.rating_comment), (True, 4, "Gut"))
        self.assertEqual((drink.is_main_dish, drink.rating, drink.rating_comment), (False, None, None))

    def test_other_layout_and_uncertain_amounts(self):
        text = SAMPLE.replace("Gasthof Dorfwirt", "Landgasthof Hotel Fischerwirt").replace(
            "A-6213 Pertisau 31a", "A-6215 Achenkirch 15",
        )
        self.assertEqual(parse_receipt(text).merchant, Receipt.Merchant.FISCHERWIRT)
        self.assertFalse(parse_receipt(text).review_reasons)
        for part in ("13:15", "19,00", "8,00", "Rechnung", "Achenkirch"):
            self.assertTrue(parse_receipt(text.replace(part, "0,00")).review_reasons)
