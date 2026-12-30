from copy import deepcopy
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
import json
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.tests.profiles import full_account

from .day_events import day_events

from .location_diary import diary_map
from .mode_models import MovementDay
from .models import DiaryWaypoint
from .modes import analyze_day, day_segments
from .movement_routing import RoutingUnavailable, road_match


BEGIN = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
DAY = BEGIN.date()
OSRM = "http://127.0.0.1:5000"


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
@override_settings(OSRM_URL=OSRM)
class MovementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="movement")
        cls.account = full_account(user=cls.owner)
        cls.other = full_account(user=get_user_model().objects.create_user(username="other-movement"))

    def setUp(self):
        self.session = uuid4()

    def fix(self, seconds, latitude, **options):
        arguments = {
            "account": self.account,
            "session_id": self.session,
            "point_id": uuid4(),
            "recorded_at": BEGIN + timedelta(seconds=seconds),
            "latitude": latitude,
            "longitude": 9,
            "accuracy": 8,
        }
        arguments.update(options)
        return apps.get_model("lunch", "LocationDiaryPoint").objects.create(**arguments)

    def activity(self, seconds, kind, vehicle=None, lag=0, **kwargs):
        return apps.get_model("lunch", "PowerEvent").objects.create(
            account=self.account, session_id=kwargs.get("session", self.session), event_id=uuid4(),
            recorded_at=BEGIN + timedelta(seconds=seconds + lag), kind=kind,
            elapsed_ms=(seconds + lag) * 1000, activity_elapsed_ms=seconds * 1000,
            confidences={"vehicle": vehicle} if vehicle else None, deep_idle=False,
            interactive=False, locked=True, power_save=False, home_test=False,
            bt_type=kwargs.get("bt_type"), bt_tag=kwargs.get("tag"),
        )

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.drive_route", return_value=None)
    def test_paired_audio_survives_missing_google_and_tag_change_invalidates_cache(self, route, road):
        tag = "1234567890abcdef"
        self.activity(0, "bt_connected", bt_type="car_audio", tag=tag)
        stop = self.activity(95, "bt_disconnected", bt_type="car_audio", tag=tag)
        for seconds, latitude in [(3, 49), (49, 49.0026), (92, 49.003)]:
            self.fix(seconds, latitude)
        analyze_day(self.owner, DAY)
        route.assert_called_once()
        stored = MovementDay.objects.get(owner=self.owner, day=DAY).segments
        self.assertIn("paired_audio", stored[0]["evidence"])
        self.assertNotIn(tag, json.dumps(stored))
        stop.bt_tag = "0123456789abcdef"
        stop.save()
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        route.assert_called_once()

    @patch("timeline.modes.drive_route", return_value=None)
    def test_walk_ends_at_vehicle_even_without_routing(self, route):
        tag = "1234567890abcdef"
        for start, end in [(0, 120), (600, 720)]:
            self.activity(start, "bt_connected", bt_type="car_audio", tag=tag)
            self.activity(end, "bt_disconnected", bt_type="car_audio", tag=tag)
        for sec, metres in [(5, -1100), (65, -500), (123, 0), (260, 200),
                            (370, 340), (510, 60), (614, 255), (670, 750), (725, 1300)]:
            self.fix(sec, 49 + metres / 111195, accuracy=5)
        analyze_day(self.owner, DAY)
        trip, walk, back = day_segments(self.account, DAY)
        self.assertEqual((trip["mode"], walk["mode"], back["mode"]), ("car", "foot", "car"))
        self.assertEqual(walk["end"], back["start"])
        self.assertAlmostEqual(back["distance_m"], 1300, delta=5)

    def wifi_departure(self, first, session=None):
        return apps.get_model("lunch", "LocationRest").objects.create(
            account=self.account, rest_id=uuid4(), session_id=session or uuid4(),
            sensor="wifi", reason="disconnected", interval_s=150,
            started_at=BEGIN - timedelta(hours=1), ended_at=BEGIN + timedelta(seconds=35),
            poi_id=uuid4(), poi_lat=49, poi_lon=9, poi_radius=100, after_id=first.point_id,
        )

    def rest(self, start, end, sensor="deep_doze", reason="awake"):
        return apps.get_model("lunch", "LocationRest").objects.create(
            account=self.account, rest_id=uuid4(), session_id=self.session, sensor=sensor,
            reason=reason, interval_s=60, started_at=BEGIN + timedelta(seconds=start),
            ended_at=BEGIN + timedelta(seconds=end),
        )

    @patch("timeline.modes.context_route", return_value=([[49.001, 9], [49.011, 9], [49.027, 9]], 3100, 0.3))
    def test_short_doze_during_car_activity_adds_route_to_the_map_gap(self, route):
        self.activity(0, "vehicle_enter")
        approach = self.fix(58, 49)
        before = self.fix(118, 49.001)
        self.rest(178, 318)
        self.activity(294, "bt_disconnected", bt_type="car_audio")
        after = self.fix(301, 49.027)
        self.activity(324, "vehicle_exit")

        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        route.assert_called_once_with(OSRM, [before, after])
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(raw, [[[approach.latitude, 9], [before.latitude, 9]], [[after.latitude, 9]]])
        self.assertTrue(diary["gaps"][0]["doze_bridge"])
        bridge, = (section for section in diary["movement"] if section.get("doze_bridge"))
        self.assertEqual((bridge["gap_index"], bridge["map_kind"], bridge["matched_distance_m"]), (0, "drive", 3100))
        source = dict(diary, key="diary", label="Standorttagebuch", segments=len(raw))
        events, _ = day_events(self.owner, DAY, raw, [source], [], [])
        self.assertFalse(any(event["title"] == "Autofahrt" for event in events))

        self.rest(210, 245, "stationary_motion", "motion")
        self.assertFalse(any(section.get("doze_bridge") for section in diary_map(self.owner, DAY)[2]["movement"]))
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        route.assert_called_once()

    @patch("timeline.modes.context_route")
    def test_no_doze_route_without_vehicle_evidence_or_across_an_explicit_stop(self, route):
        self.fix(118, 49.001)
        self.fix(301, 49.027)
        self.rest(178, 318)
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        self.activity(0, "vehicle_enter")
        self.rest(210, 245, reason="stop")
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        route.assert_not_called()

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.drive_route", return_value=([[49.00024, 9], [49.0146, 9], [49.0244, 9]], 3005, 0.3))
    def test_wifi_callback_and_walking_callback_do_not_split_one_drive(self, route, road):
        start = self.fix(25, 49.00024, accuracy=5)
        departure = self.fix(34.518, 49.00052, accuracy=3)
        via = self.fix(190, 49.0146, accuracy=17)
        stop = self.fix(278, 49.0244, accuracy=3)
        walk = self.fix(310, 49.02447, accuracy=7)
        stay = self.wifi_departure(departure, self.session)
        self.activity(13, "vehicle_enter")
        self.activity(15, "bt_connected", bt_type="car_audio")
        self.activity(269, "bt_disconnected", bt_type="car_audio")
        self.activity(308, "walk_enter")
        self.activity(308.001, "vehicle_exit")
        analyze_day(self.owner, DAY)
        route.assert_called_once()
        anchors = route.call_args.args[1]
        self.assertIn(via, anchors)
        self.assertIn(stop, anchors)
        self.assertIn(departure, anchors)
        self.assertIn(anchors[0], (start, departure))
        self.assertEqual(anchors, sorted(anchors, key=lambda p: p.recorded_at))
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(sum(map(len, raw)), 5)
        self.assertEqual([s.get("map_kind") for s in diary["movement"] if s["mode"] == "car"], ["drive"])
        stay.refresh_from_db()
        self.assertEqual(stay.ended_at, BEGIN + timedelta(seconds=35))
        self.assertEqual(walk.recorded_at, BEGIN + timedelta(seconds=310))

    @patch("timeline.modes.drive_route", return_value=None)
    def test_journeys_and_short_parking_survive_rejected_routes(self, route):
        first = self.fix(34.2, 49.00111, accuracy=4)
        self.wifi_departure(first, self.session)
        self.activity(34, "vehicle_enter")
        for seconds, latitude in [(94, 49.005), (154, 49.011), (304, 49.04), (454, 49.043)]:
            self.fix(seconds, latitude)
        self.activity(455, "vehicle_exit")
        self.fix(569, 49.04305)
        self.fix(721, 49.043)
        self.activity(720, "vehicle_enter")
        self.fix(767, 49.04555)
        self.fix(810, 49.046)
        self.activity(811, "bt_disconnected", bt_type="car_audio")
        self.activity(980, "vehicle_exit")
        analyze_day(self.owner, DAY)
        self.assertEqual([len(c.args[1]) for c in route.call_args_list], [5, 3])
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(len(raw[0]), 9)
        self.assertEqual([s["mode"] for s in diary["movement"] if s.get("journey")], ["car", "car"])
        self.assertEqual(len(diary["stays"]), 1)
        self.assertEqual(datetime.fromisoformat(diary["stays"][0]["at"]), BEGIN + timedelta(seconds=454))

    @patch("timeline.modes.drive_route", return_value=None)
    def test_short_errand_without_bluetooth_is_not_a_traffic_light(self, route):
        for seconds, latitude in [(0, 49), (60, 49.005), (120, 49.01), (180, 49.0101),
                                  (270, 49.01), (330, 49.015), (390, 49.02)]:
            self.fix(seconds, latitude)
        for seconds, kind in [(0, "vehicle_enter"), (120, "vehicle_exit"), (120, "walk_enter"),
                              (150, "walk_exit"), (270, "vehicle_enter"), (390, "vehicle_exit")]:
            self.activity(seconds, kind)
        analyze_day(self.owner, DAY)
        self.assertEqual([len(c.args[1]) for c in route.call_args_list], [3, 3])
        self.assertEqual(len(diary_map(self.owner, DAY)[2]["stays"]), 1)

    @patch("timeline.modes.context_route", return_value=None)
    @patch("timeline.modes.drive_route", return_value=None)
    def test_recovered_vehicle_activity_and_doze_share_one_journey(self, drive, bridge):
        for seconds, latitude in [(0, 49), (25, 49.0001), (149, 49.004), (234, 49.011),
                                  (293, 49.024), (353, 49.036), (536, 49.062)]:
            self.fix(seconds, latitude)
        for seconds, kind in [(0, "vehicle_enter"), (24, "vehicle_exit"), (24, "walk_enter"),
                              (53, "walk_exit"), (53, "still_enter"), (235, "vehicle_enter"),
                              (559, "vehicle_exit")]:
            self.activity(seconds, kind)
        self.rest(413, 553)
        analyze_day(self.owner, DAY)
        self.assertEqual(len(drive.call_args.args[1]), 6)
        bridge.assert_called_once()
        car, = day_segments(self.account, DAY)
        self.assertEqual(car["end"] - car["start"], 536000)

    def test_only_a_fresh_nearby_linked_departure_can_end_a_wifi_pause_early(self):
        fix = self.fix(34, 49.00052, accuracy=3)
        self.fix(190, 49.0146)
        stay = self.wifi_departure(fix, self.session)
        self.assertEqual(len(diary_map(self.owner, DAY)[0]), 1)
        for field, value in (("after_id", uuid4()), ("poi_lat", 49.01),
                             ("ended_at", BEGIN + timedelta(seconds=45)), ("reason", "interrupted")):
            with self.subTest(field=field):
                old = getattr(stay, field)
                setattr(stay, field, value)
                stay.save()
                self.assertEqual(len(diary_map(self.owner, DAY)[0]), 2)
                setattr(stay, field, old)

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.context_route", return_value=([[49, 9], [49.0044, 9], [49.0223, 9]], 2600, 0.3))
    @patch("timeline.modes.drive_route", return_value=([[49.025, 9], [49.007, 9], [49.002, 9]], 2600, 0.3))
    def test_resumed_wifi_departure_and_slow_last_leg_are_routed_without_fake_fixes(self, drive, route, road):
        first = self.fix(104, 49.0044, accuracy=5)
        stop = self.fix(243, 49.0223)
        self.activity(0, "vehicle_enter")
        self.activity(288, "vehicle_exit")
        self.activity(288, "walk_enter")
        self.fix(400, 49.024)
        start = self.fix(500, 49.025)
        via = self.fix(649, 49.007)
        end = self.fix(772, 49.002)
        self.activity(477, "vehicle_enter", lag=3)
        self.activity(771, "vehicle_exit")
        self.activity(771, "walk_enter")
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        route.assert_not_called()
        drive.assert_called_once_with(OSRM, [start, via, end])
        self.wifi_departure(first)
        route.reset_mock()
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        self.assertEqual(route.call_count, 1)
        self.assertEqual(drive.call_count, 2)
        anchor, middle, last = route.call_args_list[0].args[1]
        self.assertEqual((anchor.latitude, anchor.recorded_at, middle, last), (49, BEGIN, first, stop))
        self.assertEqual(analyze_day(self.owner, DAY), "cached")
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(raw[0][0], [49.0044, 9])
        self.assertEqual(len(raw[0]), 6)
        self.assertEqual([(s["from_index"], s["to_index"], s["from_stay"]) for s in diary["movement"]
                          if s.get("map_kind") == "drive"], [(0, 1, True), (3, 5, False)])
        self.assertEqual([s["mode"] for s in diary["movement"]], ["car", "foot", "car"])
        self.assertNotIn("geometry", day_segments(self.account, DAY)[0])

    @patch("timeline.modes.context_route", return_value=None)
    def test_vehicle_fix_during_stay_preferred_over_centre(self, route):
        measured = self.fix(8, 49.0002, accuracy=5)
        first = self.fix(104, 49.0044)
        self.fix(243, 49.0223)
        self.wifi_departure(first, self.session)
        self.activity(0, "bt_connected", bt_type="car_audio")
        self.activity(288, "vehicle_exit")
        analyze_day(self.owner, DAY)
        self.assertEqual(route.call_args.args[1][0], measured)
        self.assertNotIn("map_kind", diary_map(self.owner, DAY)[2]["movement"][0])

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.context_route", return_value=None)
    def test_ride_requires_linked_stay_and_uninterrupted_activity(self, route, road):
        first = self.fix(104, 49.0044)
        last = self.fix(243, 49.0223)
        self.wifi_departure(last)
        self.activity(0, "vehicle_enter")
        self.activity(288, "vehicle_exit")
        analyze_day(self.owner, DAY)
        route.assert_not_called()
        self.wifi_departure(first)
        self.activity(145, "walk_enter")
        analyze_day(self.owner, DAY)
        route.assert_not_called()

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.context_route", return_value=([[49, 9], [49.01, 9]], 821, 0.3))
    def test_parking_context_after_walk_and_late_activity_sync(self, route, road):
        self.fix(0, 49)
        self.fix(150, 49.02)
        parking = self.fix(309, 49.02425)
        self.fix(365, 49.02435)
        walk = self.fix(4900, 49.02449)
        first = self.fix(5030, 49.0265, accuracy=61)
        last = self.fix(5149, 49.03275)
        self.fix(5299, 49.063)
        analyze_day(self.owner, DAY)
        route.assert_not_called()
        self.activity(293, "activity_sample", 99)
        self.activity(362, "vehicle_exit", lag=3)
        self.activity(4996, "vehicle_enter", lag=3)
        self.activity(5088, "activity_sample", 96)
        self.assertEqual(analyze_day(self.owner, DAY), "updated")
        self.assertEqual(route.call_count, 2)
        self.assertEqual(route.call_args_list[0].args[1][-1], parking)
        anchor, middle, end = route.call_args.args[1]
        self.assertEqual((anchor.latitude, middle, end), (parking.latitude, first, last))
        self.assertEqual(anchor.recorded_at, BEGIN + timedelta(seconds=4996))
        self.assertEqual(analyze_day(self.owner, DAY), "cached")
        walk.refresh_from_db()
        self.assertEqual(walk.latitude, 49.02449)
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(len(raw), 2)
        self.assertEqual([(v["segment"], v["from_index"], v["to_index"])
                          for v in diary["movement"] if v.get("geometry")], [(0, 1, 2), (1, 0, 2)])

    @patch("timeline.modes.road_match", return_value=None)
    @patch("timeline.modes.context_route")
    def test_wrong_session_and_walking_veto_parking_route(self, route, road):
        self.fix(0, 49)
        self.fix(150, 49.02)
        self.fix(309, 49.02425)
        self.fix(365, 49.02435)
        self.activity(293, "activity_sample", 99, session=uuid4())
        self.activity(362, "vehicle_exit")
        analyze_day(self.owner, DAY)
        self.activity(293, "activity_sample", 99)
        self.activity(300, "walk_enter")
        analyze_day(self.owner, DAY)
        route.assert_not_called()

    def test_speeds_are_classified_with_uncertainty(self):
        self.fix(0, 49)
        self.fix(150, 49.0015)
        self.fix(300, 49.0315)
        self.fix(450, 49.03155)
        self.fix(600, 49.032, accuracy=90)
        self.fix(301, 50, account=self.other)
        with patch("timeline.modes.road_match", return_value=None):
            analyze_day(self.owner, DAY)
        self.assertEqual(
            [(section["mode"], section["confidence"]) for section in day_segments(self.account, DAY)],
            [("foot", "medium"), ("car", "high"), ("unknown", "low")],
        )
        self.assertEqual(day_segments(self.other, DAY), [])

    def test_matched_shape_is_cached_and_original_points_remain(self):
        self.fix(0, 49)
        self.fix(150, 49.02)
        self.fix(300, 49.04)
        shape = [[49, 9], [49.01, 9.02], [49.04, 9]]
        with patch("timeline.modes.road_match", return_value=(shape, 5300, 0.87)) as cpu:
            self.assertEqual(analyze_day(self.owner, DAY), "updated")
            self.assertEqual(analyze_day(self.owner, DAY), "cached")
            cpu.assert_called_once()
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(raw, [[[49, 9], [49.02, 9], [49.04, 9]]])
        self.assertEqual(diary["movement"][0]["geometry"], shape)
        self.assertEqual(diary["movement"][0]["map_score"], 0.87)
        self.assertNotIn("geometry", day_segments(self.account, DAY)[0])

        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertContains(response, 'id="timeline-path-mode"')
        self.assertContains(response, '<option value="both" selected>Beides</option>')
        self.assertNotContains(response, '<option value="roads" selected>')
        self.assertNotIn("map_kind", diary["movement"][0])
        self.assertContains(response, "wahrscheinlich Auto")
        self.fix(225, 49.03)
        self.assertEqual(diary_map(self.owner, DAY)[2]["movement"], [])

    def test_only_verified_high_confidence_shapes_are_drawable(self):
        for i in range(3):
            self.fix(150 * i, 49 + 0.02 * i)
        shape = [[49, 9], [49.02, 9], [49.04, 9]]
        for score, expected in ((0.899, None), (0.90, "road")):
            MovementDay.objects.filter(owner=self.owner).delete()
            with patch("timeline.modes.road_match", return_value=(shape, 4450, score)):
                analyze_day(self.owner, DAY)
            self.assertEqual(diary_map(self.owner, DAY)[2]["movement"][0].get("map_kind"), expected)

    def test_explicit_waypoint_gap_has_priority(self):
        first = self.fix(0, 49)
        before = self.fix(150, 49.02)
        after = self.fix(300, 49.04, missed=True)
        last = self.fix(450, 49.06)
        DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=before.point_id, after_point=after.point_id,
            latitude=49.031, longitude=9.04,
        )
        with patch("timeline.modes.road_match", return_value=None) as road:
            analyze_day(self.owner, DAY)
            self.assertEqual([call.args[1] for call in road.call_args_list], [[first, before], [after, last]])
        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(len(raw), 2)
        self.assertEqual(diary["gaps"][0]["waypoints"][0]["longitude"], 9.04)

    def test_only_short_two_fix_car_sections_are_matched(self):
        first = self.fix(0, 49)
        second = self.fix(150, 49.025)
        self.fix(180, 49.03, missed=True)
        self.fix(510, 49.055)
        self.fix(540, 49.07, missed=True)
        self.fix(690, 49.17)
        shape = [[49, 9], [49.01, 9.002], [49.025, 9]]

        with patch("timeline.modes.road_match", return_value=(shape, 2800, 0.92)) as road:
            self.assertEqual(analyze_day(self.owner, DAY), "updated")
            road.assert_called_once()
            self.assertEqual(road.call_args.args[1], [first, second])

        raw, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(raw[0], [[49, 9], [49.025, 9]])
        self.assertEqual([section["mode"] for section in diary["movement"]], ["car"] * 3)
        self.assertEqual([section.get("geometry") for section in diary["movement"]], [shape, None, None])

    def test_failed_map_service_retries_and_mode_remains(self):
        self.fix(0, 49)
        self.fix(150, 49.02)
        self.fix(300, 49.04)
        with patch("timeline.modes.road_match", side_effect=RoutingUnavailable):
            self.assertEqual(analyze_day(self.owner, DAY), "pending")
        self.assertTrue(MovementDay.objects.get(owner=self.owner).match_pending)
        self.assertEqual(day_segments(self.account, DAY)[0]["mode"], "car")
        with patch("timeline.modes.road_match", return_value=None) as road:
            stdout = StringIO()
            call_command("analyze_diary_movement", since=DAY, until=DAY, stdout=stdout)
            road.assert_called_once()
        self.assertFalse(MovementDay.objects.get(owner=self.owner).match_pending)

    def test_routing_requires_coherent_trace_and_disables_proxy(self):
        points = [self.fix(150 * index, 49 + 0.02 * index) for index in range(3)]
        coords = [[9, point.latitude] for point in points]
        payload = {
            "code": "Ok",
            "matchings": [{
                "confidence": 0.92, "duration": 200, "distance": 5200,
                "geometry": {"type": "LineString", "coordinates": coords},
            }],
            "tracepoints": [
                {"matchings_index": 0, "alternatives_count": 0, "location": coord}
                for coord in coords
            ],
        }
        with patch("timeline.movement_routing.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            geometry, _, _ = road_match(OSRM, points, 4450)
            args, kwargs = opener.return_value.open.call_args
            self.assertTrue(args[0].startswith(OSRM + "/match/v1/driving/"))
            self.assertEqual(kwargs["timeout"], 3)
            self.assertEqual(opener.call_args.args[0].proxies, {})
            self.assertEqual(geometry[0], [49, 9])
            payload["tracepoints"][1] = None
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            self.assertIsNone(road_match(OSRM, points, 4450))

    def test_sparse_road_shape_requires_unique_intermediate_projections(self):
        points = [self.fix(150 * index, 49 + 0.02 * index) for index in range(5)]
        coords = [[9, point.latitude] for point in points]
        payload = {
            "code": "Ok",
            "matchings": [{
                "confidence": 0.14, "duration": 400, "distance": 9000,
                "geometry": {"type": "LineString", "coordinates": coords},
            }],
            "tracepoints": [
                {"matchings_index": 0, "alternatives_count": 0, "location": coord}
                for coord in coords
            ],
        }
        with patch("timeline.movement_routing.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            self.assertEqual(road_match(OSRM, points, 8900)[2], 0.14)
            payload["tracepoints"][1]["alternatives_count"] = 1
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            self.assertIsNone(road_match(OSRM, points, 8900))

    def test_very_low_confidence_car_shape_requires_close_snaps_and_complete_trace(self):
        points = [self.fix(148 * index, 49 + 0.02556 * index, accuracy=20) for index in range(8)]
        coords = [[9.00009, point.latitude] for point in points]
        payload = {
            "code": "Ok",
            "matchings": [{
                "confidence": 0.0399, "duration": 1151, "distance": 22723,
                "geometry": {"type": "LineString", "coordinates": coords},
            }],
            "tracepoints": [
                {"matchings_index": 0, "alternatives_count": 0, "location": coord}
                for coord in coords
            ],
        }
        payload["tracepoints"][-1]["alternatives_count"] = 1
        changes = [
            ("zero confidence", ("matchings", 0, "confidence"), 0),
            ("missing snap", ("tracepoints", 1), None),
            ("ambiguous interior snap", ("tracepoints", 1, "alternatives_count"), 1),
            ("unspecified interior alternatives", ("tracepoints", 1, "alternatives_count"), None),
            ("snap outside 8 m", ("tracepoints", 1, "location"), [9.00015, points[1].latitude]),
            ("detour", ("matchings", 0, "distance"), 25000),
            ("excessive time", ("matchings", 0, "duration"), 1600),
            ("invalid geometry", ("matchings", 0, "geometry", "type"), "Point"),
        ]
        with patch("timeline.movement_routing.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            self.assertEqual(analyze_day(self.owner, DAY), "updated")
            section = MovementDay.objects.get(owner=self.owner, day=DAY).segments[0]
            self.assertEqual(section["geometry"], [[lat, lon] for lon, lat in coords])
            self.assertEqual(section["matched_distance_m"], 22723)
            self.assertEqual(section["map_score"], 0.04)
            self.assertTrue(section["map_uncertain"])

            for label, path, value in changes:
                with self.subTest(case=label):
                    rejected = deepcopy(payload)
                    field = rejected
                    for part in path[:-1]:
                        field = field[part]
                    field[path[-1]] = value
                    opener.return_value.open.return_value = BytesIO(json.dumps(rejected).encode())
                    self.assertIsNone(road_match(OSRM, points, 19896))

            short = deepcopy(payload)
            short["tracepoints"] = short["tracepoints"][:5]
            short["matchings"][0].update(
                duration=592, distance=11400, geometry={"type": "LineString", "coordinates": coords[:5]},
            )
            opener.return_value.open.return_value = BytesIO(json.dumps(short).encode())
            self.assertIsNone(road_match(OSRM, points[:5], 11368))

    def test_two_fix_match_requires_strong_unambiguous_and_plausible_shape(self):
        points = [self.fix(0, 49), self.fix(150, 49.02)]
        coords = [[9, 49], [9, 49.02]]
        payload = {
            "code": "Ok",
            "matchings": [{
                "confidence": 0.92, "duration": 140, "distance": 2300,
                "geometry": {"type": "LineString", "coordinates": coords},
            }],
            "tracepoints": [
                {"matchings_index": 0, "alternatives_count": 0, "location": coord}
                for coord in coords
            ],
        }
        changes = [
            ("low confidence", ("matchings", 0, "confidence"), 0.64),
            ("ambiguous projection", ("tracepoints", 0, "alternatives_count"), 1),
            ("distant projection", ("tracepoints", 0, "location"), [9, 49.001]),
            ("detour", ("matchings", 0, "distance"), 3100),
            ("excessive time", ("matchings", 0, "duration"), 220),
            ("shape with wrong endpoints", ("matchings", 0, "geometry", "coordinates"), coords[::-1]),
            ("shape longer than reported", ("matchings", 0, "geometry", "coordinates"),
             [coords[0], [9.05, 49.01], coords[1]]),
        ]
        with patch("timeline.movement_routing.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(json.dumps(payload).encode())
            self.assertEqual(road_match(OSRM, points, 2224), ([[49, 9], [49.02, 9]], 2300, 0.92))
            for label, path, value in changes:
                with self.subTest(case=label):
                    rejected = deepcopy(payload)
                    field = rejected
                    for part in path[:-1]:
                        field = field[part]
                    field[path[-1]] = value
                    opener.return_value.open.return_value = BytesIO(json.dumps(rejected).encode())
                    self.assertIsNone(road_match(OSRM, points, 2224))
