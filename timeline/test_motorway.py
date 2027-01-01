from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.tests.profiles import full_account

from .ev_models import DrivePlan
from .motorway import access


@override_settings(EV_ROUTER="valhalla", VALHALLA_URL="http://valhalla.internal:8002")
class ValhallaMotorwayTests(SimpleTestCase):
    @patch("timeline.motorway.request_valhalla")
    def test_on_ramp_starts_off_route_and_merges_on_correct_carriageway(self, router):
        route = [[49, 7], [49.01, 7], [49.02, 7], [49.03, 7]]
        stop = dict(lat=49.011, lon=7.001, name="Rastanlage Test West", at_m=1200)
        highway = dict(ref="A 9; E 51", intersections=[dict(classes=["motorway"])])
        off_ramp = dict(distance=300, maneuver=dict(type="off ramp", location=[7, 49.01], bearing_before=0))
        parking = dict(distance=20, maneuver=dict(type="turn"), intersections=[])
        joining = dict(classes=["motorway"], location=[7, 49.02], bearings=[0, 180], out=0)
        on_ramp = dict(ref="A 9; E 51", intersections=[joining], maneuver=dict(
            type="on ramp", location=[7.0004, 49.0198], bearing_after=350,
        ))
        router.return_value = dict(waypoints=[dict(distance=0), dict(distance=5), dict(distance=0)], routes=[dict(legs=[
            dict(steps=[highway, off_ramp, parking]), dict(steps=[parking, on_ramp]),
        ])])

        def check():
            return access(route, [0, 1112, 2224, 3336], stop)

        self.assertEqual(check(), (320, True))
        base, service, options = router.call_args.args
        self.assertEqual((base, service), ("http://valhalla.internal:8002", "route"))
        self.assertEqual([(p.get("heading"), p.get("heading_tolerance")) for p in options["locations"]],
                         [(0, 60), (None, None), (0, 60)])
        self.assertEqual(options["locations"][1], {"lat": stop["lat"], "lon": stop["lon"]})
        router.return_value["waypoints"][0]["distance"] = 36
        self.assertEqual(check(), (None, False))
        router.return_value["waypoints"][0]["distance"] = 0
        joining["out"] = 1
        self.assertEqual(check(), (320, False))
        joining.update(out=0, location=[7.00012, 49.02])
        self.assertEqual(check(), (320, False))
        joining["location"] = [7, 49.02]
        parking["ref"] = "B 300"
        self.assertEqual(check(), (320, False))
        del parking["ref"]
        off_ramp["maneuver"]["bearing_before"] = 180
        self.assertEqual(check(), (None, False))


class MotorwayTests(TestCase):
    def setUp(self):
        self.route = [[49, 7], [49.01, 7], [49.02, 7], [49.03, 7]]
        self.stop = dict(lat=49.011, lon=7.001, name="Rastanlage Test West", at_m=1200)
        owner = full_account(user=get_user_model().objects.create_user(username="motorway"))
        self.plan = DrivePlan.objects.create(owner=owner, payload=dict(
            route=self.route, distance_m=3336, stops=[self.stop], created_at="today"))
        self.client.force_login(owner.user)
        session = self.client.session
        session["account_epoch"] = owner.epoch
        session.save()
        self.url = reverse("timeline:motorway")

    @patch("timeline.motorway.request_osrm")
    def test_distance_includes_ramp_and_checks_direction(self, router):
        highway = dict(ref="A 9", intersections=[dict(classes=["motorway"])])
        ramp = dict(distance=328.6, maneuver=dict(type="off ramp", location=[7, 49.01], bearing_before=0))
        road = dict(distance=626.8, maneuver=dict(type="turn"))
        merge = dict(**highway, maneuver=dict(type="merge", location=[7, 49.02], bearing_after=0))
        router.return_value = dict(waypoints=[{}, dict(distance=5)], routes=[dict(legs=[
            dict(steps=[highway, ramp, road]), dict(steps=[merge])])])

        def check():
            return access(self.route, [0, 1112, 2224, 3336], self.stop)

        self.assertEqual(check(), (956, True))
        road["ref"] = "B 300"
        self.assertEqual(check(), (956, False))
        del road["ref"]
        merge["maneuver"]["bearing_after"] = 180
        self.assertEqual(check(), (956, False))
        ramp["maneuver"]["bearing_before"] = 180
        self.assertEqual(check(), (None, False))

    @patch("timeline.motorway.access")
    def test_lazy_cache_and_stale_plan(self, lookup):
        lookup.side_effect = [OSError(), (325, False)]
        data = dict(created="today", offset=0)
        self.assertEqual(self.client.post(self.url, dict(data, created="old")).status_code, 409)
        self.assertEqual(self.client.post(self.url, dict(data, offset=-1)).status_code, 400)
        self.assertEqual(self.client.post(self.url, data).status_code, 503)
        for _ in range(2):
            self.assertEqual(self.client.post(self.url, data).json(), {
                "results": [{"index": 0, "motorway_m": 325, "rest_area": False}], "next": None})
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual(lookup.call_args.kwargs, {"provider": "osrm"})
