from datetime import date, datetime, timedelta, timezone
from unittest import skipUnless
from unittest.mock import patch
import re
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from core.tests.profiles import full_account

from .location_diary import diary_map
from .models import DiaryWaypoint


DAY = date(2026, 3, 29)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class DiaryWaypointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="waypoint-owner")
        cls.account = full_account(user=cls.owner)
        cls.other = users.create_user(username="waypoint-other")
        cls.other_account = full_account(user=cls.other)

    def setUp(self):
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.session_id = uuid.uuid4()
        point_model = apps.get_model("lunch", "LocationDiaryPoint")
        base = datetime(2026, 3, 29, 8, tzinfo=timezone.utc)
        self.before = point_model.objects.create(
            account=self.account, point_id=uuid.uuid4(), session_id=self.session_id,
            missed=False, recorded_at=base, latitude=49, longitude=9, accuracy=8,
        )
        self.after = point_model.objects.create(
            account=self.account, point_id=uuid.uuid4(), session_id=self.session_id,
            missed=True, recorded_at=base.replace(minute=10), latitude=49.001, longitude=9.001, accuracy=8,
        )

    def payload(self, **overrides):
        return {
            "day": DAY.isoformat(), "before": str(self.before.point_id), "after": str(self.after.point_id),
            "latitude": "49.0005", "longitude": "9.0005", **overrides,
        }

    @patch("timeline.manual_routing.manual_shapes")
    def test_save_routes_immediately_and_reloads_all_anchors_in_order(self, route):
        self.after.missed = False
        self.after.recorded_at = self.before.recorded_at + timedelta(seconds=90)
        self.after.save(update_fields=["missed", "recorded_at"])
        url = reverse("timeline:waypoint_save")
        route.side_effect = lambda owner, points, **kw: {"road": points, "foot": points}
        late = self.client.post(url, self.payload(recorded_at="2026-03-29T08:01:00Z")).json()
        route.assert_called_once()
        self.assertEqual(route.call_args.args[0], self.owner.pk)
        early = self.client.post(url, self.payload(
            latitude="49.0002", recorded_at="2026-03-29T08:00:20Z",
        )).json()
        expected = [[49, 9], [49.0002, 9.0005], [49.0005, 9.0005], [49.001, 9.001]]
        self.assertEqual(early["routes"]["road"], expected)
        updated = self.client.post(url, self.payload(
            waypoint=late["id"], latitude="49.0007", recorded_at="2026-03-29T08:01:01Z",
        )).json()
        expected[2][0] = 49.0007
        self.assertEqual(updated["routes"]["foot"], expected)
        page = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        routes = page.context["diary"]["manualRoutes"][str(self.before.point_id)]
        self.assertEqual(routes["road"], expected)
        remove = reverse("timeline:waypoint_delete")
        result = self.client.post(remove, self.payload(waypoint=early["id"])).json()
        self.assertEqual(result["routes"]["road"], [expected[0], *expected[2:]])
        route.reset_mock()
        self.assertNotIn("routes", self.client.post(remove, self.payload(waypoint=late["id"])).json())
        route.assert_not_called()

    @patch("timeline.manual_routing.manual_shapes")
    def test_gap_routes_use_only_own_saved_points(self, route):
        route.return_value = {"road": [[49, 9], [49.0005, 9.0005], [49.001, 9.001]]}
        result = self.client.post(reverse("timeline:waypoint_save"), self.payload()).json()
        self.assertEqual(route.call_args.args, (self.owner.pk, result["routes"]["road"]))
        page = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual(page.context["diary"]["gaps"][0]["routes"], result["routes"])

    def test_insert_into_any_segment_and_edit_independently(self):
        url = reverse("timeline:waypoint_save")
        first = self.client.post(url, self.payload())
        self.assertEqual(first.status_code, 200)
        first_id = first.json()["id"]
        second = self.client.post(url, self.payload(left=first_id, latitude="49.0008"))
        self.assertEqual(second.status_code, 200)
        second_id = second.json()["id"]
        middle = self.client.post(url, self.payload(left=first_id, right=second_id, latitude="49.0006"))
        self.assertEqual(middle.status_code, 200)
        middle_id = middle.json()["id"]
        head = self.client.post(url, self.payload(right=first_id, latitude="49.0003"))
        self.assertEqual(head.status_code, 200)
        head_id = head.json()["id"]
        stale = self.client.post(url, self.payload(left=first_id, right=second_id))
        self.assertEqual(stale.status_code, 409)

        changed = self.client.post(url, self.payload(waypoint=middle_id, latitude="49.0007"))
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["id"], middle_id)
        self.assertEqual(
            [(point["id"], point["latitude"]) for point in changed.json()["waypoints"]],
            [(head_id, 49.0003), (first_id, 49.0005), (middle_id, 49.0007), (second_id, 49.0008)],
        )
        page = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual(
            page.context["diary"]["gaps"][0]["waypoints"],
            changed.json()["waypoints"],
        )
        self.assertFalse(DiaryWaypoint.objects.filter(owner=self.other).exists())
        self.assertEqual(apps.get_model("lunch", "LocationDiaryPoint").objects.count(), 2)

    def test_waypoint_between_continuous_samples_keeps_original_geometry(self):
        url = reverse("timeline:waypoint_save")
        untimed = self.client.post(url, self.payload())
        self.assertEqual(untimed.status_code, 200)
        self.after.missed = False
        self.after.recorded_at = self.before.recorded_at + timedelta(seconds=5)
        self.after.save(update_fields=["missed", "recorded_at"])
        original, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(diary["gaps"], [])
        self.assertTrue(diary["editableSegments"])
        first, last = diary["points"][0]
        self.assertEqual(first["id"], str(self.before.point_id))
        self.assertEqual(last["at"], "2026-03-29T10:00:05+02:00")
        self.assertTrue(first["editableAfter"])
        self.assertFalse(last.get("editableAfter"))
        self.assertEqual(diary["segmentWaypoints"], {})

        recorded_at = "2026-03-29T08:00:02Z"
        added = self.client.post(url, self.payload(recorded_at=recorded_at))
        self.assertEqual(added.status_code, 200)
        waypoint_id = added.json()["id"]
        edited = self.client.post(url, self.payload(
            waypoint=waypoint_id, longitude="9.0007", recorded_at=recorded_at,
        ))
        self.assertEqual(edited.status_code, 200)
        geometry, _, diary = diary_map(self.owner, DAY)
        self.assertEqual(geometry, original)
        self.assertEqual(diary["segmentWaypoints"], {
            str(self.before.point_id): [{
                "id": waypoint_id, "latitude": 49.0005, "longitude": 9.0007,
                "manual": True, "recorded_at": "2026-03-29T10:00:02+02:00", "time": "10:00:02 CEST",
            }],
        })
        page = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        manual_event, = [event for event in page.context["events"] if event["title"] == "Manuell eingefügt"]
        self.assertEqual(manual_event["point"], [49.0005, 9.0007])
        self.assertEqual(manual_event["at"], "2026-03-29T10:00:02+02:00")
        self.assertEqual(manual_event["clock"], "10:00")

        deleted = self.client.post(reverse("timeline:waypoint_delete"), self.payload(waypoint=waypoint_id))
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(diary_map(self.owner, DAY)[2]["segmentWaypoints"], {})
        self.assertTrue(DiaryWaypoint.objects.filter(pk=untimed.json()["id"], recorded_at__isnull=True).exists())
        self.assertEqual(type(self.before).objects.count(), 2)

    def test_continuous_waypoint_requires_adjacent_points_with_distinct_times(self):
        self.after.missed = False
        self.after.save(update_fields=["missed"])
        mid = type(self.before).objects.create(
            account=self.account, point_id=uuid.uuid4(), session_id=self.session_id,
            recorded_at=self.before.recorded_at, latitude=49, longitude=9, accuracy=8,
        )
        url = reverse("timeline:waypoint_save")
        recorded_at = "2026-03-29T08:00:03Z"
        self.assertEqual(self.client.post(url, self.payload(recorded_at=recorded_at)).status_code, 404)
        self.assertEqual(self.client.post(url, self.payload(
            after=str(mid.point_id), recorded_at=recorded_at,
        )).status_code, 404)
        self.assertEqual(self.client.post(url, self.payload(
            before=str(mid.point_id), recorded_at=recorded_at,
        )).status_code, 200)

    def test_continuous_waypoints_are_ordered_by_time_and_require_unique_interior_instants(self):
        self.after.missed = False
        self.after.save(update_fields=["missed"])
        url = reverse("timeline:waypoint_save")
        for value in ("", "2026-03-29T08:00:01", "2026-03-29T08:00:00Z", "2026-03-29T08:10:00Z"):
            with self.subTest(value=value):
                result = self.client.post(url, self.payload(recorded_at=value))
                self.assertEqual(result.status_code, 400)
                self.assertEqual(result.json()["error"], "invalid_time")
        self.assertFalse(DiaryWaypoint.objects.exists())

        later = self.client.post(url, self.payload(recorded_at="2026-03-29T08:00:04Z"))
        self.assertEqual(later.status_code, 200)
        later_id = later.json()["id"]
        earlier = self.client.post(url, self.payload(recorded_at="2026-03-29T08:00:02Z"))
        self.assertEqual(earlier.status_code, 200)
        earlier_id = earlier.json()["id"]
        self.assertEqual([point["id"] for point in earlier.json()["waypoints"]], [earlier_id, later_id])
        duplicate = self.client.post(url, self.payload(recorded_at="2026-03-29T10:00:02+02:00"))
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"], "time_conflict")
        moved = self.client.post(url, self.payload(waypoint=later_id, recorded_at="2026-03-29T08:00:01Z"))
        self.assertEqual(moved.status_code, 200)
        self.assertEqual([point["id"] for point in moved.json()["waypoints"]], [later_id, earlier_id])
        self.assertEqual(diary_map(self.owner, DAY)[2]["segmentWaypoints"][str(self.before.point_id)],
                         moved.json()["waypoints"])

    def test_delete_is_owner_scoped_and_leaves_measured_points_untouched(self):
        waypoint = DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=self.before.point_id, after_point=self.after.point_id,
            latitude=49.0005, longitude=9.0005,
        )
        remaining = DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=self.before.point_id, after_point=self.after.point_id,
            latitude=49.0006, longitude=9.0006, position=1,
        )
        foreign = DiaryWaypoint.objects.create(
            owner=self.other, day=DAY, before_point=self.before.point_id, after_point=self.after.point_id,
            latitude=49.0004, longitude=9.0004,
        )
        self.client.force_login(self.other)
        session = self.client.session
        session["account_epoch"] = self.other_account.epoch
        session.save()
        response = self.client.post(reverse("timeline:waypoint_delete"), self.payload(waypoint=waypoint.pk))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(DiaryWaypoint.objects.filter(pk=waypoint.pk).exists())
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        response = self.client.post(reverse("timeline:waypoint_delete"), self.payload(waypoint=foreign.pk))
        self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse("timeline:waypoint_save"), self.payload(waypoint=foreign.pk))
        self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse("timeline:waypoint_delete"), self.payload(waypoint=waypoint.pk))
        self.assertEqual(response.json(), {
            "waypoints": [{"id": remaining.pk, "latitude": 49.0006, "longitude": 9.0006}],
        })
        self.assertFalse(DiaryWaypoint.objects.filter(pk=waypoint.pk).exists())
        self.assertTrue(DiaryWaypoint.objects.filter(pk=foreign.pk).exists())
        self.assertEqual(apps.get_model("lunch", "LocationDiaryPoint").objects.count(), 2)

    def test_invalid_or_unconnected_gap_and_coordinates_are_rejected(self):
        url = reverse("timeline:waypoint_save")
        for overrides in (
            {"latitude": "nan"}, {"longitude": "181"},
            {"day": "not-a-date"},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.client.post(url, self.payload(**overrides)).status_code, 400)
        self.assertEqual(self.client.post(url, self.payload(before=str(uuid.uuid4()))).status_code, 404)
        self.after.session_id = uuid.uuid4()
        self.after.save(update_fields=["session_id"])
        response = self.client.post(url, self.payload())
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DiaryWaypoint.objects.exists())

    def test_rendered_editor_can_save_move_and_delete_with_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        session = client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        page = client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()}, secure=True)
        editor = page.content.decode().split('id="timeline-waypoint-editor"', 1)[1].split("</form>", 1)[0]
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', editor)
        self.assertIsNotNone(token)
        data = self.payload(csrfmiddlewaretoken=token.group(1))
        headers = {"secure": True, "HTTP_ORIGIN": "https://testserver"}
        for latitude in ("49.0005", "49.0008"):
            data["latitude"] = latitude
            response = client.post(reverse("timeline:waypoint_save"), data, **headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(DiaryWaypoint.objects.get(owner=self.owner).latitude, float(latitude))
            data["waypoint"] = response.json()["id"]
        response = client.post(reverse("timeline:waypoint_delete"), data, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(DiaryWaypoint.objects.exists())

    def test_post_requires_login_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("timeline:waypoint_save")
        response = Client().post(url, self.payload())
        self.assertEqual(response.status_code, 302)
        client.force_login(self.owner)
        session = client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.assertEqual(client.post(url, self.payload()).status_code, 403)
