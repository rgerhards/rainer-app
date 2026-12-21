from decimal import Decimal
from unittest import SkipTest

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("vacations"):
    raise SkipTest("Urlaubshistorie ist in diesem Lauf deaktiviert.")

from .import_history import store_history
from .models import Vacation, VacationSource


class VacationCreateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("erstes-konto"))
        cls.other = Account.objects.create(user=users.create_user("anderes-konto"))

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_create_link_on_empty_overview_and_map_policy_on_form_only(self):
        overview = reverse("vacations:overview")
        create = reverse("vacations:create")
        self.assertEqual(self.client.get(create).status_code, 302)
        self.assertEqual(self.client.post(create, {"destination": "Amsterdam"}).status_code, 302)
        self.assertFalse(Vacation.objects.exists())

        self.login(self.owner)
        response = self.client.get(overview)
        self.assertContains(response, f'href="{create}">Reise anlegen')
        self.assertNotIn("https://tile.openstreetmap.org", response.headers["Content-Security-Policy"])
        self.assertNotIn("https://photon.komoot.io", response.headers["Content-Security-Policy"])
        response = self.client.get(create)
        self.assertContains(response, 'id="vacation-create-map"')
        self.assertContains(response, 'id="vacation-map-search-query"')
        self.assertContains(response, "vacations/map-search.js")
        self.assertIn("https://photon.komoot.io", response.headers["Content-Security-Policy"])
        self.assertContains(response, 'name="latitude"')
        self.assertContains(response, 'name="longitude"')
        self.assertIn("https://tile.openstreetmap.org", response.headers["Content-Security-Policy"])

    def test_create_with_coordinates_and_edit_hotel_without_changing_original(self):
        self.login(self.owner)
        create = reverse("vacations:create")
        data = {
            "destination": "Utrecht",
            "start_date": "2025-03-15",
            "end_date": "2025-03-17",
            "hotel": "Am Kanal",
            "latitude": "52.083333",
            "longitude": "5.116667",
        }
        response = self.client.post(create, data)
        entry = Vacation.objects.get()
        detail = reverse("vacations:detail", args=[entry.pk])
        review = reverse("vacations:review", args=[entry.pk])
        self.assertRedirects(response, detail)
        self.assertEqual(entry.year, 2025)
        self.assertEqual(entry.status, Vacation.Status.CONFIRMED)
        self.assertTrue(entry.source.manual)
        self.assertEqual(entry.source.owner, self.owner.user)
        self.assertEqual(entry.hotel, "Am Kanal")
        stop = entry.stops.get()
        self.assertEqual((stop.name, stop.latitude, stop.longitude), ("Utrecht", Decimal("52.083333"), Decimal("5.116667")))
        self.assertRedirects(self.client.post(create, data), detail)
        self.assertEqual(Vacation.objects.count(), 1)
        self.assertContains(self.client.get(detail), "Unterkunft: Am Kanal")
        response = self.client.get(reverse("vacations:overview"), {"status": "confirmed"})
        self.assertContains(response, "Utrecht")
        self.assertNotContains(response, "Importierte Quellen")

        self.assertEqual(self.client.post(review, {**data, "hotel": "Neuer Name", "status": "confirmed"}).status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.hotel, "Neuer Name")
        self.assertIn("Unterkunft: Am Kanal", entry.source.text)

        self.login(self.other)
        for url in (detail, review, reverse("vacations:original", args=[entry.source_id])):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("vacations:overview")), "Utrecht")

    def test_create_incomplete_reise_with_hotel_and_without_coordinates(self):
        self.login(self.owner)
        response = self.client.post(reverse("vacations:create"), {
            "destination": "Wanderausflug", "start_date": "2025-03-15", "hotel": "Berghütte",
        })
        entry = Vacation.objects.get()
        self.assertRedirects(response, reverse("vacations:detail", args=[entry.pk]))
        self.assertIsNone(entry.end_date)
        self.assertFalse(entry.stops.exists())
        self.assertEqual(entry.hotel, "Berghütte")

    def test_invalid_date_partial_coordinates_and_out_of_bounds_write_nothing(self):
        self.login(self.owner)
        create = reverse("vacations:create")
        response = self.client.post(create, {
            "destination": "Hamburg", "start_date": "2025-03-15", "end_date": "2025-03-12", "latitude": "53.55",
        })
        self.assertContains(response, "darf nicht davor liegen")
        self.assertContains(response, "Gib beide Koordinaten ein")
        self.assertIn("https://tile.openstreetmap.org", response.headers["Content-Security-Policy"])

        response = self.client.post(create, {
            "destination": "Hamburg", "start_date": "2025-03-15", "latitude": "91", "longitude": "10",
        })
        self.assertIn("latitude", response.context["form"].errors)
        self.assertFalse(VacationSource.objects.exists())
        self.assertFalse(Vacation.objects.exists())

    def test_manual_identity_does_not_interfere_with_import_checksum(self):
        self.login(self.owner)
        data = {"destination": "Beispielreise", "start_date": "2025-03-15"}
        create = reverse("vacations:create")
        response = self.client.post(create, data)
        source = VacationSource.objects.get()
        entries = [Vacation(first_line=1, last_line=1, destination="Reise aus Import")]
        from hashlib import sha256
        checksum = sha256(source.text.encode()).hexdigest()
        self.assertTrue(source.checksum.startswith("m:"))
        self.assertTrue(store_history(self.owner.user, "Quelle", source.text, checksum, entries))
        self.assertFalse(store_history(self.owner.user, "Quelle", source.text, checksum, entries))
        self.assertRedirects(self.client.post(create, data), response.url)
        self.assertEqual(VacationSource.objects.count(), 2)
        self.assertEqual(Vacation.objects.count(), 2)
