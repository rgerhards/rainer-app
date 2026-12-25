from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .models import Receipt, Restaurant


class RestaurantViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("restaurantbesucher")
        cls.account = Account.objects.create(user=cls.owner)
        cls.other_owner = users.create_user("anderer-restaurantbesucher")
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, name="Bistro am Markt", address="Marktplatz 5")
        cls.private_restaurant = Restaurant.objects.create(owner=cls.other_owner, name="Privater Gasthof")

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_purchases_links_to_owned_restaurants(self):
        url = reverse("purchases:restaurants")
        self.assertContains(self.client.get(reverse("purchases:overview")), f'href="{url}"')
        response = self.client.get(url)
        self.assertContains(response, self.restaurant.name)
        self.assertContains(response, self.restaurant.address)
        self.assertNotContains(response, self.private_restaurant.name)

    def test_create_and_edit_restaurant_with_optional_address(self):
        create_url = reverse("purchases:restaurant_create")
        self.assertContains(self.client.get(create_url), "Restaurant anlegen")
        invalid = self.client.post(create_url, {"name": "  "})
        self.assertTrue(invalid.context["form"].has_error("name"))
        self.assertEqual(Restaurant.objects.filter(owner=self.owner).count(), 1)

        response = self.client.post(create_url, {"name": "  Café am See  ", "owner": self.other_owner.pk})
        restaurant = Restaurant.objects.get(owner=self.owner, name="Café am See")
        edit_url = reverse("purchases:restaurant_edit", args=[restaurant.pk])
        self.assertRedirects(response, edit_url)
        self.assertEqual(restaurant.address, "")

        response = self.client.post(edit_url, {
            "name": "Café am Hafen", "address": "Hafenstraße 3", "owner": self.other_owner.pk,
        })
        self.assertRedirects(response, edit_url)
        restaurant.refresh_from_db()
        self.assertEqual(restaurant.name, "Café am Hafen")
        self.assertEqual(restaurant.address, "Hafenstraße 3")
        self.assertEqual(restaurant.owner, self.owner)

    def test_edit_shows_owned_visits_and_their_ratings(self):
        rated = Receipt.objects.create(
            owner=self.owner, restaurant=self.restaurant, purchase_date=date(2026, 12, 4), receipt_number="56",
            rating=4, rating_comment="Guter Service\n<script>Kein HTML</script>", pdf=b"", content_hash="a" * 64,
        )
        unrated = Receipt.objects.create(
            owner=self.owner, restaurant=self.restaurant, pdf=b"", content_hash="b" * 64,
        )
        private_receipt = Receipt.objects.create(
            owner=self.other_owner, restaurant=self.restaurant, rating=1, rating_comment="Private Bewertung",
            pdf=b"", content_hash="c" * 64,
        )
        response = self.client.get(reverse("purchases:restaurant_edit", args=[self.restaurant.pk]))
        self.assertEqual(list(response.context["visits"]), [rated, unrated])
        self.assertContains(response, "4 von 5 Sternen")
        self.assertContains(response, "Guter Service")
        self.assertContains(response, "&lt;script&gt;Kein HTML&lt;/script&gt;")
        self.assertContains(response, "Ohne Bewertung")
        self.assertNotContains(response, "Private Bewertung")
        for receipt in (rated, unrated):
            receipt_url = reverse("purchases:detail", args=[receipt.pk])
            self.assertContains(response, f'href="{receipt_url}#beleg"')
        self.assertNotContains(response, reverse("purchases:detail", args=[private_receipt.pk]) + "#beleg")

    def test_create_and_edit_reject_duplicate_name_and_address_within_account(self):
        create_url = reverse("purchases:restaurant_create")
        existing_data = {"name": self.restaurant.name, "address": self.restaurant.address}
        duplicate = "Ein Restaurant mit diesem Namen und dieser Adresse ist bereits gespeichert."
        self.assertContains(self.client.post(create_url, existing_data), duplicate)

        same_name_other_address = self.client.post(create_url, {"name": self.restaurant.name, "address": "Hafen 6"})
        restaurant = Restaurant.objects.get(owner=self.owner, name=self.restaurant.name, address="Hafen 6")
        edit_url = reverse("purchases:restaurant_edit", args=[restaurant.pk])
        self.assertRedirects(same_name_other_address, edit_url)
        self.assertContains(self.client.post(edit_url, existing_data), duplicate)
        restaurant.refresh_from_db()
        self.assertEqual(restaurant.address, "Hafen 6")

        other_accounts_name = self.client.post(create_url, {"name": self.private_restaurant.name})
        restaurant = Restaurant.objects.get(owner=self.owner, name=self.private_restaurant.name)
        self.assertRedirects(other_accounts_name, reverse("purchases:restaurant_edit", args=[restaurant.pk]))

    def test_delete_requires_post_and_keeps_linked_receipt_and_rating(self):
        receipt = Receipt.objects.create(
            owner=self.owner, restaurant=self.restaurant, rating=5, rating_comment="Sehr gut",
            pdf=b"", content_hash="d" * 64,
        )
        url = reverse("purchases:restaurant_delete", args=[self.restaurant.pk])
        self.assertContains(self.client.get(url), "Restaurant endgültig löschen")
        self.assertTrue(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        self.assertRedirects(self.client.post(url), reverse("purchases:restaurants"))
        self.assertFalse(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        receipt.refresh_from_db()
        self.assertIsNone(receipt.restaurant_id)
        self.assertEqual(receipt.rating, 5)
        self.assertEqual(receipt.rating_comment, "Sehr gut")

    def test_cannot_read_or_change_another_owners_restaurant(self):
        for route in ("purchases:restaurant_edit", "purchases:restaurant_delete"):
            url = reverse(route, args=[self.private_restaurant.pk])
            with self.subTest(route=route):
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, {"name": "Geändert"}).status_code, 404)
        self.private_restaurant.refresh_from_db()
        self.assertEqual(self.private_restaurant.name, "Privater Gasthof")
