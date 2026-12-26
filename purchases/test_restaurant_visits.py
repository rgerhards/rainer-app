from datetime import date, time
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from vacations.models import Vacation, VacationSource

from .models import Receipt, Restaurant, RestaurantVisit


class RestaurantVisitViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("restaurantbesuche")
        cls.account = Account.objects.create(user=cls.owner)
        cls.other_owner = users.create_user("andere-restaurantbesuche")
        cls.restaurant = Restaurant.objects.create(owner=cls.owner, name="Bistro am Markt")
        cls.other_restaurant = Restaurant.objects.create(owner=cls.other_owner, name="Privater Gasthof")
        cls.day = date(2026, 12, 4)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_visits_do_not_prevent_full_account_deletion(self):
        visit = RestaurantVisit.objects.create(restaurant=self.other_restaurant, day=self.day)
        self.other_owner.delete()
        self.assertFalse(RestaurantVisit.objects.filter(pk=visit.pk).exists())

    def test_create_and_edit_visit_without_receipt(self):
        restaurant_url = reverse("purchases:restaurant_edit", args=[self.restaurant.pk])
        create = reverse("purchases:restaurant_visit_create", args=[self.restaurant.pk])
        self.assertContains(self.client.get(restaurant_url), f'href="{create}"')
        self.assertContains(self.client.get(create), 'id="restaurant-visit-form"')
        response = self.client.post(create, {
            "day": self.day.isoformat(), "start_time": "12:30", "end_time": "13:45",
            "note": "Fensterplatz", "rating": "4", "rating_comment": "Guter Service <und ruhig>",
            "restaurant": self.other_restaurant.pk,
        })
        visit = RestaurantVisit.objects.get(restaurant=self.restaurant)
        self.assertRedirects(response, f"{restaurant_url}#visit-{visit.pk}")
        self.assertEqual(visit.day, self.day)
        self.assertEqual((visit.start_time, visit.end_time), (time(12, 30), time(13, 45)))
        self.assertEqual(visit.rating, 4)
        self.assertFalse(Receipt.objects.exists())

        history = self.client.get(restaurant_url)
        self.assertContains(history, f'id="visit-{visit.pk}"')
        self.assertContains(history, "Beginn 12:30 Uhr · Ende 13:45 Uhr")
        self.assertContains(history, "4 von 5 Sternen")
        self.assertContains(history, "Fensterplatz")
        self.assertContains(history, "Guter Service &lt;und ruhig&gt;")

        edit = reverse("purchases:restaurant_visit_edit", args=[self.restaurant.pk, visit.pk])
        self.assertRedirects(
            self.client.post(edit, {"day": "2026-12-05", "end_time": "15:45"}),
            f"{restaurant_url}#visit-{visit.pk}",
        )
        visit.refresh_from_db()
        self.assertEqual(visit.day, date(2026, 12, 5))
        self.assertEqual(visit.end_time, time(15, 45))
        self.assertIsNone(visit.start_time)
        self.assertIsNone(visit.rating)
        self.assertIsNone(visit.rating_comment)

    def test_visit_validates_rating_and_requires_end_after_start(self):
        url = reverse("purchases:restaurant_visit_create", args=[self.restaurant.pk])
        for end_time in ("12:29", "12:30"):
            with self.subTest(end_time=end_time):
                response = self.client.post(url, {
                    "day": self.day.isoformat(), "start_time": "12:30", "end_time": end_time, "rating": "6",
                })
                self.assertTrue(response.context["form"].has_error("rating"))
                self.assertContains(response, "Das Ende muss nach dem Beginn liegen.")
        self.assertFalse(RestaurantVisit.objects.exists())

    @skipUnless("vacations" in settings.APP_MODULES, "Urlaubshistorie ist deaktiviert.")
    def test_visit_vacation_choice_is_owner_scoped(self):
        own_source = VacationSource.objects.create(owner=self.owner, title="Quelle", checksum="a" * 64)
        private_source = VacationSource.objects.create(owner=self.other_owner, title="Quelle", checksum="b" * 64)
        own = Vacation.objects.create(source=own_source, first_line=1, last_line=1, destination="Eigener Urlaub")
        private = Vacation.objects.create(
            source=private_source, first_line=1, last_line=1, destination="Privater Urlaub",
        )
        create = reverse("purchases:restaurant_visit_create", args=[self.restaurant.pk])
        response = self.client.get(create)
        self.assertContains(response, own.destination)
        self.assertNotContains(response, private.destination)
        invalid = self.client.post(create, {"day": self.day.isoformat(), "vacation": private.pk})
        self.assertContains(invalid, "Wähle einen Urlaub aus der Liste.")
        self.assertFalse(RestaurantVisit.objects.exists())

        response = self.client.post(create, {"day": self.day.isoformat(), "vacation": own.pk}, follow=True)
        visit = RestaurantVisit.objects.get(restaurant=self.restaurant)
        self.assertEqual(visit.vacation, own)
        self.assertContains(response, reverse("vacations:detail", args=[own.pk]))
        edit = reverse("purchases:restaurant_visit_edit", args=[self.restaurant.pk, visit.pk])
        self.client.post(edit, {"day": self.day.isoformat(), "vacation": ""})
        visit.refresh_from_db()
        self.assertIsNone(visit.vacation_id)

    def test_visit_access_restricts_both_restaurant_and_visit(self):
        visit = RestaurantVisit.objects.create(restaurant=self.other_restaurant, day=self.day, note="Privater Besuch")
        forbidden = [reverse("purchases:restaurant_visit_create", args=[self.other_restaurant.pk])]
        for route in ("restaurant_visit_edit", "restaurant_visit_delete"):
            for restaurant in (self.other_restaurant, self.restaurant):
                forbidden.append(reverse(f"purchases:{route}", args=[restaurant.pk, visit.pk]))
        for url in forbidden:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, {"day": "2026-12-05", "note": "Geändert"}).status_code, 404)
        visit.refresh_from_db()
        self.assertEqual(visit.note, "Privater Besuch")

    def test_restaurant_delete_is_blocked_until_visit_is_deleted(self):
        visit = RestaurantVisit.objects.create(restaurant=self.restaurant, day=self.day)
        restaurant_url = reverse("purchases:restaurant_edit", args=[self.restaurant.pk])
        delete = reverse("purchases:restaurant_delete", args=[self.restaurant.pk])
        response = self.client.get(delete)
        self.assertContains(response, "kann deshalb nicht gelöscht werden")
        self.assertNotContains(response, "Restaurant endgültig löschen")
        response = self.client.post(delete, follow=True)
        self.assertContains(response, "kann deshalb nicht gelöscht werden")
        self.assertTrue(Restaurant.objects.filter(pk=self.restaurant.pk).exists())
        self.assertTrue(RestaurantVisit.objects.filter(pk=visit.pk).exists())

        delete_visit = reverse("purchases:restaurant_visit_delete", args=[self.restaurant.pk, visit.pk])
        self.assertContains(self.client.get(delete_visit), 'id="restaurant-visit-delete-form"')
        self.assertTrue(RestaurantVisit.objects.filter(pk=visit.pk).exists())
        self.assertRedirects(self.client.post(delete_visit), f"{restaurant_url}#restaurant-visits-without-receipt")
        self.assertFalse(RestaurantVisit.objects.filter(pk=visit.pk).exists())
        self.assertRedirects(self.client.post(delete), reverse("purchases:restaurants"))
