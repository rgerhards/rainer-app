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
    def test_long_window_requires_connected_osm_nodes(self):
        pair = [point(0, 0), point(600, 0)]
        left = way([(0, 0), (150, 40), (300, 90)])
        right = way([(300, 90), (450, 40), (600, 0)], nodes=[3, 4, 5])
        self.assertIsNone(FootIndex({"elements": [left, right]}).window_path(pair))
        right["nodes"][0] = 2
        index = FootIndex({"elements": [left, right]})
        self.assertTrue(index.window_path(pair))
        self.assertFalse(index.sparse_edges(pair))

    def test_walk_shares_projections_through_a_bend_and_the_last_corner(self):
        trail = way([(0, 0), (80, 8), (150, 0), (225, 85), (300, 0),
                     (375, -9), (450, 0), (525, 80), (600, 0)])
        points = [point(x, y) for x, y in [(0, 0), (150, -14), (300, -16), (450, 0), (600, 0)]]
        original = deepcopy(points)
        paths = FootIndex({"elements": [trail]}).sparse_edges(
            points, intervals=[120, 165, 120, 165], accuracies=[12] * 5)
        self.assertEqual(points, original)
        self.assertEqual(set(paths), set(range(4)))
        self.assertEqual(paths[0][0], points[0])
        self.assertEqual(paths[3][-1], points[-1])
        for i in range(3):
            self.assertEqual(paths[i][-1], paths[i+1][0])
        self.assertNotEqual(paths[1][0], points[1])
        for i in (1, 3):
            self.assertGreater(max(p[0] for p in paths[i]), point(0, 70)[0])

    def test_walk_cannot_cross_missing_interval_or_ambiguous_fork(self):
        trail = way([(0, 0), (75, 9), (150, 0), (225, 80), (300, 0), (375, 9), (450, 0)])
        fork = way([(150, 0), (225, -80), (300, 0)], nodes=[2, 20, 4])
        points = [point(x, 0) for x in (0, 150, 300, 450)]
        for ways, middle in [([trail], None), ([trail, fork], 160), ([trail], 35)]:
            paths = FootIndex({"elements": ways}).sparse_edges(
                points, intervals=[120, middle, 120], accuracies=[10] * 4)
            self.assertEqual(set(paths), {0, 2})
            self.assertEqual(paths[0][-1], points[1])
            self.assertEqual(paths[2][0], points[2])

    def test_parked_start_keeps_trailhead_beyond_nearer_road(self):
        index = FootIndex({"elements": [
            way([(0, 0), (12, 0)], highway="service", nodes=[100, 101]),
            way([(17, 0), (80, 10), (150, 0), (220, 0)]),
        ]})
        points = [point(0, 0), point(220, 0)]
        self.assertFalse(index.sparse_edges(points, intervals=[180]))
        self.assertIn(0, index.sparse_edges(points, intervals=[180], parked_start=True))
        self.assertIn(0, index.sparse_edges(points[::-1], intervals=[180], parked_end=True))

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

    def test_sparse_route_uses_actual_ordered_vertices_and_raw_endpoints(self):
        points = [point(5, 23), point(250, -20), point(505, 21)]
        vertices = [(0, 0), (40, 0), (110, 22), (158, 21), (210, 0), (250, 0)]
        index = FootIndex({"elements": [
            way(vertices, nodes=[0, 1, 2, 3, 4, 5]),
            way([(250, 0), (305, -19), (398, -21), (465, 2), (513, 0)], nodes=[5, 6, 7, 8, 9]),
        ]})
        original = deepcopy(points)
        routes = index.sparse_edges(points)
        self.assertEqual(points, original)
        self.assertEqual(set(routes), {0, 1})
        for edge, route in routes.items():
            self.assertEqual((route[0], route[-1]), tuple(points[edge:edge + 2]))
            self.assertEqual(route, sorted(route, key=lambda coord: coord[1]))
        self.assertIn(list(map(lambda value: round(value, 7), point(110, 22))), routes[0])
        self.assertIn(list(map(lambda value: round(value, 7), point(398, -21))), routes[1])

    def test_sparse_similarly_plausible_parallel_footway_and_road_veto(self):
        points = [point(0, 6), point(242, 6)]
        path = way([(0, 0), (100, 0), (247, 0)])
        for highway in ("footway", "residential"):
            alternative = way([(0, 12), (100, 12), (247, 12)], nodes=[3, 4, 5], highway=highway)
            with self.subTest(highway=highway):
                index = FootIndex({"elements": [path, alternative]})
                self.assertEqual(index.sparse_edges(points), {})

    def test_close_parallel_ways_leave_the_diary_unchanged(self):
        points = [point(0, 3), point(242, 3)]
        path = way([(0, 0), (100, 0), (247, 0)])
        self.assertIn(0, FootIndex({"elements": [path]}).sparse_edges(points))
        other = way([(0, 6), (100, 6), (247, 6)], nodes=[3, 4, 5])
        self.assertEqual(FootIndex({"elements": [path, other]}).sparse_edges(points), {})

    def test_sparse_fork_that_rejoins_vetoes_both_routes(self):
        points = [point(0, 7), point(252, 7)]
        index = FootIndex({"elements": [
            way([(0, 0), (35, 0), (85, 15), (150, 15), (220, 0), (252, 0)]),
            way([(35, 0), (85, -15), (150, -15), (220, 0)], nodes=[1, 6, 7, 4]),
        ]})
        self.assertEqual(index.sparse_edges(points), {})

    def test_sparse_detour_and_gaps_are_unmodified(self):
        index = FootIndex({"elements": [
            way([(0, 0), (50, 0), (50, 120), (180, 120), (180, 0), (265, 0)]),
        ]})
        self.assertEqual(index.sparse_edges([point(1, 10), point(250, 10)]), {})
        self.assertEqual(index.sparse_edges([point(1, 10), None, point(260, 10)]), {})
        self.assertEqual(index.sparse_edges([point(1, 10), point(500, 10)]), {})

    def test_bend_needs_matching_neighbors_time_and_unique_path(self):
        points = [point(x, 0) for x in (0, 150, 300, 450)]
        trail = way([(0, 0), (75, 9), (150, 0), (225, 100), (300, 0), (375, 9), (450, 0)])
        index = FootIndex({"elements": [trail]})
        self.assertEqual(set(index.sparse_edges(points)), {0, 2})
        paths = index.sparse_edges(points, intervals=[120, 165, 120])
        self.assertEqual(set(paths), {0, 1, 2})
        self.assertGreater(max(p[0] for p in paths[1]), point(225, 95)[0])
        for intervals in ([120, 60, 120], [None, 165, 120], [120, None, 120]):
            self.assertNotIn(1, index.sparse_edges(points, intervals=intervals))
        fork = way([(150, 0), (225, -100), (300, 0)], nodes=[2, 10, 4])
        ambiguous = FootIndex({"elements": [trail, fork]})
        self.assertNotIn(1, ambiguous.sparse_edges(points, intervals=[120, 165, 120]))
