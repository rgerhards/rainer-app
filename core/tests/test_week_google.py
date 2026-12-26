from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from unittest import skipUnless
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.models import Account
from core.week_google import google_intervals


DAY = date(2026, 12, 21)
START = "2026-12-21T09:00:00+01:00"
END = "2026-12-21T10:00:00+01:00"


def activity(kind="WALKING", distance=2830, **times):
    return {
        "startTime": START, "endTime": END,
        "activity": {
            "start": {"latLng": "49°, 9°"}, "end": {"latLng": "49.03°, 9.02°"},
            "topCandidate": {"type": kind, "probability": 0.9}, "distanceMeters": distance,
        },
        **times,
    }


@skipUnless(apps.is_installed("timeline"), "Zeitachse ist in diesem Lauf deaktiviert.")
class GoogleWeekTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = create(username="owner")
        cls.other = create(username="other")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)

    def load(self, segments, *, owner=None):
        from timeline.import_google import import_google_timeline

        data = json.dumps({"semanticSegments": segments}).encode("utf-8")
        import_google_timeline(owner or self.owner, BytesIO(data), expected_sha256=sha256(data).hexdigest())

    def test_only_owned_classified_activities_with_reported_distance(self):
        self.load([activity("HIKING", 999)], owner=self.other)
        self.load([
            activity("WALKING", "2830.5"),
            activity("IN_PASSENGER_VEHICLE", 7493, startTime=END, endTime="2026-12-21T10:10:00+01:00"),
            activity("IN_TRAIN", 10000, startTime=END, endTime="2026-12-21T11:00:00+01:00"),
            activity("WALKING", "NaN"),
            activity("WALKING", True),
            activity("UNKNOWN", 8000),
        ])
        intervals, limited = google_intervals(self.owner, DAY, DAY)
        self.assertFalse(limited)
        self.assertCountEqual(
            [(item.meters, item.mode, item.source) for item in intervals],
            [(2830.5, "walk", "google"), (7493, "car", "google"), (10000, "other", "google")],
        )
        self.assertEqual(intervals[0].points, ((49, 9), (49.03, 9.02)))

    def test_matches_timed_path_in_order_without_joining_across_a_gap(self):
        points = [
            {"point": f"49°, {9 + minute / 1000:.3f}°", "time": f"2026-12-21T09:{minute:02}:00+01:00"}
            for minute in range(60)
        ]
        points[51]["point"] = "invalid"
        self.load([activity(), {"startTime": START, "endTime": END, "timelinePath": points}])
        (interval,), limited = google_intervals(self.owner, DAY, DAY)
        self.assertFalse(limited)
        self.assertEqual(len(interval.points), 48)
        self.assertEqual(interval.points[0], (49, 9))
        self.assertEqual(interval.points[-1], (49, 9.05))
        self.assertEqual(interval.points, tuple(sorted(interval.points)))
        self.assertEqual(interval.meters, 2830)

    def test_activity_crossing_midnight_keeps_full_interval_for_later_apportionment(self):
        self.load([activity(
            startTime="2026-12-20T23:50:00+01:00",
            endTime="2026-12-21T00:10:00+01:00",
        )])
        (interval,), limited = google_intervals(self.owner, DAY, DAY)
        self.assertFalse(limited)
        self.assertEqual(interval.end - interval.start, 20 * 60 * 1000)
        self.assertEqual(interval.meters, 2830)

    def test_marks_truncation(self):
        self.load([activity(), activity("HIKING", 100)])
        with patch("core.week_google.ACTIVITY_LIMIT", 1):
            intervals, limited = google_intervals(self.owner, DAY, DAY)
        self.assertTrue(limited)
        self.assertEqual(len(intervals), 1)
