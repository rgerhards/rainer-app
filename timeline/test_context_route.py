import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from .movement_routing import MAX_REPLY_BYTES, STRONG_MATCH_CONFIDENCE, RoutingUnavailable, context_route


OSRM = "http://osrm:5000"
START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _point(seconds, longitude, latitude, accuracy=8):
    return SimpleNamespace(
        recorded_at=START + timedelta(seconds=seconds),
        longitude=longitude,
        latitude=latitude,
        accuracy=accuracy,
    )


def _route(coords, distance, duration, leg_durations):
    return {
        "distance": distance,
        "duration": duration,
        "legs": [{"duration": duration} for duration in leg_durations],
        "geometry": {"type": "LineString", "coordinates": coords},
    }


def _payload(points, *routes):
    return {
        "code": "Ok",
        "waypoints": [{"location": [p.longitude, p.latitude]} for p in points],
        "routes": list(routes),
    }


def _response(payload):
    return BytesIO(json.dumps(payload).encode())


class ContextRouteTests(SimpleTestCase):
    def setUp(self):
        self.arrival = [_point(0, 9, 49), _point(159, 9, 49.004244)]
        self.arrival_shape = [[9, 49], [9.0046, 49.002122], [9, 49.004244]]
        self.arrival_payload = _payload(self.arrival, _route(self.arrival_shape, 821, 126, [126]))
        self.departure = [_point(0, 9, 49), _point(34, 9, 49.002275, 61), _point(153, 9, 49.00849, 5)]
        self.departure_shape = [
            [9, 49], [9.0025, 49.0011375], [9, 49.002275], [9.0093, 49.0053825], [9, 49.00849],
        ]
        self.departure_payload = _payload(self.departure, _route(self.departure_shape, 1964, 174, [49, 125]))

    @patch("timeline.movement_routing.build_opener")
    def test_arrival_uses_full_driving_route_and_marks_it_uncertain(self, opener):
        opener.return_value.open.return_value = _response(self.arrival_payload)
        shape, distance, score = context_route(OSRM, self.arrival)
        self.assertEqual(shape, [[lat, lon] for lon, lat in self.arrival_shape])
        self.assertEqual(distance, 821)
        self.assertLess(score, STRONG_MATCH_CONFIDENCE)
        args, kwargs = opener.return_value.open.call_args
        url = urlsplit(args[0])
        self.assertEqual(url.path, "/route/v1/driving/9.000000,49.000000;9.000000,49.004244")
        query = parse_qs(url.query)
        self.assertEqual(query["overview"], ["full"])
        self.assertEqual(query["alternatives"], ["true"])
        self.assertEqual(kwargs["timeout"], 3)
        self.assertEqual(opener.call_args.args[0].proxies, {})

    @patch("timeline.movement_routing.build_opener")
    def test_departure_routes_through_the_less_accurate_fix(self, opener):
        opener.return_value.open.return_value = _response(self.departure_payload)
        shape, distance, score = context_route(OSRM, self.departure)
        self.assertEqual(shape, [[lat, lon] for lon, lat in self.departure_shape])
        self.assertEqual(distance, 1964)
        self.assertLess(score, STRONG_MATCH_CONFIDENCE)
        query = parse_qs(urlsplit(opener.return_value.open.call_args.args[0]).query)
        self.assertEqual(query["radiuses"], ["35.0;61.0;35.0"])
        self.assertEqual(query["continue_straight"], ["true"])

    @patch("timeline.movement_routing.build_opener")
    def test_parking_tolerance_is_limited_to_drive_endpoints(self, opener):
        for index, offset, accepted in [(0, 0.00030, True), (-1, 0.00030, True),
                                        (0, 0.00034, False), (-1, 0.00034, False),
                                        (1, 0.00030, False)]:
            with self.subTest(index=index, offset=offset):
                points = deepcopy(self.departure)
                points[1].accuracy = 4
                points[index].latitude += offset
                opener.return_value.open.return_value = _response(self.departure_payload)
                self.assertEqual(context_route(OSRM, points) is not None, accepted)
                query = parse_qs(urlsplit(opener.return_value.open.call_args.args[0]).query)
                self.assertEqual(query["radiuses"], ["35.0;12.0;35.0"])

    @patch("timeline.movement_routing.build_opener")
    def test_dense_start_phase_keeps_all_fixes(self, opener):
        points = [_point(i * 30, 9, 49 + i * .003) for i in range(11)]
        shape = [[9, point.latitude] for point in points]
        payload = _payload(points, _route(shape, 3336, 300, [30] * 10))
        opener.return_value.open.return_value = _response(payload)
        self.assertEqual(context_route(OSRM, points)[0], [row[::-1] for row in shape])

    @patch("timeline.movement_routing.build_opener")
    def test_arrival_rejects_another_plausible_route(self, opener):
        alternate = [self.arrival_shape[0], [8.9954, 49.002122], self.arrival_shape[-1]]
        self.arrival_payload["routes"].append(_route(alternate, 821, 133, [133]))
        opener.return_value.open.return_value = _response(self.arrival_payload)
        self.assertIsNone(context_route(OSRM, self.arrival))

    @patch("timeline.movement_routing.build_opener")
    def test_departure_rejects_incoherent_route(self, opener):
        changes = [
            ("snap", ("waypoints", 1, "location"), [9.001, 49.002275]),
            ("duration", ("routes", 0, "duration"), 400),
            ("first leg duration", ("routes", 0, "legs", 0, "duration"), 130),
            ("detour", ("routes", 0, "distance"), 2600),
            ("direction", ("routes", 0, "geometry", "coordinates"), self.departure_shape[::-1]),
            ("missing via", ("routes", 0, "geometry", "coordinates"),
             self.departure_shape[:2] + self.departure_shape[3:]),
        ]
        for label, path, value in changes:
            with self.subTest(case=label):
                payload = deepcopy(self.departure_payload)
                field = payload
                for part in path[:-1]:
                    field = field[part]
                field[path[-1]] = value
                opener.return_value.open.return_value = _response(payload)
                self.assertIsNone(context_route(OSRM, self.departure))

    @patch("timeline.movement_routing.build_opener")
    def test_long_or_reversed_intervals_do_not_request_a_route(self, opener):
        self.assertIsNone(context_route(OSRM, self.arrival[::-1]))
        self.assertIsNone(context_route(OSRM, [self.arrival[0], _point(301, 9, 49.004244)]))
        opener.assert_not_called()

    @patch("timeline.movement_routing.build_opener")
    def test_route_absence_and_service_failure_have_different_outcomes(self, opener):
        opener.return_value.open.side_effect = HTTPError(
            OSRM, 400, "Bad Request", None, _response({"code": "NoRoute"}),
        )
        self.assertIsNone(context_route(OSRM, self.arrival))
        opener.return_value.open.side_effect = HTTPError(OSRM, 503, "Unavailable", None, BytesIO())
        with self.assertRaises(RoutingUnavailable):
            context_route(OSRM, self.arrival)
        opener.return_value.open.side_effect = None
        opener.return_value.open.return_value = BytesIO(b" " * MAX_REPLY_BYTES + b"{}")
        with self.assertRaises(RoutingUnavailable):
            context_route(OSRM, self.arrival)
