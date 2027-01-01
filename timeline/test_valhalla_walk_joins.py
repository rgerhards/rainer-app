from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .valhalla_walk import compare_walks


START = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
A, B, C, D, E, F = [[49.0, 9.0 + step * 0.0006] for step in range(6)]


def snapped(point):
    return [point[0] + 0.00004, point[1]]


def foot_section(segment, start, end):
    return {"mode": "foot", "segment": segment, "from_index": start, "to_index": end}


class ValhallaSparseWalkJoinTests(SimpleTestCase):
    def compare(self, tracks, movement, routes, *, manual=()):
        segments = [
            [
                SimpleNamespace(
                    point_id=f"{s}:{i}", recorded_at=START + timedelta(minutes=s * 10 + i),
                    latitude=lat, longitude=lon, accuracy=8,
                )
                for i, (lat, lon) in enumerate(track)
            ]
            for s, track in enumerate(tracks)
        ]
        summary = {
            "movement": movement,
            "points": [[{"id": fix.point_id} for fix in segment] for segment in segments],
            "segmentWaypoints": {f"{s}:{i}": [{"latitude": 49.0, "longitude": 9.0}] for s, i in manual},
        }
        by_endpoints = {(tuple(points[0]), tuple(points[-1])): points for points in routes}

        def route(points, deadline):
            return deepcopy(by_endpoints.get(tuple(map(tuple, points))))

        with (
            patch("timeline.valhalla_walk._diary_data", return_value=(segments, False, summary)),
            patch("timeline.valhalla_walk.walk_shape", side_effect=route) as walk,
        ):
            result, pending = compare_walks(None, START.date(), True, movement, None)
        self.assertFalse(pending)
        return next(iter(result.values()))["footEdges"], [call.args[0] for call in walk.call_args_list]

    def test_exact_common_projection_removes_excursion_to_the_raw_fix(self):
        joint = snapped(B)
        bend_before = [49.00008, 9.0003]
        bend_after = [49.00007, 9.0008]
        incoming = [A, snapped(A), bend_before, joint, B]
        outgoing = [B, joint, bend_after, snapped(C), C]
        result, calls = self.compare([[A, B, C]], [foot_section(0, 0, 2)], [incoming, outgoing])
        self.assertEqual(calls, [[A, B], [B, C]])
        self.assertEqual(result["0"], {"0": incoming[:-1], "1": outgoing[1:]})
        self.assertEqual(
            result["0"]["0"] + result["0"]["1"][1:],
            [A, snapped(A), bend_before, joint, bend_after, snapped(C), C],
        )

    def test_nearby_but_distinct_projections_keep_the_raw_fix(self):
        incoming = [A, snapped(A), snapped(B), B]
        outgoing = [B, [49.000041, B[1]], snapped(C), C]
        result, _ = self.compare([[A, B, C]], [foot_section(0, 0, 2)], [incoming, outgoing])
        self.assertEqual(result["0"], {"0": incoming, "1": outgoing})

    def test_manual_edge_keeps_both_boundary_fixes_even_with_coincident_projections(self):
        joint = [49.0, (B[1] + C[1]) / 2]
        incoming = [A, snapped(A), joint, B]
        outgoing = [C, joint, snapped(D), D]
        middle = [B, snapped(B), snapped(C), C]
        result, calls = self.compare(
            [[A, B, C, D]], [foot_section(0, 0, 3)], [incoming, middle, outgoing], manual=[(0, 1)],
        )
        self.assertEqual(calls, [[A, B], [C, D]])
        self.assertEqual(result["0"], {"0": incoming, "2": outgoing})

    def test_missing_route_keeps_both_boundary_fixes(self):
        joint = [49.0, (B[1] + C[1]) / 2]
        incoming = [A, snapped(A), joint, B]
        outgoing = [C, joint, snapped(D), D]
        result, calls = self.compare([[A, B, C, D]], [foot_section(0, 0, 3)], [incoming, outgoing])
        self.assertEqual(calls, [[A, B], [B, C], [C, D]])
        self.assertEqual(result["0"], {"0": incoming, "2": outgoing})

    def test_adjoining_foot_sections_keep_the_shared_boundary_fix(self):
        track = [A, B, C, D, E]
        routes = [[a, snapped(a), snapped(b), b] for a, b in pairwise(track)]
        result, _ = self.compare([track], [foot_section(0, 0, 2), foot_section(0, 2, 4)], routes)
        self.assertEqual(result["0"], {
            "0": routes[0][:-1], "1": routes[1][1:], "2": routes[2][:-1], "3": routes[3][1:],
        })

    def test_diary_gap_keeps_endpoints_of_both_tracks(self):
        joint = [49.0, (C[1] + D[1]) / 2]
        first = [[A, snapped(A), snapped(B), B], [B, snapped(B), joint, C]]
        second = [[D, joint, snapped(E), E], [E, snapped(E), snapped(F), F]]
        result, _ = self.compare(
            [[A, B, C], [D, E, F]], [foot_section(0, 0, 2), foot_section(1, 0, 2)], [*first, *second],
        )
        self.assertEqual(result, {
            "0": {"0": first[0][:-1], "1": first[1][1:]},
            "1": {"0": second[0][:-1], "1": second[1][1:]},
        })
