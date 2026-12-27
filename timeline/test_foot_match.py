from copy import deepcopy
from math import cos, radians
from unittest import TestCase

from .foot_match import FootIndex

LATITUDE = 50
LONGITUDE = 8
LATITUDE_SCALE = 111_195
LONGITUDE_SCALE = LATITUDE_SCALE * cos(radians(LATITUDE))


def point(east, north):
    return [LATITUDE + north / LATITUDE_SCALE, LONGITUDE + east / LONGITUDE_SCALE]


def way(vertices, *, highway="footway", nodes=None, **tags):
    return {
        "type": "way",
        "nodes": nodes or list(range(len(vertices))),
        "tags": {"highway": highway, **tags},
        "geometry": [dict(zip(("lat", "lon"), point(*vertex))) for vertex in vertices],
    }


class FootIndexTests(TestCase):
    def assertOnPath(self, snapped, expected_north):
        self.assertAlmostEqual(snapped[0], point(0, expected_north)[0], places=7)

    def test_dense_walk_across_osm_nodes_and_way_boundaries(self):
        points = [point(x, 4 + x % 3) for x in range(5, 125)]
        original = deepcopy(points)
        index = FootIndex({"elements": [
            way([(0, 0), (25, 0), (45, 0), (60, 0)]),
            way([(60, 0), (65, 0), (80, 0), (135, 0)], nodes=[3, 4, 5, 6]),
        ]})
        matched = index.match(points)
        self.assertEqual(len(matched), len(points))
        self.assertEqual(points, original)
        self.assertEqual((matched[0], matched[-1]), (points[0], points[-1]))
        for snapped in matched[20:-20]:
            self.assertOnPath(snapped, 0)

    def test_run_boundaries_fade_over_distance(self):
        points = [point(x, 7) for x in range(0, 101)]
        index = FootIndex({"elements": [way([(0, 0), (100, 0)])]})
        matched = index.match(points)
        self.assertEqual((matched[0], matched[-1]), (points[0], points[-1]))
        self.assertGreater(matched[1][0], matched[7][0])
        self.assertGreater(matched[7][0], matched[14][0])
        self.assertOnPath(matched[19], 0)
        self.assertOnPath(matched[-20], 0)
        self.assertGreater(matched[-2][0], matched[-8][0])

    def test_sparse_walk_across_many_short_straight_edges(self):
        points = [point(x, 5) for x in range(5, 131, 25)]
        index = FootIndex({"elements": [way([(x, 0) for x in range(0, 151, 6)])]})
        matched = index.match(points)
        for snapped in matched[1:-1]:
            self.assertOnPath(snapped, 0)

    def test_parallel_path_road_or_fork_can_veto(self):
        points = [point(x, 5) for x in range(20, 120, 2)]
        base = way([(0, 0), (135, 0)])
        rivals = [
            way([(0, 10), (135, 10)], nodes=[2, 3]),
            way([(0, 10), (135, 10)], nodes=[2, 3], highway="residential"),
            way([(0, 0), (20, 10), (135, 10)], nodes=[0, 2, 3]),
        ]
        for rival in rivals:
            with self.subTest(highway=rival["tags"]["highway"], nodes=rival["nodes"]):
                index = FootIndex({"elements": [base, rival]})
                self.assertEqual(index.match(points), points)

    def test_run_too_short_and_large_sample_gap_do_not_snap(self):
        points = [point(x, 5) for x in (0, 7, 14, 21, 95, 102, 109, 116)]
        index = FootIndex({"elements": [way([(0, 0), (140, 0)])]})
        self.assertEqual(index.match(points), points)

    def test_very_noisy_crossing_and_private_way_do_not_snap(self):
        points = [point(32, y) for y in range(-20, 21)]
        index = FootIndex({"elements": [
            way([(0, 0), (50, 0)]),
            way([(25, -25), (25, 25)], foot="private", nodes=[2, 3]),
        ]})
        self.assertEqual(index.match(points), points)

    def test_disconnected_ways_cannot_bridge_two_short_runs(self):
        points = [point(x, 4) for x in (5, 12, 19, 26, 34, 41, 48, 55)]
        index = FootIndex({"elements": [
            way([(0, 0), (28, 0)], nodes=[0, 1]),
            way([(28, 0), (60, 0)], nodes=[2, 3]),
        ]})
        self.assertEqual(index.match(points), points)

    def test_connected_detour_cannot_bridge_two_short_runs(self):
        points = [point(x, 4) for x in (5, 12, 19, 26, 34, 41, 48, 55)]
        index = FootIndex({"elements": [
            way([(0, 0), (28, 0), (28, -25), (32, -25), (32, 0), (60, 0)]),
        ]})
        self.assertEqual(index.match(points), points)

    def test_stationary_samples_far_offset_and_missing_geometry_stay_raw(self):
        geometry = way([(0, 0), (40, 0), (80, 0)])
        geometry["geometry"][1] = None
        original = [
            [point(30 + x % 3, 6) for x in range(90)],
            [point(x, 13) for x in range(5, 75)],
        ]
        for points in original:
            for element in (way([(0, 0), (80, 0)]), geometry):
                index = FootIndex({"elements": [element]})
                self.assertEqual(index.match(points), points)
