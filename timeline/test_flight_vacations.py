import json
from datetime import datetime, timedelta, timezone
from unittest import skipUnless
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Account
from vacations.models import Vacation, VacationSource

from .flight_import import import_adsblol
from .models import Flight


START = datetime(2026, 6, 20, 12, tzinfo=timezone.utc)
DAY = START.date()


@skipUnless("vacations" in settings.APP_MODULES, "Vacations module is disabled")
class FlightVacationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("test-flight-trip-owner")
        cls.other_owner = users.create_user("test-flight-trip-other")
        cls.account = Account.objects.create(user=cls.owner)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.archive_url = f"{reverse('timeline:overview')}?tag={DAY.isoformat()}#flight-archive"

    def vacation(self, owner=None, status=Vacation.Status.CONFIRMED, *, first=DAY, last=DAY):
        source = VacationSource.objects.create(owner=owner or self.owner, title="Testquelle", checksum=uuid4().hex)
        return Vacation.objects.create(
            source=source, first_line=1, last_line=1, destination=f"Urlaub {source.pk}", status=status,
            start_date=first, end_date=last,
        )

    def imported(self, owner=None):
        trace = json.dumps({
            "icao": "000abc", "timestamp": START.timestamp(),
            "trace": [
                [0, 40, 0, "ground", 10, None, 0, None, {"flight": "TST123"}],
                [60, 41, 1, 2000, 150],
            ],
        }).encode()
        return import_adsblol(
            owner or self.owner, trace, day=DAY, start=START, end=START + timedelta(minutes=1),
            origin="FRA", destination="MUC", number="XX123", callsign="TST123",
            source_url="https://example.test/trace_full_000abc.json",
        )

    def edit_url(self, flight):
        return reverse("timeline:flight_edit", args=[flight.pk])

    def test_auto_link_only_one_confirmed_owner_vacation_by_display_day(self):
        matching = self.vacation(first=DAY - timedelta(days=1), last=DAY)
        self.vacation(owner=self.other_owner)
        self.vacation(status=Vacation.Status.PENDING)
        self.vacation(first=DAY + timedelta(days=1), last=None)

        flight, created = self.imported()

        self.assertTrue(created)
        self.assertEqual(flight.vacation_id, matching.pk)
        archive = self.client.get(self.archive_url)
        self.assertContains(archive, self.edit_url(flight))
        self.assertContains(archive, reverse("vacations:detail", args=[matching.pk]))

    def test_ambiguous_vacations_are_not_auto_linked(self):
        self.vacation()
        self.vacation(last=DAY + timedelta(days=1))

        flight, _ = self.imported()

        self.assertIsNone(flight.vacation_id)

    def test_edit_number_and_vacation_then_unlink_without_reimport_relinking(self):
        self.vacation()
        flight, _ = self.imported()
        other_trip = self.vacation(last=None)
        response = self.client.get(self.edit_url(flight))
        self.assertContains(response, 'id="flight-edit-form"')
        self.assertContains(response, 'id="id_vacation"')

        self.assertRedirects(self.client.post(self.edit_url(flight), {
            "number": "xx456", "vacation": other_trip.pk,
        }), self.archive_url)
        flight.refresh_from_db()
        self.assertEqual(flight.vacation_id, other_trip.pk)
        self.assertEqual(flight.number, "XX456")
        self.assertContains(self.client.get(self.archive_url), reverse("vacations:detail", args=[other_trip.pk]))

        self.assertRedirects(self.client.post(self.edit_url(flight), {
            "number": "xx123", "vacation": "",
        }), self.archive_url)
        reimport, created = self.imported()
        self.assertFalse(created)
        self.assertEqual(reimport.pk, flight.pk)
        self.assertIsNone(reimport.vacation_id)

    def test_incomplete_dates_and_deleted_vacation_leave_flight_intact(self):
        self.vacation(last=None)
        flight, _ = self.imported()
        self.assertIsNone(flight.vacation_id)
        flight.vacation = self.vacation()
        flight.save(update_fields=["vacation"])
        flight.vacation.delete()
        flight.refresh_from_db()
        self.assertIsNone(flight.vacation_id)
        self.assertEqual(len(flight.samples), 2)

    def test_number_correction_preserves_link_if_trip_reopened(self):
        trip = self.vacation()
        flight, _ = self.imported()
        trip.status = Vacation.Status.PENDING
        trip.save(update_fields=["status"])
        self.assertRedirects(self.client.post(self.edit_url(flight), {
            "number": "XX789", "vacation": trip.pk,
        }), self.archive_url)
        flight.refresh_from_db()
        self.assertEqual(flight.number, "XX789")
        self.assertEqual(flight.vacation_id, trip.pk)

    def test_edit_rejects_foreign_flights_and_unavailable_vacations(self):
        flight, _ = self.imported()
        foreign_flight, _ = self.imported(self.other_owner)
        foreign_trip = self.vacation(self.other_owner)
        pending_trip = self.vacation(status=Vacation.Status.PENDING)
        self.assertEqual(self.client.get(self.edit_url(foreign_flight)).status_code, 404)
        self.assertEqual(self.client.post(self.edit_url(foreign_flight), {"number": "OTHER"}).status_code, 404)
        for trip in (foreign_trip, pending_trip):
            with self.subTest(trip=trip.pk):
                response = self.client.post(self.edit_url(flight), {"number": "OTHER", "vacation": trip.pk})
                self.assertContains(response, "Wähle einen bestätigten Urlaub aus der Liste.")
                flight.refresh_from_db()
                self.assertEqual(flight.number, "XX123")
                self.assertIsNone(flight.vacation_id)

    def test_disabled_module_keeps_existing_link_and_does_not_auto_link_new_flight(self):
        trip = self.vacation()
        self.vacation(owner=self.other_owner)
        flight, _ = self.imported()
        modules = [module for module in settings.APP_MODULES if module != "vacations"]
        with override_settings(APP_MODULES=modules):
            self.assertNotContains(self.client.get(self.edit_url(flight)), 'id="id_vacation"')
            self.assertNotContains(self.client.get(self.archive_url), reverse("vacations:detail", args=[trip.pk]))
            self.assertRedirects(self.client.post(self.edit_url(flight), {
                "number": "XX789", "vacation": "",
            }), self.archive_url)
            new_flight, created = self.imported(self.other_owner)
            self.assertTrue(created)
            self.assertIsNone(new_flight.vacation_id)
        self.assertEqual(Flight.objects.get(pk=flight.pk).vacation_id, trip.pk)
