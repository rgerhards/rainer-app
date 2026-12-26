from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, RequestFactory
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
