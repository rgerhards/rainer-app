from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.test import SimpleTestCase, RequestFactory, override_settings
from django.contrib.auth.models import User

from .road_gap import preview, road_line


class RoadGapTests(SimpleTestCase):
    @patch("timeline.road_gap.request_osrm")
    def test_many_points_keep_order(self, router):
        points = [[49, 7 + i / 1000] for i in range(120)]
        def answer(method, chunk, options, timeout):
            return {"waypoints": [{"distance": 1}] * len(chunk),
                    "routes": [{"geometry": {"coordinates": [p[::-1] for p in chunk]}}]}
        router.side_effect = answer
        self.assertEqual(road_line(points), points)
        self.assertEqual(router.call_count, 3)

    @patch("timeline.road_gap.diary_map")
    @patch("timeline.road_gap.road_line")
    def test_only_connected_owned_gap_with_ordered_vias(self, line, diary):
        before, after = str(uuid4()), str(uuid4())
        request = RequestFactory().post("/", dict(before=before, after=after, day="2026-03-05"))
        request.user = User()
        gap = dict(before=before, after=after, connected=False,
                   waypoints=[dict(latitude=49, longitude=x) for x in (9, 8)])
        diary.return_value = ([[[49, 10]], [[49, 7]]], False, {"gaps": [gap]})
        self.assertEqual(preview(request).status_code, 404)
        line.assert_not_called()
        gap["connected"] = True
        line.return_value = [[49, 10], [49, 7]]
        self.assertEqual(preview(request).status_code, 200)
        line.assert_called_once_with([[49, 10], [49, 9], [49, 8], [49, 7]])
        self.assertIs(diary.call_args.args[0], request.user)

    @patch("timeline.road_gap.request_osrm")
    def test_manual_point_cannot_silently_snap_to_distant_road(self, router):
        router.return_value = {
            "waypoints": [{"distance": d} for d in (55, 60, 40)],
            "routes": [{"geometry": {"coordinates": [[7, 49], [8, 49], [9, 49]]}}],
        }
        with self.assertRaises(ValueError):
            road_line([[49, 7], [49, 8], [49, 9]])

    @patch("timeline.road_gap._road_shape")
    def test_valhalla_preserves_chunk_anchors_and_endpoint_limits(self, shape):
        points = [[49, 7 + i / 1000] for i in range(120)]
        shape.side_effect = lambda chunk, *args, **kwargs: chunk
        self.assertEqual(road_line(points, valhalla_base="valhalla+http://localhost:8002"), points)
        first, middle, last = shape.call_args_list
        self.assertEqual(first.kwargs["limits"], [100, *([30] * 49)])
        self.assertEqual(middle.kwargs["limits"], [30] * 50)
        self.assertEqual(last.kwargs["limits"], [*([30] * 21), 100])
        self.assertEqual(first.args[0][-1], middle.args[0][0])

    @skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
    @override_settings(
        DIARY_ROUTER_USER="preview-owner", OSRM_URL="http://localhost:5000", VALHALLA_URL="http://localhost:8002",
    )
    @patch("timeline.road_gap.diary_map")
    @patch("timeline.road_gap.road_line")
    def test_preview_uses_the_private_selection(self, line, diary):
        before, after = str(uuid4()), str(uuid4())
        request = RequestFactory().post("/", dict(before=before, after=after, day="2026-03-05"))
        request.user = User(username="preview-owner")
        request.session = {"diary_router": "valhalla"}
        points = [[49, 10], [49, 7]]
        gap = dict(before=before, after=after, connected=True, waypoints=[])
        diary.return_value = ([[points[0]], [points[1]]], False, {"gaps": [gap]})
        line.return_value = points
        self.assertEqual(preview(request).status_code, 200)
        line.assert_called_once_with(points, valhalla_base="valhalla+http://localhost:8002")
