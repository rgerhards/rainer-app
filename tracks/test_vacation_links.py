from datetime import UTC, date, datetime
from unittest import SkipTest
from zoneinfo import ZoneInfo

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

if not apps.is_installed("tracks") or not apps.is_installed("vacations"):
    raise SkipTest("Tracks oder Urlaubshistorie sind in diesem Lauf deaktiviert.")

from vacations.models import Vacation, VacationSource

from .models import Track, TrackVacationAssignment


class TrackVacationReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user("track-owner"))
        cls.other = Account.objects.create(user=users.create_user("other-track-owner"))
        cls.track = Track.objects.create(
            owner=cls.owner.user,
            source_id="123",
            source_sha256="a" * 64,
            original_gpx=b"<gpx/>",
            title="Testwanderung",
            started_at=datetime(2024, 6, 12, 21, 30, tzinfo=UTC),
            ended_at=datetime(2024, 6, 12, 22, 30, tzinfo=UTC),
            point_count=2,
            valid_point_count=2,
            segments=[],
            distance_m=200,
            quality_issues=[],
            analysis_version=1,
        )
        cls.source = cls.make_source(cls.owner)
        cls.first = cls.make_vacation(
            cls.source, "Reise mit Zeitraum", start_date=date(2024, 6, 10), end_date=date(2024, 6, 12),
        )
        cls.second = cls.make_vacation(
            cls.source, "Reise mit spätem Beginn", start_date=date(2024, 6, 13), status=Vacation.Status.CONFIRMED,
        )
        cls.undated = cls.make_vacation(cls.source, "Ungefähre Reise", period="Mitte Juni")
        cls.duplicate = cls.make_vacation(
            cls.source, "Verworfene Dublette", start_date=date(2024, 6, 12), status=Vacation.Status.DUPLICATE,
        )
        cls.private = cls.make_vacation(
            cls.make_source(cls.other), "Fremde Reise", start_date=date(2024, 6, 12),
        )

    @staticmethod
    def make_source(account):
        return VacationSource.objects.create(
            owner=account.user, title="Testquelle", text="Beispielreise", checksum="a" * 64,
        )

    @staticmethod
    def make_vacation(source, destination, **fields):
        return Vacation.objects.create(source=source, first_line=1, last_line=1, destination=destination, **fields)

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_inclusive_local_date_overlaps_are_only_suggestions(self):
        self.login(self.owner)
        url = reverse("tracks:vacation-link", args=[self.track.pk])
        with timezone.override(ZoneInfo("Europe/Berlin")):
            response = self.client.get(url)
        self.assertContains(response, "Vorschläge nach Datum")
        self.assertCountEqual(response.context["suggestions"], [self.first, self.second])
        self.assertNotContains(response, self.duplicate.destination)
        self.assertNotContains(response, self.private.destination)
        self.assertFalse(TrackVacationAssignment.objects.exists())

    def test_confirm_correct_and_record_no_vacation(self):
        self.login(self.owner)
        url = reverse("tracks:vacation-link", args=[self.track.pk])
        first_review = reverse("vacations:review", args=[self.first.pk])
        corrected_review = reverse("vacations:review", args=[self.undated.pk])
        for vacation in (self.first, self.first, self.undated):
            self.assertRedirects(self.client.post(url, {"decision": "assign", "vacation": vacation.pk}), url)
            self.assertEqual(TrackVacationAssignment.objects.get(track=self.track).vacation_id, vacation.pk)
        self.assertNotContains(self.client.get(first_review), self.track.title)
        self.assertContains(self.client.get(corrected_review), self.track.title)

        self.assertRedirects(self.client.post(url, {"decision": "none"}), url)
        self.assertIsNone(TrackVacationAssignment.objects.get(track=self.track).vacation_id)
        self.assertNotContains(self.client.get(url), "Vorschläge nach Datum")
        self.assertNotContains(self.client.get(corrected_review), self.track.title)
        self.assertRedirects(self.client.post(url, {"decision": "reset"}), url)
        self.assertFalse(TrackVacationAssignment.objects.exists())
        self.assertContains(self.client.get(url), "Vorschläge nach Datum")

    def test_account_boundary_and_unavailable_trips(self):
        url = reverse("tracks:vacation-link", args=[self.track.pk])
        self.login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"decision": "none"}).status_code, 404)
        self.login(self.owner)
        for vacation in (self.private, self.duplicate):
            response = self.client.post(url, {"decision": "assign", "vacation": vacation.pk})
            self.assertEqual(response.status_code, 200)
            self.assertIn("vacation", response.context["form"].errors)
        self.assertFalse(TrackVacationAssignment.objects.exists())
