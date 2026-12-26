from datetime import date, datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .maps import mixed_day_map
from .models import TimelinePoint, TimelineRecord


DAY = date(2026, 3, 29)


def _time(minute):
    return datetime(2026, 3, 29, 10, minute, tzinfo=timezone.utc)


class MixedDayMapTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="mixed-map-owner")

    def google_path(self, minutes, ordinals=None):
        record = TimelineRecord.objects.create(
            owner=self.owner, kind="timelinePath", sha256="g" * 64, local_start=DAY, local_end=DAY,
        )
        for ordinal, minute in zip(ordinals or range(len(minutes)), minutes):
            TimelinePoint.objects.create(
                record=record, ordinal=ordinal, observed_at=_time(minute) if minute is not None else None,
                latitude=40 + ordinal, longitude=9,
            )

    def flight(self):
        record = TimelineRecord.objects.create(
            owner=self.owner, kind="activity", sha256="f" * 64, local_start=DAY, local_end=DAY,
            started_at=_time(0), ended_at=_time(50),
            payload={"activity": {"topCandidate": {"type": "FLYING"}}},
        )
        for ordinal, minute in enumerate((0, 50)):
            TimelinePoint.objects.create(
                record=record, ordinal=ordinal, observed_at=_time(minute),
                latitude=39 + 6 * ordinal, longitude=9,
            )
        return record

    def test_estimates_only_within_flight_and_separate_from_geometry(self):
        self.flight()
        self.google_path([2, 6, 34, 36], [0, 1, 2, 4])
        self.assertNotIn("flightGaps", mixed_day_map(self.owner, DAY, flights_enabled=False)[2][0])
        segments, limited, legend = mixed_day_map(self.owner, DAY)
        self.assertFalse(limited)
        self.assertIn([[40, 9], [41, 9]], segments)
        self.assertIn([[42, 9]], segments)
        self.assertEqual(legend[0]["flightGaps"], [
            [[39, 9], [40, 9]], [[41, 9], [42, 9]],
            [[42, 9], [44, 9]], [[44, 9], [45, 9]],
        ])

    def test_endpoint_only_and_suppression(self):
        flight = self.flight()
        self.assertEqual(mixed_day_map(self.owner, DAY)[2][0]["flightGaps"], [[[39, 9], [45, 9]]])
        with patch("timeline.maps.DAY_POINT_LIMIT", 1):
            self.assertNotIn("flightGaps", mixed_day_map(self.owner, DAY)[2][0])
        with patch("timeline.maps.timed_track_segments", return_value=(
            [[(_time(10), [50, 9]), (_time(25), [51, 9])]], False,
        )):
            self.assertNotIn("flightGaps", mixed_day_map(self.owner, DAY)[2][0])
        flight.payload = {"activity": {"topCandidate": {"type": "IN_TRAIN"}}}
        flight.save()
        self.assertNotIn("flightGaps", mixed_day_map(self.owner, DAY)[2][0])

    @patch("timeline.maps.timed_track_segments")
    @patch("timeline.maps.timed_health_segments")
    def test_timed_sources_replace_google_only_over_their_union(self, health, tracks):
        self.google_path([0, 5, 10, 15, 20, 25, 30, 35, 40, 45])
        tracks.return_value = ([[
            (_time(10), [50, 9]), (_time(25), [51, 9]),
        ]], False)
        health.return_value = ([[
            (_time(18), [60, 9]), (_time(30), [61, 9]),
        ], [
            (_time(40), [62, 9]), (_time(41), [63, 9]),
        ]], True)

        segments, limited, legend = mixed_day_map(self.owner, DAY)
        self.assertEqual(segments, [
            [[40, 9], [41, 9]], [[47, 9]], [[49, 9]],
            [[50, 9], [51, 9]], [[60, 9], [61, 9]], [[62, 9], [63, 9]],
        ])
        self.assertTrue(limited)
        self.assertEqual([(source["key"], source["segments"]) for source in legend], [
            ("google", 3), ("tracks", 1), ("health", 2),
        ])
        tracks.assert_called_once_with(self.owner, DAY, events=[])
        health.assert_called_once_with(self.owner, DAY)

    @patch("timeline.maps.timed_track_segments", return_value=([], False))
    @patch("timeline.maps.timed_health_segments")
    def test_google_line_never_bridges_a_gps_span_between_its_points(self, health, tracks):
        self.google_path([0, 50])
        health.return_value = ([[
            (_time(15), [60, 9]), (_time(35), [61, 9]),
        ]], False)

        segments, limited, _ = mixed_day_map(self.owner, DAY)
        self.assertEqual(segments, [[[40, 9]], [[41, 9]], [[60, 9], [61, 9]]])
        self.assertFalse(limited)

    @patch("timeline.maps.timed_track_segments", return_value=([], False))
    @patch("timeline.maps.timed_health_segments")
    def test_routes_without_point_times_cannot_cover_google(self, health, tracks):
        self.google_path([0, None, 15], ordinals=[0, 1, 3])
        # Older TCX exports use the workout date for placement, with no point-time span.
        health.return_value = ([[
            (_time(15), [60, 9]), (_time(15), [61, 9]),
        ]], False)

        segments, _, _ = mixed_day_map(self.owner, DAY)
        self.assertEqual(segments, [[[40, 9]], [[41, 9]], [[43, 9]], [[60, 9], [61, 9]]])
