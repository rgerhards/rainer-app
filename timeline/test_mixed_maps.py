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
        for source in (tracks, health):
            source.assert_called_once_with(self.owner, DAY)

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

    @patch("timeline.maps.timed_track_segments", return_value=([], False))
    @patch("timeline.maps.timed_health_segments")
    def test_connections_use_raw_approach_and_first_uncovered_return_point(self, health, tracks):
        self.google_path([20, 29, 30])
        for point in TimelinePoint.objects.all():
            point.latitude = 49.95 if point.ordinal else 50
            point.save()
        position = TimelineRecord.objects.create(
            owner=self.owner, kind="position", local_start=DAY, sha256="p" * 64,
        )
        TimelinePoint.objects.create(record=position, ordinal=0, observed_at=_time(1), latitude=49.95, longitude=9)
        stranger = get_user_model().objects.create_user("other-route")
        foreign = TimelineRecord.objects.create(owner=stranger, kind="position", local_start=DAY, sha256="x" * 64)
        TimelinePoint.objects.create(record=foreign, ordinal=0, observed_at=_time(9), latitude=50, longitude=9)
        health.return_value = ([[(_time(10), [50, 9]), (_time(21), [50.001, 9])]], False)
        segments, limited, legend = mixed_day_map(self.owner, DAY)
        self.assertFalse(limited)
        self.assertEqual([s["key"] for s in legend], ["google", "connection", "health"])
        self.assertEqual(segments[1:3], [
            [[49.95, 9], [50, 9]], [[50.001, 9], [49.95, 9]],
        ])
        self.assertEqual(len(segments), 4)

    @patch("timeline.maps.timed_health_segments", return_value=([], False))
    @patch("timeline.maps.timed_track_segments")
    def test_no_link_across_another_track_or_long_gap(self, tracks, health):
        self.google_path([0])
        tracks.return_value = ([
            [(_time(5), [40, 9]), (_time(10), [40.01, 9])],
            [(_time(15), [40.02, 9]), (_time(20), [40.03, 9])],
        ], False)
        self.assertNotIn("connection", [s["key"] for s in mixed_day_map(self.owner, DAY)[2]])
        tracks.return_value = ([[(_time(35), [40.02, 9]), (_time(40), [40.03, 9])]], False)
        self.assertNotIn("connection", [s["key"] for s in mixed_day_map(self.owner, DAY)[2]])
