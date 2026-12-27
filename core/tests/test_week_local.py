from datetime import date, datetime, timedelta, timezone
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.week_intervals import Interval
from core.week_local import local_intervals


DAY = date(2026, 12, 23)
START = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)
END = START + timedelta(hours=1)
START_MS, END_MS = (int(instant.timestamp() * 1000) for instant in (START, END))
POINTS = ((49.67, 9.74), (49.67, 9.77))


class LocalWeekTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("week-local")
        cls.other = get_user_model().objects.create_user("week-local-other")

    @skipUnless(apps.is_installed("tracks"), "Tracks sind deaktiviert.")
    def test_confirmed_and_plausible_imported_hikes_use_corrected_track_data(self):
        from tracks.models import Hike, HikeVisit, Track

        def track(source, distance, owner=None, **extra):
            return Track.objects.create(
                owner=owner or self.owner, source_id=source, source_sha256="a" * 64, original_gpx=b"",
                started_at=START, ended_at=END, distance_m=distance, point_count=10, valid_point_count=10,
                segments=[], route_sample=POINTS, quality_issues={}, analysis_version=1, **extra,
            )

        confirmed = track("confirmed-test-track", 5000)
        hike = Hike.objects.create(owner=self.owner, name="Waldweg", standard_track=confirmed)
        HikeVisit.objects.create(hike=hike, track=confirmed, confirmed=True)
        HikeVisit.objects.create(hike=hike, timeline_day=DAY, confirmed=True)
        track("1234", 4000, moving_time_s=2400)
        track("android-" + "A" * 22, 3000)
        track("4567", 4500, moving_time_s=400)
        track("android-" + "B" * 22, 2500, max_speed_kmh=70)
        track("5555", 3500, owner=self.other)
        track("synthetic-test", 2000)

        intervals, limited = local_intervals(self.owner, DAY, DAY, {"tracks"})
        self.assertTrue(limited)
        self.assertCountEqual(intervals, [
            Interval(START_MS, END_MS, distance, "hike" if distance == 5000 else "walk", "track", POINTS) for distance in (5000, 4000, 3000)
        ])

    @skipUnless(apps.is_installed("timeline") and apps.is_installed("lunch"), "Standorttagebuch ist deaktiviert.")
    def test_diary_uses_ordered_owned_fixes_and_confident_matched_distances(self):
        from accounts.models import Account
        from core.tests.profiles import full_account
        from lunch.models import LocationDiaryPoint
        from timeline.mode_models import MovementDay

        owner_account = full_account(user=self.owner)
        other_account = full_account(user=self.other)

        def point(account, instant, coordinates):
            latitude, longitude = coordinates
            data = LocationDiaryPoint.objects.create(
                account=account, point_id=uuid4(), recorded_at=instant, latitude=latitude, longitude=longitude,
                accuracy=5,
            )
            return f"{account.pk}:{data.point_id}"

        last_ref = point(owner_account, END, POINTS[1])
        foreign_ref = point(other_account, START, (49.7, 9.8))
        first_ref = point(owner_account, START, POINTS[0])
        MovementDay.objects.create(owner=self.owner, day=DAY, segments=[
            {"start": START_MS, "end": END_MS, "mode": "foot", "distance_m": 800,
             "point_ids": [first_ref, foreign_ref, last_ref], "geometry": [[0, 0], [1, 1]]},
            {"start": START_MS, "end": END_MS, "mode": "car", "distance_m": 1600,
             "matched_distance_m": 2000, "map_uncertain": False},
            {"start": START_MS, "end": END_MS, "mode": "unknown", "distance_m": 100,
             "matched_distance_m": 300, "map_uncertain": True},
        ])

        intervals, limited = local_intervals(self.owner, DAY, DAY, {"timeline"})
        self.assertFalse(limited)
        self.assertEqual(intervals, [
            Interval(START_MS, END_MS, 800, "walk", "diary", POINTS),
            Interval(START_MS, END_MS, 2000, "car", "diary"),
            Interval(START_MS, END_MS, 100, "other", "diary"),
        ])
