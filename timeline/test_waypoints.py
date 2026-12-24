from datetime import date, datetime, timezone
from unittest import skipUnless
import re
import uuid

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Account

from .models import DiaryWaypoint


DAY = date(2026, 3, 29)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class DiaryWaypointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="waypoint-owner")
        cls.account = Account.objects.create(user=cls.owner)
        cls.other = users.create_user(username="waypoint-other")
        cls.other_account = Account.objects.create(user=cls.other)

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

    def test_save_is_owner_scoped_upsert_and_does_not_create_measured_point(self):
        url = reverse("timeline:waypoint_save")
        first = self.client.post(url, self.payload())
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), {"id": first.json()["id"], "latitude": 49.0005, "longitude": 9.0005})
        changed = self.client.post(url, self.payload(latitude="49.0007"))
        self.assertEqual(changed.json()["id"], first.json()["id"])
        self.assertEqual(DiaryWaypoint.objects.filter(owner=self.owner).count(), 1)
        self.assertEqual(DiaryWaypoint.objects.get(owner=self.owner).latitude, 49.0007)
        self.assertFalse(DiaryWaypoint.objects.filter(owner=self.other).exists())
        self.assertEqual(apps.get_model("lunch", "LocationDiaryPoint").objects.count(), 2)

    def test_delete_is_owner_scoped_and_leaves_measured_points_untouched(self):
        waypoint = DiaryWaypoint.objects.create(
            owner=self.owner, day=DAY, before_point=self.before.point_id, after_point=self.after.point_id,
            latitude=49.0005, longitude=9.0005,
        )
        self.client.force_login(self.other)
        session = self.client.session
        session["account_epoch"] = self.other_account.epoch
        session.save()
        response = self.client.post(reverse("timeline:waypoint_delete"), self.payload())
        self.assertEqual(response.status_code, 404)
        self.assertTrue(DiaryWaypoint.objects.filter(pk=waypoint.pk).exists())
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        response = self.client.post(reverse("timeline:waypoint_delete"), self.payload())
        self.assertEqual(response.json(), {"deleted": True})
        self.assertFalse(DiaryWaypoint.objects.exists())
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
