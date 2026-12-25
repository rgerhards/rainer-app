from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .models import Receipt, ReceiptLine, Restaurant


class ReceiptRatingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("test-rating")
        cls.account = Account.objects.create(user=cls.owner)
        other_owner = users.create_user("test-rating-other")
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, name="Beispielküche", address="Musterstraße 1")
        cls.foreign_restaurant = Restaurant.objects.create(owner=other_owner, name="Privates Restaurant")
        cls.receipt = cls.make_receipt(cls.owner, "local")
        cls.foreign_receipt = cls.make_receipt(other_owner, "foreign")
        cls.product = cls.make_line(cls.receipt, 1, ReceiptLine.Kind.PRODUCT, "Spätzle")
        cls.discount = cls.make_line(cls.receipt, 2, ReceiptLine.Kind.DISCOUNT, "Rabatt")
        cls.foreign_line = cls.make_line(cls.foreign_receipt, 1, ReceiptLine.Kind.PRODUCT, "Salat")

    @staticmethod
    def make_receipt(owner, code):
        return Receipt.objects.create(
            owner=owner, purchase_date=date(2025, 2, 7), status=Receipt.Status.CONFIRMED,
            merchant=Receipt.Merchant.COLOSSEO, filename="bon.txt", pdf=b"", has_pdf=False, content_hash=code,
            comment="Bestehende Belegnotiz",
        )

    @staticmethod
    def make_line(receipt, position, kind, description):
        return ReceiptLine.objects.create(
            receipt=receipt, position=position, kind=kind, description=description, amount=Decimal("3.50"),
        )

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.url = reverse("purchases:detail", args=[self.receipt.pk])

    def receipt_rating(self, restaurant="", rating="", comment="", **kwargs):
        return self.client.post(self.url, {
            "action": "receipt_rating", "monat": "2025-02", "receipt-rating-restaurant": restaurant,
            "receipt-rating-rating": rating, "receipt-rating-rating_comment": comment,
        }, **kwargs)

    def dish_rating(self, *, line=None, rating="", comment="", marked=True, **kwargs):
        data = {
            "action": "dish_rating", "monat": "2025-02", "line_id": (line or self.product).pk,
            "dish-rating-rating": rating, "dish-rating-rating_comment": comment,
        }
        if marked:
            data["dish-rating-is_main_dish"] = "on"
        return self.client.post(self.url, data, **kwargs)

    def test_receipt_rating_save_display_and_reset(self):
        response = self.receipt_rating(self.restaurant.pk, 5, "<b>Gern wieder</b>", follow=True)

        self.assertContains(response, "5 von 5 Sternen")
        self.assertContains(response, "&lt;b&gt;Gern wieder&lt;/b&gt;")
        self.assertNotContains(response, "Privates Restaurant")
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.restaurant, self.restaurant)
        self.assertEqual(self.receipt.rating, 5)
        self.assertEqual(self.receipt.rating_comment, "<b>Gern wieder</b>")
        self.assertEqual(self.receipt.comment, "Bestehende Belegnotiz")

        self.assertEqual(self.receipt_rating(comment="  ").status_code, 302)
        self.receipt.refresh_from_db()
        self.assertIsNone(self.receipt.restaurant)
        self.assertIsNone(self.receipt.rating)
        self.assertIsNone(self.receipt.rating_comment)

    def test_rejects_foreign_restaurant_out_of_range_rating_and_foreign_receipt(self):
        response = self.receipt_rating(self.foreign_restaurant.pk, 4)
        self.assertContains(response, "Wähle ein Restaurant aus der Liste.")
        response = self.receipt_rating(self.restaurant.pk, 6)
        self.assertContains(response, "Wähle einen bis fünf Sterne")
        self.receipt.refresh_from_db()
        self.assertIsNone(self.receipt.restaurant)
        self.assertIsNone(self.receipt.rating)

        foreign_url = reverse("purchases:detail", args=[self.foreign_receipt.pk])
        self.assertEqual(self.client.post(foreign_url, {"action": "receipt_rating"}).status_code, 404)

    def test_dish_editor_loads_on_request_and_rating_can_be_cleared(self):
        self.assertEqual(self.dish_rating(rating=3).status_code, 404)
        self.assertEqual(self.receipt_rating(self.restaurant.pk).status_code, 302)
        self.assertNotContains(self.client.get(self.url), 'name="dish-rating-rating"')
        self.assertContains(self.client.get(self.url, {"gericht": self.product.pk}), 'name="dish-rating-rating"')

        response = self.dish_rating(rating=3, comment="Hausgemacht", follow=True)
        self.assertContains(response, "3 von 5 Sternen")
        self.assertContains(response, "Hausgemacht")
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_main_dish)
        self.assertEqual(self.product.rating, 3)
        self.assertEqual(self.product.rating_comment, "Hausgemacht")

        self.assertEqual(self.dish_rating().status_code, 302)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_main_dish)
        self.assertIsNone(self.product.rating)
        self.assertIsNone(self.product.rating_comment)
        self.assertEqual(self.dish_rating(rating=3, comment="Hausgemacht", marked=False).status_code, 302)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_main_dish)
        self.assertIsNone(self.product.rating)
        self.assertIsNone(self.product.rating_comment)

    def test_dish_action_rejects_other_receipts_non_products_and_bad_ratings(self):
        self.assertEqual(self.receipt_rating(self.restaurant.pk).status_code, 302)
        self.assertEqual(self.dish_rating(line=self.foreign_line, rating=3).status_code, 404)
        self.assertEqual(self.dish_rating(line=self.discount, rating=3).status_code, 404)
        response = self.dish_rating(rating=0)
        self.assertContains(response, "Wähle einen bis fünf Sterne")
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_main_dish)
        self.assertIsNone(self.product.rating)
