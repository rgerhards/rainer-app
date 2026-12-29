import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from core.tests.profiles import full_account

from .mobile import _digest
from .models import MobileDevice
from .wifi_places import MAX_PLACES, read_places, replace_places


def area(**fields):
    area_id = str(uuid4())
    return {
        "id": area_id, "poi": area_id, "name": "Example", "area": "",
        "ssid": '" Example "', "lat": 49.5, "lon": -8.5, "radius": 150,
        "home": False, "pause": True, **fields,
    }


def create_account(username):
    return full_account(user=get_user_model().objects.create_user(username=username))


def create_device(account):
    token = secrets.token_urlsafe(32)
    device = MobileDevice.objects.create(
        account=account, account_epoch=account.epoch, token_digest=_digest("token", token),
        expires_at=timezone.now(), paired_at=timezone.now(),
    )
    return device, token


class WifiPlacesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = create_account("wifi-owner")
        cls.other = create_account("wifi-other")
        cls.device, cls.token = create_device(cls.account)
        _, cls.second_token = create_device(cls.account)
        _, cls.other_token = create_device(cls.other)

    def setUp(self):
        self.api = Client(enforce_csrf_checks=True)
        self.url = reverse("lunch:mobile_wifi_places")

    def post(self, payload, token=""):
        return self.api.post(
            self.url, payload, content_type="application/json",
            headers={"Authorization": f"Bearer {token}"} if token else {}, secure=True,
        )

    def assert_state(self, response, revision, places, conflict=False):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"revision": revision, "places": places, "conflict": conflict})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_account_scope_and_conflict_recovery(self):
        first = area(home=True)
        rows = [first, {**first, "id": str(uuid4()), "area": "Garage", "radius": 25}]
        self.assert_state(self.post({}, self.token), 0, [])
        self.assert_state(self.post({"revision": 0, "places": rows}, self.token), 1, rows)
        self.assert_state(self.post({}, self.second_token), 1, rows)
        self.assert_state(self.post({}, self.other_token), 0, [])
        self.assert_state(self.post({"revision": 0, "places": rows}, self.token), 1, rows)
        self.assert_state(self.post({"revision": 0, "places": []}, self.second_token), 1, rows, conflict=True)
        self.assert_state(self.post({"revision": 1, "places": []}, self.second_token), 2, [])
        self.assert_state(self.post({"revision": 1, "places": rows}, self.token), 2, [], conflict=True)

    def test_access_requires_a_current_paired_device(self):
        self.assertEqual(self.post({}).status_code, 401)
        self.assertEqual(self.api.get(self.url, secure=True).status_code, 405)
        self.device.delete()
        self.assertEqual(self.post({}, self.token).status_code, 401)
        Account.objects.filter(pk=self.account.pk).update(epoch=self.account.epoch + 1)
        self.assertEqual(self.post({}, self.second_token).status_code, 401)

    def test_multi_network_round_trip_and_legacy_edit_do_not_lose_networks(self):
        first = area(home=True)
        networks = [first["ssid"], '"Garten"', '"garten"']
        new = {"multi_ssid": True}
        rows = [{**first, "ssids": networks}]
        self.assert_state(self.post({**new, "revision": 0, "places": rows}, self.token), 1, rows)
        self.assert_state(self.post(new, self.second_token), 1, rows)
        self.assert_state(self.post(new, self.other_token), 0, [])
        self.assert_state(self.post({}, self.second_token), 1, [first])
        garage = {**first, "id": str(uuid4()), "area": "Garage"}
        legacy = [{**first, "radius": 50}, garage]
        self.assert_state(self.post({"revision": 1, "places": legacy}, self.second_token), 2, legacy)
        full = [{**row, "ssids": networks} for row in legacy]
        self.assert_state(self.post(new, self.token), 2, full)
        for replacement in ([], [{**first, "ssid": '"Replaced"'}]):
            self.assert_state(self.post({"revision": 2, "places": replacement}, self.second_token),
                              2, legacy, conflict=True)
        self.assert_state(self.post({**new, "revision": 1, "places": rows}, self.token), 2, full, conflict=True)
        self.assert_state(self.post({**new, "revision": 2, "places": legacy}, self.token), 3, legacy)
        self.assert_state(self.post({**new, "revision": 3, "places": []}, self.token), 4, [])

    def test_network_list_validation_and_consistency_across_circles(self):
        first = area(ssid='"A"')
        good = {**first, "ssids": ['"A"', '"B"']}
        write = {"revision": 0, "multi_ssid": True}
        for value in (None, {}, "A", [], ['"A"'], ['"A"', '"A"'], ['"A"', "A"], ['"B"', '"A"'],
                      ['"A"', 7], ['"A"', '""'], ['"A"', "x\ny"], ['"A"', "ü" * 33],
                      ['"A"', *map(str, range(8))]):
            with self.subTest(value=value):
                result = self.post({**write, "places": [{**first, "ssids": value}]}, self.token)
                self.assertEqual(result.status_code, 400)
        for body in ({"multi_ssid": 1}, {"revision": 0, "places": [good]},
                     {**write, "places": [good, {**first, "id": str(uuid4())}]}):
            self.assertEqual(self.post(body, self.token).status_code, 400)
        self.assert_state(self.post({}, self.token), 0, [])
        # Two different locations may legitimately have the same network names.
        rows = [good, area(ssid=good["ssid"], ssids=good["ssids"], lat=48, name="München")]
        self.assert_state(self.post({**write, "places": rows}, self.token), 1, rows)

    def test_invalid_replacements_leave_state_intact(self):
        first = area(home=True)
        self.assert_state(self.post({"revision": 0, "places": [first]}, self.token), 1, [first])
        bad_rows = [
            [{**first, "id": "invalid"}],
            [{**first, "id": first["id"].upper()}, first],
            [{**first, "name": "a" * 81}],
            [{**first, "area": "Control\ncharacter"}],
            [{**first, "ssid": '"' + "a" * 65 + '"'}],
            [{**first, "ssid": '""'}],
            [{**first, "ssid": "null\0"}],
            [{**first, "lat": True}],
            [{**first, "lon": 180.1}],
            [{**first, "radius": 24}],
            [{**first, "pause": 0}],
            [{**first, "unexpected": True}],
            [first, area(home=True)],
            [first, area(poi=first["poi"], home=True, name="Other")],
            [first, area(poi=first["poi"], home=True, ssid='"Other"')],
            [first, area(poi=first["poi"], home=True, pause=False)],
            [first, area(poi=first["poi"], home=False)],
            [area() for _ in range(MAX_PLACES + 1)],
        ]
        for index, rows in enumerate(bad_rows):
            with self.subTest(case=index):
                response = self.post({"revision": 1, "places": rows}, self.token)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "invalid_request"})
        for payload in [
            {"revision": -1, "places": []}, {"revision": True, "places": []},
            {"revision": 1}, {"places": []}, {"revision": 1, "places": {}},
        ]:
            with self.subTest(payload=payload):
                self.assertEqual(self.post(payload, self.token).status_code, 400)
        self.assert_state(self.post({}, self.token), 1, [first])

    def test_accepts_maximum_count(self):
        rows = [area() for _ in range(MAX_PLACES)]
        self.assert_state(self.post({"revision": 0, "places": rows}, self.token), 1, rows)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentWifiPlacesTests(TransactionTestCase):
    def test_concurrent_first_replacements_share_one_account_revision(self):
        account = create_account("wifi-concurrent")
        barrier = Barrier(2, timeout=10)

        def replace(rows):
            close_old_connections()
            try:
                barrier.wait()
                return replace_places(account, 0, rows)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = [pool.submit(replace, [area()]) for _ in range(2)]
            results = [write.result(timeout=30) for write in writes]
        revision, rows = read_places(account)
        self.assertEqual(revision, 1)
        self.assertEqual(len(rows), 1)
        self.assertCountEqual(results, [(1, rows, True), (1, rows, False)])
