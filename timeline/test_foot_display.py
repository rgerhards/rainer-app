from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .foot_display import add_diary_paths, add_foot_segments


def walk(seconds=5):
    start = datetime(2026, 12, 26, tzinfo=timezone.utc)
    return [(start + timedelta(seconds=i * seconds), [49 + i * 0.00006, 9.0]) for i in range(12)]


@override_settings(FOOT_OSM_FILE="/missing/extract.json")
class FootDisplayTests(SimpleTestCase):
    @patch("timeline.foot_display._index")
    def test_manual_edge_splits_walk_and_vehicle_fix_is_excluded(self, index):
        begin = datetime(2026, 1, 1, tzinfo=timezone.utc)
        fixes = [SimpleNamespace(latitude=49 + i * .002, longitude=9, accuracy=10,
                                 recorded_at=begin + timedelta(seconds=i * 150)) for i in range(6)]
        source = {
            "movement": [
                {"mode": "foot", "segment": 0, "from_index": 0, "to_index": 4},
                {"mode": "car", "segment": 0, "from_index": 4, "to_index": 5,
                 "map_kind": "drive", "parking_return": True},
            ],
            "points": [[{"id": str(i)} for i in range(6)]],
            "segmentWaypoints": {"1": [{"manual": True}]},
        }
        add_diary_paths(source, [fixes])
        call = index.return_value.sparse_edges.call_args
        self.assertEqual(call.kwargs["intervals"], [150, None, 150])
        self.assertEqual(call.kwargs["accuracies"], [10] * 4)
        self.assertTrue(call.kwargs["parked_end"])

    def test_missing_data_preserves_original(self):
        source = {}
        add_foot_segments(source, [walk()])
        self.assertEqual(source, {})

    @patch("timeline.foot_display._index")
    def test_gaps_and_fast_or_undated_traces(self, index):
        split = walk()[:5] + walk()[7:]
        split[5:] = [(t + timedelta(minutes=5), p) for t, p in split[5:]]
        source = {}
        add_foot_segments(source, [walk(1), walk(0), split, walk(60)])
        index.return_value.match.assert_not_called()
        self.assertEqual(source, {})

    @patch("timeline.foot_display._index")
    def test_display_copy_keeps_indices_and_boundaries(self, index):
        index.return_value.match.side_effect = lambda points: [[x, 9.00001] for x, _ in points]
        source = {}
        part = walk()
        add_foot_segments(source, [[], part])
        self.assertEqual(part, walk())
        replacement = source["footSegments"]["1"]
        self.assertEqual(len(replacement), len(part))
        self.assertEqual(replacement[0], part[0][1])
        self.assertEqual(replacement[-1], part[-1][1])
        self.assertEqual(replacement[1][1], 9.00001)
        segment = [SimpleNamespace(latitude=x, longitude=y, recorded_at=t, accuracy=5) for t, (x, y) in part]
        diary = {"movement": [{"mode": "foot", "segment": 0, "from_index": 0, "to_index": 11}]}
        add_diary_paths(diary, [segment])
        self.assertEqual(diary.pop("footSegments")["0"], replacement)
        segment[4].accuracy = 40
        add_diary_paths(diary, [segment])
        self.assertNotIn("footSegments", diary)

    @patch("timeline.foot_display._index")
    def test_sparse_diary_preserves_indices_and_rejects_bad_fixes(self, index):
        start = datetime(2026, 12, 26, tzinfo=timezone.utc)
        fixes = [SimpleNamespace(latitude=49 + i * 0.002, longitude=9, accuracy=12,
                                 recorded_at=start + timedelta(seconds=i * 150)) for i in range(5)]
        shape = [[49.002, 9], [49.003, 9.0001], [49.004, 9]]
        index.return_value.sparse_edges.return_value = {0: shape}
        section = {"mode": "foot", "segment": 0, "from_index": 1, "to_index": 4}
        diary = {"movement": [section]}
        add_diary_paths(diary, [fixes])
        self.assertEqual(diary.pop("footEdges"), {"0": {"1": shape}})
        fixes[1].accuracy = 40
        add_diary_paths(diary, [fixes])
        self.assertNotIn("footEdges", diary)
        fixes[1].accuracy = 12
        fixes[1].recorded_at -= timedelta(minutes=3)
        add_diary_paths(diary, [fixes])
        self.assertNotIn("footEdges", diary)
