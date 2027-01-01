from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from core.valhalla import ValhallaUnavailable
from .ev_routing import PlanningError, reachable
from .ev_valhalla import MAX_VIA_RETRIES, request
from .test_valhalla import _encoded


START = (49, 9)
END = (49.01, 9)
STATION = (49.005, 9)
OTHER = (49.006, 9)
URL = "http://valhalla.internal:8002"


def leg(a, b, km, seconds):
    return {"shape": _encoded([a, b]), "summary": {"length": km, "time": seconds}}


def route(*legs):
    return {"trip": {"units": "kilometers", "legs": legs}}


def cell(a, b, km, seconds):
    return {"distance": km, "time": seconds, "begin_lat": a[0], "begin_lon": a[1],
            "end_lat": b[0], "end_lon": b[1]}


def matrix(*rows):
    return {"units": "kilometers", "sources_to_targets": rows}


DIRECT = cell(START, END, 1.2, 100)
IN = cell(START, STATION, 0.7, 65)
OUT = cell(STATION, END, 0.8, 70)
MISSING = {"distance": None, "time": None}


@override_settings(VALHALLA_URL=URL)
class ValhallaEVTests(SimpleTestCase):
    def setUp(self):
        self.api = self.enterContext(patch("timeline.ev_valhalla.request_valhalla"))

    def test_route_uses_all_legs_and_preserves_geojson_order(self):
        self.api.return_value = route(leg(START, STATION, .7, 65.5), leg(STATION, END, .8, 70))
        result = request("route", [START, STATION, END], "", 5)
        best = result["routes"][0]
        self.assertEqual((best["distance"], best["duration"]), (1500, 135.5))
        self.assertEqual(best["geometry"]["coordinates"], [[9, 49], [9, 49.005], [9, 49.01]])
        self.assertEqual(result["waypoints"], [{"distance": 0}] * 3)
        base, action, payload = self.api.call_args.args
        self.assertEqual((base, action), (URL, "route"))
        self.assertEqual(payload["locations"][1], {"lat": 49.005, "lon": 9})
        self.assertEqual(payload["shape_format"], "polyline6")

    def test_rectangular_matrices_compute_detours_and_check_both_snaps(self):
        for leg_in, leg_out in [(dict(IN, end_lat=49.007), OUT), (IN, dict(OUT, begin_lat=49.007))]:
            self.api.reset_mock()
            self.api.side_effect = [
                matrix([DIRECT, leg_in, cell(START, OTHER, .8, 70)]),
                matrix([leg_out], [cell(OTHER, END, .6, 50)]),
            ]
            stops = [{"lat": lat, "lon": lon, "at_m": at, "points": [{"kw": 100}]}
                     for (lat, lon), at in [(STATION, 600), (OTHER, 700)]]
            result = list(reachable([START, END], [0, 1200], stops, float("inf"), router=request))
            self.assertEqual(result, [stops[1]])
            self.assertEqual((result[0]["detour_m"], result[0]["detour_s"], result[0]["access_m"]), (200, 20, 100))
            self.assertEqual(self.api.call_count, 2)
            for call, dimensions in zip(self.api.call_args_list, [(1, 3), (2, 1)]):
                base, action, payload = call.args
                self.assertEqual((base, action), (URL, "sources_to_targets"))
                self.assertTrue(payload["verbose"])
                self.assertEqual((len(payload["sources"]), len(payload["targets"])), dimensions)

    def test_missing_direct_and_half_pair_retry_consistent_full_routes(self):
        self.api.side_effect = [
            matrix([MISSING, IN]), matrix([MISSING]),
            route(leg(START, END, 1.2, 101)),
            route(leg(START, STATION, .9, 80), leg(STATION, END, .6, 52)),
        ]
        data = request("table", [START, END, STATION], "", 3)
        self.assertEqual(data["distances"][0][1:], [1200, 900])
        self.assertEqual(data["durations"][0][1:], [101, 80])
        self.assertEqual((data["distances"][2][1], data["durations"][2][1]), (600, 52))

    def test_rejected_via_does_not_remove_other_stations(self):
        for fallback in [None, route(leg(START, END, 1.2, 100), leg(END, END, 0, 0))]:
            self.api.side_effect = [matrix([DIRECT, IN, MISSING]), matrix([OUT], [MISSING]), fallback]
            data = request("table", [START, END, STATION, OTHER], "", 3)
            self.assertEqual(data["distances"][0][2], 700)
            self.assertIsNone(data["distances"][0][3])

    def test_missing_snap_retries_and_unroutable_main_anchors_require_fallback(self):
        self.api.side_effect = [
            matrix([DIRECT, dict(IN, end_lon=None)]), matrix([OUT]),
            route(leg(START, STATION, .9, 80), leg(STATION, END, .6, 52)),
        ]
        data = request("table", [START, END, STATION], "", 3)
        self.assertEqual((data["durations"][0][2], data["durations"][2][1]), (80, 52))
        self.api.side_effect = [matrix([MISSING, IN]), matrix([OUT]), None]
        with self.assertRaises(ValhallaUnavailable):
            request("table", [START, END, STATION], "", 3)

    def test_technical_failure_is_distinct_from_no_route_and_distant_snaps(self):
        for response in [None, route(leg((49.02, 9), END, 1.4, 90))]:
            self.api.return_value = response
            with self.assertRaises(PlanningError):
                request("route", [START, END], "", 3)
        for response in [route(), route(leg(START, END, 1.2, float("nan"))),
                         route(leg(START, END, 1.2, -1)), route(leg(START, END, 1.2, True))]:
            self.api.return_value = response
            with self.assertRaises(ValhallaUnavailable):
                request("route", [START, END], "", 3)
        self.api.side_effect = ValhallaUnavailable
        with self.assertRaises(ValhallaUnavailable):
            request("route", [START, END], "", 3)

    def test_invalid_matrix_cost_snap_units_and_shape_rejected(self):
        for first in [matrix([DIRECT]), matrix([DIRECT, dict(IN, end_lat=float("nan"))]),
                      matrix([dict(DIRECT, time=-20), IN]), dict(matrix([DIRECT, IN]), units="miles")]:
            self.api.side_effect = [first, matrix([OUT])]
            with self.assertRaises(ValhallaUnavailable):
                request("table", [START, END, STATION], "", 3)

    def test_retry_limit_and_shared_deadline(self):
        n = MAX_VIA_RETRIES + 1
        self.api.side_effect = [matrix([DIRECT] + [MISSING] * n), matrix(*[[MISSING]] * n)] + [None] * n
        with self.assertRaises(ValhallaUnavailable):
            request("table", [START, END] + [STATION] * n, "", 3)
        self.assertEqual(self.api.call_count, MAX_VIA_RETRIES + 2)
        self.api.reset_mock()
        self.api.side_effect = [matrix([DIRECT, IN])]
        with patch("timeline.ev_valhalla.monotonic", side_effect=[0, .1, 3.1]), self.assertRaises(PlanningError):
            request("table", [START, END, STATION], "", 3)
        self.assertEqual(self.api.call_count, 1)
