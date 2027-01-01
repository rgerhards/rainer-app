import json
from copy import deepcopy
from io import BytesIO
from time import monotonic
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4

from django.test import SimpleTestCase

from core.valhalla import decode_shape, request_valhalla, ValhallaUnavailable
from tracks.gpx import distance_between
from .manual_routing import manual_shapes
from .movement_routing import DISPLAY_CONFIDENCE, RoutingUnavailable, context_route, road_match
from .test_drive_route import point, reply


BASE = "http://valhalla.internal:8002"
PROVIDER = "valhalla+" + BASE
ANCHORS = [[49.0, 9.0], [49.001, 9.0], [49.002, 9.0]]


def _encoded(points):
    previous = [0, 0]
    chars = []
    for pair in points:
        for i, coordinate in enumerate(pair):
            quantized = round(coordinate * 1_000_000)
            delta = quantized - previous[i]
            previous[i] = quantized
            value = (delta << 1) ^ (delta >> 31)
            while value >= 32:
                chars.append(chr((value & 31 | 32) + 63))
                value >>= 5
            chars.append(chr(value + 63))
    return "".join(chars)


def _path(shape):
    return {
        "shape": _encoded(shape),
        "matched_points": [
            {"lat": lat, "lon": lon, "type": "matched", "edge_index": 0}
            for lat, lon in ANCHORS
        ],
        "edges": [
            {"begin_shape_index": 0, "end_shape_index": len(shape) - 1,
             "length": sum(distance_between(a, b) for a, b in zip(shape, shape[1:])) / 1000,
             "end_node": {"elapsed_time": 14}},
        ],
        "confidence_score": 1.0,
        "alternate_paths": [],
    }


class ValhallaAdapterTests(SimpleTestCase):
    def setUp(self):
        self.fixes = [point(lat, i * 10, lon) for i, (lat, lon) in enumerate(ANCHORS)]

    @patch("core.valhalla.build_opener")
    def test_context_uses_break_through_and_geometric_validation(self, opener):
        opener.return_value.open.return_value = BytesIO(json.dumps(reply(ANCHORS, ANCHORS, [7, 7])).encode())
        self.assertEqual(context_route(PROVIDER, self.fixes)[0], ANCHORS)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, BASE + "/route")
        details = json.loads(request.data)
        self.assertEqual(details["shape_format"], "geojson")
        self.assertEqual([p["type"] for p in details["locations"]], ["break", "break_through", "break"])
        self.assertEqual([p["search_cutoff"] for p in details["locations"]], [35, 12, 35])
        self.assertEqual(opener.call_args.args[0].proxies, {})
        self.assertIsNone(opener.call_args.args[1].redirect_request())

    @patch("timeline.movement_routing.request_valhalla")
    def test_match_rejects_broken_or_ambiguous_path(self, request):
        request.return_value = _path(ANCHORS)
        distance = distance_between(ANCHORS[0], ANCHORS[-1])
        self.assertEqual(road_match(PROVIDER, self.fixes, distance), (ANCHORS, round(distance), DISPLAY_CONFIDENCE))
        self.assertEqual(request.call_args.args[1], "trace_attributes")
        self.assertEqual(request.call_args.args[2]["alternates"], 1)

        separated = deepcopy(request.return_value)
        separated["matched_points"][1]["end_route_discontinuity"] = True
        ambiguous = deepcopy(request.return_value)
        ambiguous["alternate_paths"] = [_path([ANCHORS[0], [49.0005, 9.00005], *ANCHORS[1:]])]
        distant = deepcopy(request.return_value)
        distant["matched_points"][1]["lon"] += 0.001
        for result in (separated, ambiguous, distant):
            request.return_value = result
            self.assertIsNone(road_match(PROVIDER, self.fixes, distance))

    @patch("core.valhalla.build_opener")
    def test_no_path_is_distinct_from_service_failure(self, opener):
        call = opener.return_value.open
        call.side_effect = HTTPError(BASE, 400, "", {}, BytesIO(b'{"error_code":444}'))
        self.assertIsNone(road_match(PROVIDER, self.fixes, 225))
        call.side_effect = HTTPError(BASE, 400, "", {}, BytesIO(b'{"error_code":172}'))
        self.assertIsNone(road_match(PROVIDER, self.fixes, 225))
        call.side_effect = HTTPError(BASE, 503, "", {}, BytesIO(b'{}'))
        with self.assertRaises(RoutingUnavailable):
            road_match(PROVIDER, self.fixes, 225)
        call.side_effect = None
        call.return_value = BytesIO(b'{"trip": {}}')
        with self.assertRaises(ValhallaUnavailable):
            request_valhalla(BASE + "/?redirect=yes", "route", {})

    def test_polyline_precision_and_invalid_input(self):
        shape = [[49, 9], [49.000123, 8.999978], [-49, -9]]
        encoded = _encoded(shape)
        self.assertEqual(decode_shape(encoded, 3), shape)
        for invalid, limit in ((encoded, 2), (encoded[:-1], 3), ("!", 3), (_encoded([[91, 9]]), 3)):
            with self.subTest(invalid=invalid, limit=limit), self.assertRaises(ValueError):
                decode_shape(invalid, limit)

    @patch("timeline.manual_routing.request_valhalla")
    def test_manual_anchors_stay_exact_and_fresh_runs_bypass_cache(self, request):
        snapped = [[lat, lon + 0.00005] for lat, lon in ANCHORS]
        request.return_value = {"trip": {"legs": [
            {"shape": _encoded([a, b])} for a, b in zip(snapped, snapped[1:])
        ]}}
        owner = uuid4()
        for _ in range(2):
            result = manual_shapes(owner, ANCHORS, deadline=monotonic() + 10, base=PROVIDER,
                                   include_foot=False, fresh=True)
            self.assertEqual([p for p in result["road"] if p in ANCHORS], ANCHORS)
        self.assertEqual(request.call_count, 2)
        request.return_value["trip"]["legs"][0]["shape"] = _encoded([snapped[0], [49.001, 9.005]])
        self.assertEqual(manual_shapes(owner, ANCHORS, deadline=monotonic() + 10, base=PROVIDER,
                                       include_foot=False, fresh=True), {})
