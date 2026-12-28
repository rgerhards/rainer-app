from datetime import datetime, timedelta, timezone
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.tests.profiles import full_account

from .location_diary import _segments, diary_map


START = datetime(2026, 6, 20, 12, tzinfo=timezone.utc)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class LocationDiaryFlightTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="flight-diary-owner")
        cls.account = full_account(user=cls.owner)
        cls.session = uuid4()

    def sample(self, minute, longitude, **overrides):
        values = {
            "account": self.account, "point_id": uuid4(), "session_id": self.session,
            "recorded_at": START + timedelta(minutes=minute), "latitude": 0, "longitude": longitude,
            "accuracy": 8, **overrides,
        }
        return apps.get_model("lunch", "LocationDiaryPoint").objects.create(**values)

    def day_map(self):
        geometry, limited, source = diary_map(self.owner, START.date(), flights_enabled=True)
        self.assertFalse(limited)
        return geometry, source

    def test_two_flight_points_with_delayed_fix_and_switch(self):
        self.sample(0, 0)
        self.sample(23, 2.4, accuracy=200, missed=True)
        geometry, source = self.day_map()
        self.assertTrue(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [[[0, 0], [0, 2.4]]])
        self.assertEqual(len(geometry), 2)
        geometry, _, source = diary_map(self.owner, START.date(), flights_enabled=False)
        self.assertFalse(source["flightDetected"])
        self.assertEqual(geometry, [[[0, 0]]])

    def test_sustained_flight_samples_remain_continuous(self):
        points = [
            self.sample(minute, longitude) for minute, longitude in [(0, 0), (1, 0.12), (2, 0.24), (3, 0.36)]
        ]

        geometry, source = self.day_map()

        self.assertTrue(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [])
        self.assertEqual(source["gaps"], [])
        self.assertEqual(geometry, [[[0, 0], [0, 0.12], [0, 0.24], [0, 0.36]]])
        self.assertFalse(source["editableSegments"])

        # Movement inference still uses the ground-only paths, so it cannot classify these links as drives.
        ground_segments, _ = _segments(points, lambda *_: None)
        self.assertEqual([len(segment) for segment in ground_segments], [1, 1, 1, 1])

    def test_flight_bridges_only_missing_fixes_with_measured_support_on_both_sides(self):
        for minute, longitude in [(0, 0), (1, 0.12), (2, 0.24)]:
            self.sample(minute, longitude)
        self.sample(4, 0.48, missed=True)
        for minute, longitude in [(5, 0.60), (6, 0.72)]:
            self.sample(minute, longitude)
        self.sample(8, 0.96, missed=True)

        geometry, source = self.day_map()

        self.assertTrue(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [[[0, 0.24], [0, 0.48]]])
        self.assertEqual([len(segment) for segment in geometry], [3, 3, 1])
        flight_gap, unsupported_gap = source["gaps"]
        self.assertTrue(flight_gap["flight"])
        self.assertFalse(flight_gap["connected"])
        self.assertFalse(unsupported_gap.get("flight"))

    def test_stationary_to_stationary_fast_spike_does_not_count_as_flight(self):
        self.sample(0, 0)
        spike = self.sample(1, 0.12)
        self.sample(2, 0)

        geometry, source = self.day_map()

        self.assertFalse(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [])
        self.assertEqual(geometry, [[[0, 0]], [[0, 0]]])
        self.assertEqual(source["excluded"], 1)
        spike.refresh_from_db()
        self.assertEqual(spike.longitude, 0.12)

    def test_high_speed_ground_journey_does_not_count_as_flight(self):
        for minute, longitude in [(0, 0), (5, 0.24), (10, 0.48), (15, 0.72)]:
            self.sample(minute, longitude)

        _, source = self.day_map()

        self.assertFalse(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [])

    def test_no_flight_bridge_across_a_recorded_pause_or_session_change(self):
        for minute, longitude in [(0, 0), (1, 0.12), (2, 0.24), (4, 0.48), (5, 0.60), (6, 0.72)]:
            self.sample(minute, longitude)
        second_session = uuid4()
        for minute, longitude in [(9, 1.08), (10, 1.20), (11, 1.32)]:
            self.sample(minute, longitude, session_id=second_session)

        def rest_between(before, after):
            return "wifi" if before.recorded_at < START + timedelta(minutes=3) < after.recorded_at else None

        with patch("timeline.location_diary.rest_intersections", return_value=(rest_between, set())):
            geometry, source = self.day_map()

        self.assertTrue(source["flightDetected"])
        self.assertEqual(source["flightGaps"], [])
        self.assertEqual([len(segment) for segment in geometry], [3, 3, 3])
        self.assertTrue(source["gaps"][0]["wifi"])
