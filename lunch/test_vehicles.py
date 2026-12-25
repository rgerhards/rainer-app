from django.test import Client, TestCase
from django.urls import reverse

from .test_wifi_places import create_account, create_device


FIRST = {"tag": "0123456789abcdef", "name": "Kombi"}
SECOND = {"tag": "1234567890abcdef", "name": "Kleinwagen"}


class VehiclesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = create_account("vehicle-owner")
        cls.other = create_account("vehicle-other")
        cls.device, cls.token = create_device(cls.account)
        _, cls.other_token = create_device(cls.other)

    def setUp(self):
        self.api = Client(enforce_csrf_checks=True)
        self.mobile = reverse("lunch:mobile_vehicles")
        self.overview = reverse("timeline:vehicles")
        self.create = reverse("timeline:vehicle_new")
        self.edit = reverse("timeline:vehicle_edit", args=[FIRST["tag"]])
        self.delete = reverse("timeline:vehicle_delete", args=[FIRST["tag"]])
        self.client.force_login(self.account.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def post_mobile(self, body, token):
        return self.api.post(
            self.mobile, body, content_type="application/json",
            headers={"Authorization": f"Bearer {token}"} if token else {}, secure=True,
        )

    def assert_state(self, response, revision, rows, conflict=False):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"revision": revision, "vehicles": rows, "conflict": conflict})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_mobile_sync_round_trip_and_concurrent_web_edit(self):
        self.assertContains(self.client.get(reverse("timeline:overview")), f'href="{self.overview}">Eigene Fahrzeuge</a>')
        self.assert_state(self.post_mobile({"revision": 0, "vehicles": [SECOND, FIRST]}, self.token), 1, [FIRST, SECOND])
        self.assertContains(self.client.get(self.overview), FIRST["name"])
        changed = {**FIRST, "name": "Mein Kombi"}
        self.assertRedirects(self.client.post(self.edit, {"revision": 1, "name": changed["name"]}), self.overview)
        self.assert_state(self.post_mobile({}, self.token), 2, [changed, SECOND])
        self.assert_state(self.post_mobile({"revision": 1, "vehicles": [SECOND]}, self.token), 2, [changed, SECOND], True)
        self.assertEqual(self.client.post(self.delete, {"revision": 1}).status_code, 409)
        self.assertRedirects(self.client.post(self.delete, {"revision": 2}), self.overview)
        self.assert_state(self.post_mobile({}, self.token), 3, [SECOND])

    def test_web_create_and_mobile_retry(self):
        self.assertRedirects(self.client.post(self.create, {"revision": 0, **FIRST}), self.overview)
        self.assert_state(self.post_mobile({}, self.token), 1, [FIRST])
        self.assert_state(self.post_mobile({"revision": 0, "vehicles": [FIRST]}, self.token), 1, [FIRST])
        self.assertContains(self.client.post(self.create, {"revision": 1, **FIRST}), "bereits ein Fahrzeug")
        self.assert_state(self.post_mobile({"revision": 1, "vehicles": []}, self.token), 2, [])
        self.assertNotContains(self.client.get(self.overview), FIRST["name"])

    def test_only_configured_tags_and_labels_are_accepted(self):
        malformed = [
            [{**FIRST, "address": "11:22:33:44:55:66"}],
            [{**FIRST, "tag": "11:22:33:44:55:66"}],
            [{**FIRST, "name": "Line\nbreak"}],
            [{**FIRST, "name": " "}],
            [FIRST, FIRST],
        ]
        for rows in malformed:
            with self.subTest(rows=rows):
                self.assertEqual(self.post_mobile({"revision": 0, "vehicles": rows}, self.token).status_code, 400)
        self.assert_state(self.post_mobile({}, self.token), 0, [])

    def test_mobile_token_and_account_scope(self):
        self.assertEqual(self.post_mobile({}, "").status_code, 401)
        self.assert_state(self.post_mobile({"revision": 0, "vehicles": [FIRST]}, self.token), 1, [FIRST])
        self.assert_state(self.post_mobile({}, self.other_token), 0, [])
        self.device.delete()
        self.assertEqual(self.post_mobile({}, self.token).status_code, 401)
