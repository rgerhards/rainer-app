from itertools import pairwise
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, override_settings

from .manual_routing import manual_shapes


LOCAL_ROUTER = "http://osrm.internal"
ANCHORS = [[49.0, 9.0], [49.0, 9.001], [49.0, 9.002], [49.0, 9.003]]


def _step(*points):
    return {"geometry": {"type": "LineString", "coordinates": [p[::-1] for p in points]}}


def _leg(start, end):
    mid = [start[0] + 0.00005, (start[1] + end[1]) / 2]
    return {"steps": [_step(start, mid), _step(mid, end)]}


def _route(points):
    snapped = [[lat + 0.00005, lon] for lat, lon in points]
    return {
        "waypoints": [{"distance": 6} for _ in points],
        "routes": [{"legs": [_leg(a, b) for a, b in pairwise(snapped)]}],
    }


@override_settings(OSRM_URL=LOCAL_ROUTER, FOOT_OSM_FILE="")
class ManualRoutingTests(SimpleTestCase):
    def setUp(self):
        self.owner = uuid4()

    def shapes(self, points=ANCHORS):
        return manual_shapes(self.owner, points, deadline=monotonic() + 10)

    @patch("timeline.manual_routing.request_osrm")
    def test_road_uses_leg_geometry_and_keeps_exact_manual_locations(self, request):
        request.return_value = _route(ANCHORS)
        line = self.shapes()["road"]

        self.assertEqual(line[0], ANCHORS[0])
        self.assertEqual(line[-1], ANCHORS[-1])
        self.assertEqual([point for point in line if point in ANCHORS], ANCHORS)
        self.assertGreater(len(line), len(ANCHORS))
        method, points, options, timeout = request.call_args.args
        self.assertEqual((method, points), ("route", ANCHORS))
        self.assertIn("steps=true", options)
        self.assertIn("radiuses=100;25;25;100", options)
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 2)

    @patch("timeline.manual_routing.request_osrm")
    def test_rejects_distant_via_missing_leg_and_disconnected_steps(self, request):
        distant = _route(ANCHORS)
        distant["waypoints"][1]["distance"] = 26
        incomplete = _route(ANCHORS)
        incomplete["routes"][0]["legs"].pop()
        misplaced = _route(ANCHORS)
        misplaced["routes"][0]["legs"][0] = _leg([49.00005, 9.0], [49.0005, 9.001])
        disconnected = _route(ANCHORS)
        disconnected["routes"][0]["legs"][0]["steps"][-1] = _step([49, 9.01], [49.00005, 9.001])
        for answer in (distant, incomplete, misplaced, disconnected):
            with self.subTest(answer=answer):
                request.return_value = answer
                self.assertEqual(self.shapes(), {})

    @patch("timeline.manual_routing.request_osrm")
    def test_cache_scopes_geometry_to_owner_ordered_coordinates_and_configuration(self, request):
        request.side_effect = lambda method, points, options, timeout: _route(points)
        initial = self.shapes()
        self.assertEqual(self.shapes(), initial)
        self.assertEqual(manual_shapes(self.owner, ANCHORS, deadline=monotonic() - 1), initial)
        self.assertEqual(request.call_count, 1)

        self.shapes(ANCHORS[::-1])
        self.owner = uuid4()
        self.shapes()
        with self.settings(OSRM_URL="http://alternative-osrm.internal"):
            self.shapes()
        self.assertEqual(request.call_count, 4)

    @patch("timeline.manual_routing.request_osrm")
    def test_failure_falls_back_and_deadline_prevents_new_requests(self, request):
        request.side_effect = TimeoutError
        self.assertEqual(self.shapes(), {})
        self.assertEqual(manual_shapes(self.owner, ANCHORS, deadline=monotonic() - 1), {})
        self.assertEqual(request.call_count, 1)
        request.side_effect = None
        request.return_value = _route(ANCHORS)
        self.assertIn("road", self.shapes())

    @patch("timeline.manual_routing._foot_version")
    @patch("timeline.manual_routing._index")
    @patch("timeline.manual_routing.request_osrm")
    def test_foot_matches_only_supported_legs_and_preserves_every_anchor(self, request, index, version):
        request.side_effect = TimeoutError
        version.return_value = ("foot.json", 1)
        turn = [49.0001, 9.0015]

        def sparse(points):
            if points == ANCHORS[1:3]:
                return {0: [points[0], turn, points[-1]]}
            return {}

        index.return_value.sparse_edges.side_effect = sparse
        expected = {"foot": [*ANCHORS[:2], turn, *ANCHORS[2:]]}
        self.assertEqual(self.shapes(), expected)
        self.assertEqual(self.shapes(), expected)
        self.assertEqual(index.call_count, 1)
        version.return_value = ("foot.json", 2)
        self.assertEqual(self.shapes(), expected)
        self.assertEqual(index.call_count, 2)
