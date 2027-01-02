from collections import defaultdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .walk_context import walk_bridges


START = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)


class WalkContextTests(SimpleTestCase):
    def setUp(self):
        self.owner = object()
        self.points = [
            SimpleNamespace(account_id=7, session_id=3, point_id=i, missed=False, accuracy=5,
                            latitude=49 + offset / 111_200, longitude=9,
                            recorded_at=START + timedelta(seconds=t))
            for i, (offset, t) in enumerate([(0, 0), (150, 150), (193, 305), (241, 444), (391, 594)])
        ]
        self.summary = {"movement": [
            {"mode": mode, "segment": 0, "from_index": a, "to_index": b}
            for mode, a, b in [("foot", 0, 1), ("unknown", 1, 3), ("foot", 3, 4)]
        ], "segmentWaypoints": {}}
        self.rows = defaultdict(list)
        self.conflicts = defaultdict(list)
        self.telemetry = self.enterContext(patch("timeline.walk_context._telemetry",
                                                  return_value=(self.rows, self.conflicts)))
        self.health = self.enterContext(patch("timeline.walk_context.timed_health_segments", return_value=([], False)))

    def bridges(self):
        return walk_bridges(self.owner, START.date(), self.summary, [self.points])

    def measurement(self, i):
        p = self.points[i]
        row = SimpleNamespace(point_id=i, recorded_at=p.recorded_at, mode="periodic", interval_s=150,
                              missed_intervals=0, idle_mode="active", end_idle_mode="active", result="fix",
                              trigger="activity" if i == 3 else "interval")
        self.rows[7, 3].append(row)
        return row

    def test_periodic_fixes_and_activity_resume_without_health(self):
        self.measurement(2)
        self.measurement(3)
        self.assertEqual(self.bridges(), {(0, 1), (0, 2)})
        self.assertEqual(self.summary["movement"][1]["mode"], "unknown")
        self.health.assert_not_called()

    def test_regular_diary_without_telemetry(self):
        self.assertEqual(self.bridges(), {(0, 1), (0, 2)})
        self.health.assert_not_called()

    def test_both_providers_split_the_same_pause_without_changing_classification(self):
        from .foot_cache import _fingerprint
        from .foot_display import add_diary_paths
        from .valhalla_walk import compare_walks

        s, segments = self.summary, [self.points]
        original = _fingerprint(s, segments)
        s["_bridges"] = sorted(self.bridges())
        key = _fingerprint(s, segments)
        self.assertNotEqual(original, key)
        line = [[p.latitude, p.longitude] for p in self.points[1:4:2]]
        with self.settings(FOOT_OSM_FILE="local"), patch("timeline.foot_display._index") as index:
            index.return_value.sparse_edges.return_value = {0: line}
            add_diary_paths(s, segments)
        with patch("timeline.valhalla_walk._diary_data", return_value=(segments, False, s)), \
                patch("timeline.valhalla_walk.walk_shape", return_value=line):
            walks, pending = compare_walks(self.owner, START.date(), True, [], None)
        self.assertFalse(pending)
        self.assertEqual(walks[key]["footEdges"], s["footEdges"])
        edges = s["footEdges"]["0"]
        self.assertEqual(set(edges), {"1", "2"})
        self.assertEqual(edges["1"][-1], edges["2"][0])
        self.assertEqual(s["movement"][1]["mode"], "unknown")

    def test_reject_shortcut_away_from_intermediate_fix(self):
        from .foot_display import _split_pause

        line = [[49, 9], [49.001, 9]]
        self.assertIsNone(_split_pause(line, [line[0], [49.0005, 9.001], line[1]]))

    def test_manual_gap_vehicle_and_recording_boundaries(self):
        self.summary["segmentWaypoints"]["2"] = [{"lat": 49, "lon": 9}]
        self.assertFalse(self.bridges())
        self.summary["segmentWaypoints"].clear()
        self.points[2].missed = True
        self.assertFalse(self.bridges())
        self.points[2].missed = False
        self.summary["movement"][2]["mode"] = "car"
        self.assertFalse(self.bridges())
        self.summary["movement"][2]["mode"] = "foot"
        self.points[2].session_id = 4
        self.assertFalse(self.bridges())
        self.telemetry.assert_not_called()
        self.health.assert_not_called()

    def test_telemetry_veto_cannot_be_overridden_by_health(self):
        for field, value in [("missed_intervals", 1), ("idle_mode", "deep"), ("end_idle_mode", "light"),
                             ("trigger", "car_start"), ("trigger", "deep_drive"),
                             ("result", "timeout"), ("interval_s", 60)]:
            with self.subTest(field=field):
                self.rows.clear()
                setattr(self.measurement(2), field, value)
                self.assertFalse(self.bridges())
        self.rows.clear()
        self.conflicts[7, 3].append(self.points[2].recorded_at)
        self.assertFalse(self.bridges())
        self.health.assert_not_called()

    def test_uncertain_single_edge_needs_spatially_and_temporally_matching_health(self):
        self.summary["movement"][1]["to_index"] = 2
        self.summary["movement"][2]["from_index"] = 2
        self.assertFalse(self.bridges())
        self.health.assert_called_once_with(self.owner, START.date())
        start = self.points[1]
        track = [(start.recorded_at + timedelta(seconds=i * 10), [start.latitude + i * 0.000026, 9])
                 for i in range(16)]
        self.health.return_value = ([track], False)
        self.assertEqual(self.bridges(), {(0, 1)})
        for bad in [[(t + timedelta(minutes=5), xy) for t, xy in track],
                    [(t, [xy[0], 10]) for t, xy in track],
                    track[:4] + track[-4:],
                    [(start.recorded_at, xy) for _, xy in track]]:
            self.health.return_value = ([bad], False)
            self.assertFalse(self.bridges())
