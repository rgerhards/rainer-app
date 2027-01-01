import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from core.tests.profiles import full_account

from . import foot_cache
from .location_diary import diary_map
from .mode_models import MovementDay
from .models import DiaryWaypoint
from .modes import analyze_day


START = datetime(2026, 12, 26, 10, tzinfo=timezone.utc)
DAY = START.date()


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
@override_settings(OSRM_URL="")
class FootCacheTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        point_model = apps.get_model("lunch", "LocationDiaryPoint")
        for username in ("walker", "other-walker"):
            owner = get_user_model().objects.create_user(username=username)
            account = full_account(user=owner)
            session = uuid4()
            points = point_model.objects.bulk_create([
                point_model(
                    account=account, session_id=session, point_id=uuid4(),
                    recorded_at=START + timedelta(seconds=i * 5), accuracy=1,
                    latitude=49 + i * 0.00006, longitude=9.00004,
                )
                for i in range(12)
            ])
            if username == "walker":
                cls.owner, cls.points = owner, points
            else:
                cls.other = owner

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "footways.json"
        self.write_footway(9)
        settings = self.settings(FOOT_OSM_FILE=str(self.path))
        settings.enable()
        self.addCleanup(settings.disable)
        analyze_day(self.owner, DAY)
        analyze_day(self.other, DAY)

    def write_footway(self, longitude):
        way = {"type": "way", "nodes": [1, 2], "tags": {"highway": "track"},
               "geometry": [{"lat": 49, "lon": longitude}, {"lat": 49.002, "lon": longitude}]}
        self.path.write_text(json.dumps({"elements": [way]}), encoding="utf-8")

    def test_map_reads_saved_geometry_only_for_the_owner(self):
        with patch("timeline.foot_display._index") as index:
            self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
            index.assert_not_called()
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
        stored = MovementDay.objects.get(owner=self.owner, day=DAY).walk_geometry
        with patch("timeline.foot_display._index") as index:
            raw, _, source = diary_map(self.owner, DAY)
            self.assertEqual(source["footSegments"], next(iter(stored.values()))["footSegments"])
            self.assertNotEqual(source["footSegments"]["0"], raw[0])
            self.assertEqual(raw[0][5][1], self.points[5].longitude)
            self.assertNotIn("footSegments", diary_map(self.other, DAY)[2])
            self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "cached")
            index.assert_not_called()

    @override_settings(OSRM_URL="http://routing:5000", VALHALLA_URL="http://valhalla:8002",
                       DIARY_ROUTER_USER="walker")
    @patch("timeline.valhalla_walk.request_valhalla")
    def test_pedestrian_profile_is_cached_separately_and_preserves_endpoints(self, request):
        from .routing_comparison import compare_day
        foot_cache.analyze_walks(self.owner, DAY)
        request.return_value = {"matched_points": [
            {"type": "matched", "lat": point.latitude, "lon": 9.00008} for point in self.points
        ]}
        comparison = compare_day(self.owner, DAY)
        self.assertNotIn("valhalla_render", comparison)
        self.assertEqual(request.call_args.args[2]["costing"], "pedestrian")
        request.reset_mock()
        raw, _, source = diary_map(self.owner, DAY, router="valhalla")
        path = source["footSegments"]["0"]
        self.assertEqual((path[0], path[-1]), (raw[0][0], raw[0][-1]))
        self.assertAlmostEqual(path[5][1], 9.00008)
        self.assertAlmostEqual(diary_map(self.owner, DAY)[2]["footSegments"]["0"][5][1], 9)
        request.assert_not_called()

    def test_version_and_extract_updates_invalidate_walk_without_road_analysis(self):
        foot_cache.analyze_walks(self.owner, DAY)
        original = MovementDay.objects.get(owner=self.owner, day=DAY)
        with patch.object(foot_cache, "WALK_VERSION", foot_cache.WALK_VERSION + 1):
            self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
            self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
            self.write_footway(9.00001)
            self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
            self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
            self.assertAlmostEqual(diary_map(self.owner, DAY)[2]["footSegments"]["0"][5][1], 9.00001)
        current = MovementDay.objects.get(owner=self.owner, day=DAY)
        self.assertEqual(current.algorithm_version, original.algorithm_version)
        self.assertEqual(current.analyzed_at, original.analyzed_at)

    def test_changed_point_and_manual_anchor_invalidate_saved_geometry(self):
        foot_cache.analyze_walks(self.owner, DAY)
        point = self.points[5]
        point.longitude += 0.00001
        point.save(update_fields=["longitude"])
        self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
        analyze_day(self.owner, DAY)
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
        DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=point.point_id,
            after_point=self.points[6].point_id, latitude=point.latitude, longitude=9.00005,
            recorded_at=point.recorded_at + timedelta(seconds=2),
        )
        self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
        self.assertTrue(diary_map(self.owner, DAY)[2]["segmentWaypoints"])

    def test_flight_visibility_uses_matching_segment_indices(self):
        first = self.points[0]
        before = type(first).objects.create(
            account=first.account, session_id=first.session_id, point_id=uuid4(),
            recorded_at=START - timedelta(seconds=60), latitude=49.1, longitude=9, accuracy=1,
        )
        with patch("timeline.location_diary._flights", return_value=({(before.pk, first.pk)}, {})):
            self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
            with patch("timeline.foot_display._index") as index:
                for enabled in (True, False):
                    raw, _, source = diary_map(self.owner, DAY, flights_enabled=enabled)
                    self.assertEqual(len(raw), 1 if enabled else 2)
                    self.assertEqual(len(source["footSegments"][str(len(raw) - 1)]), len(raw[-1]))
                index.assert_not_called()

    def test_invalid_extract_is_retried_after_replacement(self):
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "pending")
        self.assertTrue(MovementDay.objects.get(owner=self.owner, day=DAY).walk_pending)
        self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
        self.write_footway(9)
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
        self.assertFalse(MovementDay.objects.get(owner=self.owner, day=DAY).walk_pending)
        self.assertIn("footSegments", diary_map(self.owner, DAY)[2])

    def test_extract_without_a_matching_path_is_a_completed_result(self):
        self.write_footway(10)
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "updated")
        self.assertFalse(MovementDay.objects.get(owner=self.owner, day=DAY).walk_pending)
        self.assertNotIn("footSegments", diary_map(self.owner, DAY)[2])
        self.assertEqual(foot_cache.analyze_walks(self.owner, DAY), "cached")
