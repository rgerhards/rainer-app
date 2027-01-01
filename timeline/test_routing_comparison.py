from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.tests.profiles import full_account

from .mode_models import MovementDay, RoutingComparisonDay
from .models import DiaryWaypoint
from .movement_routing import RoutingUnavailable
from .routing_comparison import _separation, compare_day


START = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
DAY = START.date()
OSRM = "http://127.0.0.1:5000"
VALHALLA = "http://127.0.0.1:8002"


class RoutingSeparationTests(SimpleTestCase):
    def test_distance_is_independent_of_vertex_density(self):
        simple = [[49, 9], [49.01, 9]]
        dense = [[49, 9], [49.00001, 9], [49.00002, 9], [49.01, 9]]
        self.assertEqual(_separation(simple, dense), (0, 0))
        shifted = [[49, 9.0015], [49.01, 9.0015]]
        self.assertEqual(_separation(simple, shifted), (109, 109))


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
@override_settings(OSRM_URL=OSRM, VALHALLA_URL=VALHALLA)
class DiaryRoutingComparisonTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="routing-comparison-owner")
        cls.other = users.create_user(username="routing-comparison-other")
        cls.account = full_account(user=cls.owner)
        cls.other_account = full_account(user=cls.other)
        point_model = apps.get_model("lunch", "LocationDiaryPoint")
        session = uuid4()
        cls.points = [
            point_model.objects.create(
                account=cls.account, point_id=uuid4(), session_id=session, missed=False,
                recorded_at=START + timedelta(seconds=index * 60),
                latitude=49 + index * 0.012, longitude=9, accuracy=8,
            )
            for index in range(3)
        ]

    def sign_in(self, owner, account):
        self.client.force_login(owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    @staticmethod
    def route(base, points, length):
        shape = [[p.latitude, p.longitude] for p in points]
        if base.startswith("valhalla+"):
            shape[1][1] += 0.002
        return shape, length, 0.99

    @patch("timeline.modes.road_match")
    def test_owner_only_and_cached_separately_from_live_movement(self, route):
        route.side_effect = self.route
        current = MovementDay.objects.create(owner=self.owner, day=DAY, source_fingerprint="original")
        url = reverse("timeline:routing_comparison")
        self.assertEqual(self.client.get(url, {"tag": DAY}).status_code, 302)
        self.sign_in(self.owner, self.account)
        result = self.client.get(url, {"tag": DAY})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result["X-Rainer-Private"], "1")
        self.assertIn("no-store", result["Cache-Control"])
        payload = result.json()
        self.assertEqual({name: row["sections"] for name, row in payload["providers"].items()}, {"osrm": 1, "valhalla": 1})
        self.assertGreater(payload["differences"][0]["max_separation_m"], 80)
        self.assertEqual([call.args[0] for call in route.call_args_list], [OSRM, "valhalla+" + VALHALLA])
        self.assertEqual(self.client.get(url, {"tag": DAY}).json(), payload)
        self.assertEqual(route.call_count, 2)
        self.sign_in(self.other, self.other_account)
        self.assertEqual(self.client.get(url, {"tag": DAY, "owner": self.owner.pk}).status_code, 404)
        current.refresh_from_db()
        self.assertEqual(current.source_fingerprint, "original")
        self.assertEqual(current.segments, [])

    @patch("timeline.manual_routing.manual_shapes")
    @patch("timeline.modes.road_match")
    def test_inserted_anchor_invalidates_both_shapes_and_replaces_estimate(self, route, manual):
        route.side_effect = self.route
        manual.side_effect = lambda owner, points, **kw: {"road": points}
        self.assertEqual(compare_day(self.owner, DAY)["providers"]["osrm"]["sections"], 1)
        before, after = self.points[:2]
        DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=before.point_id, after_point=after.point_id,
            recorded_at=START + timedelta(seconds=30), latitude=49.007, longitude=9.003,
        )
        result = compare_day(self.owner, DAY)
        expected = [[49, 9], [49.007, 9.003], [49.012, 9]]
        for provider in result["providers"].values():
            self.assertEqual(provider["lines"], [expected])
        self.assertEqual([call.kwargs["base"] for call in manual.call_args_list], [OSRM, "valhalla+" + VALHALLA])
        self.assertEqual(RoutingComparisonDay.objects.count(), 1)

    @patch("timeline.modes.road_match", side_effect=RoutingUnavailable)
    def test_transient_outage_is_visible_and_retryable(self, route):
        result = compare_day(self.owner, DAY)
        self.assertTrue(result["providers"]["valhalla"]["pending"])
        self.assertFalse(RoutingComparisonDay.objects.exists())
        route.side_effect = self.route
        self.assertFalse(compare_day(self.owner, DAY)["providers"]["valhalla"]["pending"])

    @patch("timeline.modes.road_match")
    def test_command_reports_differences_without_locations(self, route):
        route.side_effect = self.route
        output = StringIO()
        call_command(
            "compare_diary_routing", "--username", self.owner.username,
            "--start", DAY.isoformat(), "--end", (DAY + timedelta(days=1)).isoformat(),
            "--refresh", stdout=output, stderr=StringIO(),
        )
        report = json.loads(output.getvalue())
        self.assertEqual([day["status"] for day in report["days"]], ["ready", "no_diary"])
        self.assertIn("&vergleich=1", report["largest_geometry_differences"][0]["url"])
        self.assertNotIn('"lines"', output.getvalue())
