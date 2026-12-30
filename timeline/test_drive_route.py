from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tracks.gpx import distance_between

from .movement_routing import context_route, drive_route


START = datetime(2026, 12, 29, tzinfo=timezone.utc)
OSRM = "http://127.0.0.1:5000"


def point(latitude, seconds, longitude=9):
    return SimpleNamespace(
        latitude=latitude, longitude=longitude,
        accuracy=6, recorded_at=START + timedelta(seconds=seconds),
    )


def reply(shape, projections, durations):
    return {
        "code": "Ok",
        "waypoints": [{"location": xy[::-1]} for xy in projections],
        "routes": [{
            "geometry": {"type": "LineString", "coordinates": [xy[::-1] for xy in shape]},
            "duration": sum(durations),
            "distance": sum(distance_between(a, b) for a, b in zip(shape, shape[1:])),
            "legs": [
                {"duration": duration, "distance": distance_between(a, b)}
                for a, b, duration in zip(projections, projections[1:], durations)
            ],
        }],
    }


class DriveRouteTests(TestCase):
    @patch("timeline.movement_routing._routing_payload")
    def test_long_drive_with_two_nearby_arrival_fixes(self, routing):
        start, via, end = [49, 9], [49.075, 9], [49.154, 9]
        points = [point(49, 0), point(49.075, 470), point(49.154, 910), point(49.15412, 934)]
        routing.return_value = reply([start, via, end], [start, via, end, end], [410, 410, 0])

        shape, distance, _ = drive_route(OSRM, points)
        self.assertEqual(shape, [start, via, end])
        self.assertGreater(distance, 17_000)
        routing.assert_called_once()
        self.assertEqual(routing.call_args.args[3]["alternatives"], "false")
        self.assertIsNone(context_route(OSRM, points))

    @patch("timeline.movement_routing._routing_payload")
    def test_confirmed_drive_accepts_moderate_via_offsets_and_arrival_jitter(self, routing):
        start, via, near_end, end = [49, 9], [49.01, 9], [49.02, 9], [49.026, 9]
        points = [
            point(49, 0), point(49.01, 50, 9.00021), point(49.02, 100, 9.000267),
            point(49.026, 150), point(49.02605, 188), point(49.02598, 195),
        ]
        shape = [start, via, near_end, end]
        routing.return_value = reply(shape, [*shape, end, end], [42, 42, 26, 0, 0])

        self.assertEqual(drive_route(OSRM, points)[0], shape)
        self.assertEqual(routing.call_args.args[3]["radiuses"], "35.0;20.0;20.0;20.0;20.0;35.0")
        # A regular context estimate still requires the smaller via radius.
        self.assertIsNone(context_route(OSRM, points))
        self.assertEqual(routing.call_args.args[3]["radiuses"], "35.0;12.0;12.0;12.0;12.0;35.0")

    @patch("timeline.movement_routing._routing_payload")
    def test_zero_seconds_for_a_moving_leg_is_rejected(self, routing):
        start, via, end = [49, 9], [49.01, 9], [49.02, 9]
        routing.return_value = reply([start, via, end], [start, via, end], [0, 100])
        self.assertIsNone(drive_route(OSRM, [point(49, 0), point(49.01, 40), point(49.02, 130)]))

    @patch("timeline.movement_routing._routing_payload")
    def test_a_zero_second_stop_cannot_cover_a_long_gap(self, routing):
        start, end = [49, 9], [49.01, 9]
        routing.return_value = reply([start, end], [start, end, end], [65, 0])
        self.assertIsNone(drive_route(OSRM, [point(49, 0), point(49.01, 60), point(49.01, 151)]))

    @patch("timeline.movement_routing._routing_payload")
    def test_slow_departure_with_a_distinct_intermediate_fix(self, routing):
        start, via, end = [49, 9], [49.0026, 9], [49.0031, 9]
        points = [point(49, 0), point(49.0026, 70), point(49.0031, 89)]
        routing.return_value = reply([start, via, end], [start, via, end], [15, 4.7])
        self.assertIsNone(context_route(OSRM, points))
        self.assertEqual(drive_route(OSRM, points)[0], [start, via, end])

    @patch("timeline.movement_routing._routing_payload")
    def test_distinct_plausible_alternative_still_vetoes_route(self, routing):
        start, end = [49, 9], [49.02, 9]
        routing.return_value = reply([start, end], [start, end], [110])
        too_long = reply([start, [49.04, 9], end], [start, end], [260])["routes"][0]
        alternative = reply([start, [49.01, 9.001], end], [start, end], [110])["routes"][0]
        routing.return_value["routes"].extend([too_long, alternative])
        self.assertIsNone(drive_route(OSRM, [point(49, 0), point(49.02, 140)]))
        self.assertEqual(routing.call_args.args[3]["alternatives"], "3")

    @patch("timeline.movement_routing._routing_payload")
    def test_selects_the_only_plausible_candidate_in_a_single_request(self, routing):
        start, end = [49, 9], [49.02, 9]
        plausible = reply([start, end], [start, end], [110])["routes"][0]
        routing.return_value = reply([start, [49.04, 9], end], [start, end], [260])
        routing.return_value["routes"].append(plausible)
        points = [point(49, 0), point(49.02, 140)]

        self.assertEqual(drive_route(OSRM, points)[0], [start, end])
        routing.assert_called_once()
        self.assertIsNone(context_route(OSRM, points))
        self.assertEqual(routing.call_args.args[3]["alternatives"], "true")

    @patch("timeline.movement_routing._routing_payload")
    def test_rejects_responses_above_the_alternative_budget(self, routing):
        start, end = [49, 9], [49.02, 9]
        routing.return_value = reply([start, end], [start, end], [110])
        routing.return_value["routes"] *= 5
        self.assertIsNone(drive_route(OSRM, [point(49, 0), point(49.02, 140)]))
        routing.assert_called_once()

    @patch("timeline.movement_routing._routing_payload")
    def test_long_distance_time_and_point_limits_are_checked_before_routing(self, routing):
        for points in [
            [point(49, 0), point(49.02, 1801)],
            [point(49, 0), point(49.4, 1790)],
            [point(49 + i * 0.001, i * 50) for i in range(33)],
        ]:
            with self.subTest(count=len(points), age=points[-1].recorded_at):
                self.assertIsNone(drive_route(OSRM, points))
        routing.assert_not_called()
