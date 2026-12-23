import json
from datetime import datetime, timezone
from io import StringIO
from unittest import SkipTest
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("tracks"):
    raise SkipTest("Tracks deaktiviert.")

from .models import Hike, Track


class HikeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("walker")
        account = Account.objects.create(user=self.user)
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        sample = [[47, 11 + i * .005] for i in range(33)]
        self.first, self.second = [
            Track.objects.create(
                owner=self.user, source_id=str(i), source_sha256="a"*64, original_gpx=b"<gpx/>",
                started_at=datetime(2026, i, 1, tzinfo=timezone.utc), moving_time_s=3700,
                segments=[sample], route_sample=sample, distance_m=12000, quality_issues={},
                point_count=33, valid_point_count=33, analysis_version=1,
            ) for i in (1, 2)
        ]

    def create_hike(self):
        result = self.client.post(reverse("tracks:hike_new", args=[self.first.pk]), {"name": "Waldweg"})
        self.hike = Hike.objects.get()
        self.url = reverse("tracks:hike", args=[self.hike.pk])
        self.assertRedirects(result, self.url)
        self.decision = reverse("tracks:hike_decide", args=[self.hike.pk])

    def test_confirm_reject_reopen_and_notes(self):
        self.create_hike()
        result = self.client.get(self.url)
        self.assertIn("tile.openstreetmap.org", result["Content-Security-Policy"])
        self.assertEqual(result.context["count"], 1)
        key = result.context["candidates"][0]["key"]
        for action, count in [("reject", 1), ("remove", 1), ("confirm", 2), ("save", 2)]:
            result = self.client.post(self.decision, {"action": action, "key": key, "notes": "Schnee"}, follow=True)
            self.assertEqual(result.context["count"], count)
        self.assertContains(result, "Schnee")
        self.assertContains(result, "Winter (2)")
        self.assertContains(result, "1:02 h")
        self.assertEqual(self.client.post(self.decision, {"action": "confirm", "key": "d2001-01-01"}).status_code, 400)

    def test_explicit_assignment_and_owner(self):
        self.create_hike()
        url = reverse("tracks:hike_new", args=[self.second.pk])
        self.client.post(url, {"existing": self.hike.pk, "mode": "assign"})
        self.assertEqual(self.hike.visits.count(), 2)
        other = get_user_model().objects.create_user("other")
        self.second.owner = other
        self.second.save()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.url).context["count"], 1)

    def test_import_only_standard_and_preserve_edits(self):
        data = {"wanderungen": [{"name": "Weg", "standardtrack": {
            "track_id": self.first.pk, "outdooractive_id": "1"}, "track_vorschlaege": [self.second.pk]}]}
        for apply in [False, True, True]:
            with patch("sys.stdin", StringIO(json.dumps(data))):
                call_command("import_hikes", self.user.username, apply=apply, stdout=StringIO())
            self.assertEqual(Hike.objects.count(), int(apply))
            if apply:
                self.assertEqual(Hike.objects.get().visits.count(), 1)
                Hike.objects.update(name="Bearbeitet")
                self.assertEqual(Hike.objects.get().name, "Bearbeitet")
