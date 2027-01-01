from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase

from .walk_window import MAX_WINDOW_REQUESTS, improve_windows


def xy(x, y=0):
    return [y / 111_195, x / 111_195]


def fix(i, accuracy=4):
    lat, lon = xy(i * 155)
    return SimpleNamespace(
        latitude=lat, longitude=lon, accuracy=accuracy,
        recorded_at=datetime(2026, 12, 24, 10, tzinfo=timezone.utc) + timedelta(seconds=i * 150),
    )


class WalkWindowTests(SimpleTestCase):
    def setUp(self):
        self.fixes = [fix(0), fix(1, 16.59), fix(2)]
        self.summary = {"movement": [{"mode": "foot", "segment": 0, "from_index": 0, "to_index": 2}],
                        "points": [[{"id": str(i)} for i in range(3)]], "segmentWaypoints": {}}
        self.geometry = {"footEdges": {"0": {"0": [xy(0), xy(155)]}}}
        self.line = [xy(0), xy(80), xy(80, 56), xy(230, 56), xy(230), xy(310)]
        self.route = Mock(return_value=self.line)

    def apply(self):
        improve_windows(self.summary, [self.fixes], self.geometry, self.route)

    def test_loose_interior_fix_allows_connected_detour_and_keeps_raw_samples(self):
        before = deepcopy(self.fixes)
        self.apply()
        self.route.assert_called_once_with([xy(0), xy(310)])
        edges = self.geometry["footEdges"]["0"]
        self.assertEqual(edges["0"][-1], edges["1"][0])
        self.assertAlmostEqual(edges["0"][-1][0], xy(155, 56)[0])
        self.assertEqual(self.fixes, before)

    def test_precise_fix_or_excessive_detour_is_not_replaced(self):
        before = deepcopy(self.geometry)
        self.fixes[1].accuracy = 11
        self.apply()
        self.assertEqual(self.geometry, before)
        self.fixes[1].accuracy = 16.59
        self.route.return_value = [xy(0), xy(100, 210), xy(155), xy(310)]
        self.apply()
        self.assertEqual(self.geometry, before)
        self.route.return_value = self.line
        self.fixes[1].recorded_at = self.fixes[0].recorded_at + timedelta(seconds=70)
        self.apply()
        self.assertEqual(self.geometry, before)

    def test_no_request_for_complete_manual_parking_or_mixed_sections(self):
        edges = self.geometry["footEdges"]["0"]
        edges["1"] = [xy(155), xy(310)]
        self.apply()
        del edges["1"]
        self.summary["segmentWaypoints"] = {"1": [{"lat": 49, "lon": 9}]}
        self.apply()
        self.summary["segmentWaypoints"].clear()
        self.summary["movement"].append({"mode": "car", "segment": 0, "from_index": 2,
                                         "to_index": 3, "parking_return": True})
        self.apply()
        self.summary["movement"].pop()
        self.summary["movement"][0]["to_index"] = 1
        self.apply()
        self.route.assert_not_called()

    def test_route_must_not_cut_across_a_bend(self):
        self.fixes[1].latitude = xy(155, 60)[0]
        self.fixes[1].accuracy = 20
        self.route.return_value = [xy(0), xy(155), xy(310)]
        self.apply()
        self.assertNotIn("1", self.geometry["footEdges"]["0"])

    def test_recording_breaks_veto_windows(self):
        for field in ("after_exclusion", "missed"):
            setattr(self.fixes[1], field, True)
            self.apply()
            setattr(self.fixes[1], field, False)
        self.route.assert_not_called()

    def test_detour_limit_uses_chord_even_for_a_bend(self):
        # A 490 m route passes through the measured bend (raw length 359 m)
        # but exceeds 1.55 times the 310 m endpoint distance.
        self.fixes[1].latitude = xy(155, 90)[0]
        self.route.return_value = [xy(0), xy(0, 90), xy(155, 90), xy(310, 90), xy(310)]
        before = deepcopy(self.geometry)
        self.apply()
        self.route.assert_called_once()
        self.assertEqual(self.geometry, before)
        # With less precise endpoints the extra 9.5 m fit the connector allowance.
        self.fixes[0].accuracy = self.fixes[-1].accuracy = 8
        self.apply()
        self.assertIn("1", self.geometry["footEdges"]["0"])

    def test_four_edge_window_preserves_all_indices(self):
        self.fixes = [fix(i, 16.59 if i == 2 else 4) for i in range(5)]
        self.summary["movement"][0]["to_index"] = 4
        self.route.side_effect = lambda pair: (
            [xy(0), xy(155), xy(235), xy(235, 56), xy(385, 56), xy(385), xy(465), xy(620)]
            if pair == [xy(0), xy(620)] else None
        )
        self.apply()
        edges = self.geometry["footEdges"]["0"]
        self.assertEqual(set(edges), {"0", "1", "2", "3"})
        for i in range(3):
            self.assertEqual(edges[str(i)][-1], edges[str(i + 1)][0])

    def test_bounded_calls_and_no_result_leave_geometry_untouched(self):
        self.fixes = [fix(i, 12) for i in range(50)]
        self.summary["movement"][0]["to_index"] = 49
        self.route.return_value = None
        before = deepcopy(self.geometry)
        self.apply()
        self.assertEqual(self.route.call_count, MAX_WINDOW_REQUESTS)
        self.assertEqual(self.geometry, before)
