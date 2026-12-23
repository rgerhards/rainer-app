from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .day_cache import cached_day_map, cached_days
from .models import DayMapCache, TimelinePoint, TimelineRecord


class DayCacheTests(TestCase):
    day = date(2026, 1, 3)

    def setUp(self):
        self.owner = get_user_model().objects.create_user("day-owner")

    def add_position(self):
        record = TimelineRecord.objects.create(
            owner=self.owner, kind="position", local_start=self.day, sha256="d" * 64,
        )
        TimelinePoint.objects.create(record=record, ordinal=0, latitude=47.123456, longitude=11.2)
        return record

    def test_empty_day_late_import_and_removal(self):
        self.assertEqual(cached_day_map(self.owner, self.day), ([], False, []))
        with patch("timeline.maps.combine_day_map", side_effect=AssertionError):
            self.assertEqual(cached_day_map(self.owner, self.day), ([], False, []))
        record = self.add_position()
        with patch("timeline.maps.timed_track_segments", side_effect=AssertionError):
            result = cached_day_map(self.owner, self.day)
        self.assertEqual(result[0], [[[47.123456, 11.2]]])
        self.assertEqual(list(cached_days(self.owner)), [self.day])
        self.assertEqual(cached_day_map(self.owner, self.day), result)
        other = get_user_model().objects.create_user("other")
        self.assertEqual(cached_day_map(other, self.day), ([], False, []))
        record.delete()
        self.assertEqual(cached_day_map(self.owner, self.day), ([], False, []))

    def test_corruption_and_version_change_rebuild(self):
        self.add_position()
        result = cached_day_map(self.owner, self.day)
        row = DayMapCache.objects.get()
        self.assertNotIn(b"47.123456", bytes(row.encrypted_data))
        DayMapCache.objects.update(encrypted_data=b"damaged")
        self.assertEqual(cached_day_map(self.owner, self.day), result)
        with patch("timeline.day_cache.MAP_VERSION", 2), patch(
            "timeline.maps._day_point_segments", return_value=([], True),
        ):
            self.assertEqual(cached_day_map(self.owner, self.day), ([], True, []))
