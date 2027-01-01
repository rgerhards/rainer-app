import json
from unittest import SkipTest
from unittest.mock import patch
from urllib.error import URLError

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Account

if "vacations" not in settings.APP_MODULES:
    raise SkipTest("Reisen deaktiviert")

from .models import Destination, PlanningDraft
from .road import MAX_REPLY_BYTES


@override_settings(OSRM_URL="http://osrm.internal:5000")
class RoadLegTests(TestCase):
    def setUp(self):
        self.owner, self.guest = [
            Account.objects.create(user=get_user_model().objects.create_user(name), module_keys=["vacations"])
            for name in ("planner", "guest")
        ]
        self.draft = self.make_draft("Reise")
        self.start = self.draft.stages.create(title="Beginn", latitude=0, longitude=10)
        self.end = self.draft.stages.create(title="Ziel", latitude=1, longitude=11)
        self.login(self.owner)

    def make_draft(self, title):
        return PlanningDraft.objects.create(space=Destination.objects.create(owner=self.owner.user, title=title))

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def url(self, *, end=None):
        return reverse("vacations:road_leg", args=(self.draft.pk, self.start.pk, (end or self.end).pk))

    @patch("vacations.road.build_opener")
    def test_return_coordinates_in_map_order_and_disable_caching(self, opener):
        read = opener.return_value.open.return_value.__enter__.return_value.read
        read.return_value = json.dumps({
            "code": "Ok",
            "routes": [{
                "geometry": {"type": "LineString", "coordinates": [[10, 0], [10.5, 0.6], [11, 1]]},
                "distance": 180000.5,
                "duration": 9000,
            }],
        }).encode()
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "points": [[0, 10], [0.6, 10.5], [1, 11]],
            "meters": 180000.5,
            "seconds": 9000,
        })
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("private", response.headers["Cache-Control"])
        url = opener.return_value.open.call_args.args[0]
        self.assertTrue(url.startswith("http://osrm.internal:5000/route/v1/driving/10.000000,0.000000;11.000000,1.000000?"))
        self.assertEqual(opener.call_args.args[0].proxies, {})
        self.assertIsNone(opener.call_args.args[1].redirect_request())
        read.assert_called_once_with(MAX_REPLY_BYTES + 1)

    @patch("vacations.road.build_opener")
    def test_access_and_stage_scope(self, opener):
        other = self.make_draft("Andere Reise")
        other_stage = other.stages.create(title="Anderes Ziel", latitude=1, longitude=2)
        self.assertEqual(self.client.get(self.url(end=other_stage)).status_code, 404)
        self.login(self.guest)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        share = self.draft.shares.create(recipient=self.guest.user, role="read")
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        opener.assert_not_called()
        share.role = "write"
        share.save(update_fields=["role"])
        opener.return_value.open.side_effect = URLError("unavailable")
        self.assertEqual(self.client.get(self.url()).json(), {})
        opener.assert_called_once()

    @patch("vacations.road.build_opener")
    def test_disabled_or_missing_coordinates_do_not_call_osrm(self, opener):
        with self.settings(OSRM_URL=""):
            self.assertEqual(self.client.get(self.url()).json(), {})
        unknown = self.draft.stages.create(title="Ziel ohne Koordinaten")
        self.assertEqual(self.client.get(self.url(end=unknown)).json(), {})
        self.assertEqual(self.client.get(self.url(end=self.start)).json(), {})
        opener.assert_not_called()

    @patch("vacations.road.build_opener")
    def test_unavailable_or_invalid_osrm_responses(self, opener):
        invalid_coordinate = {
            "code": "Ok",
            "routes": [{
                "geometry": {"type": "LineString", "coordinates": [[10, 0], [11, 91]]},
                "distance": 120,
                "duration": 15,
            }],
        }
        read = opener.return_value.open.return_value.__enter__.return_value.read
        for reply in (
            b'{"code":"NoRoute"}', b'{"code":"Ok","routes":[]}', b"x" * (MAX_REPLY_BYTES + 1),
            b"invalid json", json.dumps(invalid_coordinate).encode(),
        ):
            with self.subTest(reply_size=len(reply)):
                read.return_value = reply
                self.assertEqual(self.client.get(self.url()).json(), {})
        opener.return_value.open.side_effect = TimeoutError
        self.assertEqual(self.client.get(self.url()).json(), {})

    @override_settings(OSRM_ME_URL="http://routing-me:5000")
    @patch("vacations.road.build_opener")
    def test_select_regional_graph_only_for_local_leg(self, opener):
        request = opener.return_value.open
        request.side_effect = TimeoutError
        self.start.latitude, self.start.longitude = 42.4247, 18.7712
        self.start.save()
        self.end.latitude, self.end.longitude = 42.286, 18.84
        self.end.save()
        self.client.get(self.url())
        self.assertTrue(request.call_args.args[0].startswith("http://routing-me:5000/"))
        self.end.latitude, self.end.longitude = 49, 9
        self.end.save()
        self.client.get(self.url())
        self.assertTrue(request.call_args.args[0].startswith("http://osrm.internal:5000/"))

    @override_settings(VACATION_ROUTER="valhalla", VALHALLA_URL="http://valhalla.internal:8002")
    @patch("vacations.road.build_opener")
    @patch("core.valhalla.build_opener")
    def test_select_valhalla_for_planning_leg(self, valhalla, osrm):
        read = valhalla.return_value.open.return_value.__enter__.return_value.read
        read.return_value = json.dumps({
            "code": "Ok",
            "waypoints": [{"distance": 1}, {"distance": 2}],
            "routes": [{
                "geometry": {"type": "LineString", "coordinates": [[10, 0], [11, 1]]},
                "distance": 180000.5, "duration": 9000,
            }],
        }).encode()
        self.assertEqual(self.client.get(self.url()).json(), {
            "points": [[0, 10], [1, 11]], "meters": 180000.5, "seconds": 9000,
        })
        request = valhalla.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://valhalla.internal:8002/route")
        self.assertEqual(json.loads(request.data)["costing"], "auto")
        osrm.assert_not_called()
