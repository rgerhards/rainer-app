from unittest import skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Account


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class WifiPlacesWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.account = Account.objects.create(user=users.create_user(username="wifi-owner"))
        cls.other = Account.objects.create(user=users.create_user(username="wifi-other"))

    def setUp(self):
        self.sign_in(self.client, self.account)
        self.overview = reverse("timeline:wifi_places")
        self.create = reverse("timeline:wifi_place_new")

    def sign_in(self, client, account):
        client.force_login(account.user)
        session = client.session
        session["account_epoch"] = account.epoch
        session.save()

    def places(self, account=None):
        from lunch.wifi_places import read_places

        return read_places(account or self.account)

    def new_place_data(self, revision, **changes):
        return {
            "revision": revision, "name": "Haupthaus", "ssid": ' Test "WLAN" ',
            "pause": "on", "home": "on", "area": "Eingang",
            "lat": "50,1234", "lon": "7.12", "radius": 150,
        } | changes

    def test_create_and_update_group_with_multiple_areas_then_delete(self):
        day = self.client.get(reverse("timeline:overview"))
        self.assertContains(day, f'href="{self.overview}">WLAN-Orte</a>')
        create_page = self.client.get(self.create)
        self.assertTrue(create_page.context["form"]["pause"].value())
        self.assertEqual(create_page.context["form"]["radius"].value(), 150)

        self.assertRedirects(self.client.post(self.create, self.new_place_data(0)), self.overview)
        rev, (first,) = self.places()
        self.assertEqual(first["ssid"], '" Test "WLAN" "')
        self.assertEqual(first["lat"], 50.1234)
        self.assertTrue(first["home"])
        poi = first["poi"]
        area_new = reverse("timeline:wifi_area_new", kwargs={"poi": poi})
        self.assertRedirects(self.client.post(area_new, {
            "revision": rev, "area": "Anbau", "lat": 51, "lon": 8, "radius": 25,
        }), self.overview)
        rev, (first, second) = self.places()
        self.assertEqual(second["poi"], poi)
        self.assertNotEqual(first["id"], second["id"])
        target = {"poi": poi, "area_id": second["id"]}
        edit_area = reverse("timeline:wifi_area_edit", kwargs=target)
        self.assertRedirects(self.client.post(edit_area, {
            "revision": rev, "area": "Garten", "lat": 51.1, "lon": 8, "radius": 1000,
        }), self.overview)
        rev, (first, second) = self.places()
        self.assertEqual((second["area"], second["radius"]), ("Garten", 1000))

        edit_place = reverse("timeline:wifi_place_edit", kwargs={"poi": poi})
        form = self.client.get(edit_place).context["form"]
        self.assertEqual(form["ssid"].value(), ' Test "WLAN" ')
        self.assertRedirects(self.client.post(edit_place, {
            "revision": rev, "name": "Haus", "ssid": "Gemeinsam", "home": "on",
        }), self.overview)
        rev, rows = self.places()
        self.assertEqual({(row["name"], row["ssid"], row["pause"]) for row in rows}, {("Haus", '"Gemeinsam"', False)})

        self.assertRedirects(self.client.post(self.create, self.new_place_data(
            rev, name="Zweiter Ort", ssid="Gemeinsam",
        )), self.overview)
        rev, rows = self.places()
        self.assertEqual({row["ssid"] for row in rows}, {'"Gemeinsam"'})
        self.assertEqual([row["home"] for row in rows], [False, False, True])

        delete_area = reverse("timeline:wifi_area_delete", kwargs=target)
        self.assertContains(self.client.get(delete_area), "Bereich löschen")
        self.assertEqual(self.places(), (rev, rows))
        self.assertRedirects(self.client.post(delete_area, {"revision": rev}), self.overview)
        rev, rows = self.places()
        delete_place = reverse("timeline:wifi_place_delete", kwargs={"poi": poi})
        self.assertContains(self.client.get(delete_place), "WLAN-Ort löschen")
        self.assertEqual(self.places(), (rev, rows))
        self.assertRedirects(self.client.post(delete_place, {"revision": rev}), self.overview)
        self.assertEqual([row["name"] for row in self.places()[1]], ["Zweiter Ort"])

    def test_small_home_area_coordinate_edit_syncs_without_changing_other_fields(self):
        from lunch.test_wifi_places import create_device

        self.assertRedirects(self.client.post(self.create, self.new_place_data(0)), self.overview)
        revision, (home,) = self.places()
        add_area = reverse("timeline:wifi_area_new", kwargs={"poi": home["poi"]})
        self.assertRedirects(self.client.post(add_area, {
            "revision": revision, "area": "Anbau", "lat": 50.1238, "lon": 7.12, "radius": 25,
        }), self.overview)
        revision, (home, sibling) = self.places()

        _, token = create_device(self.account)
        api = Client(enforce_csrf_checks=True)
        api_url = reverse("lunch:mobile_wifi_places")
        api_options = {
            "content_type": "application/json",
            "headers": {"Authorization": f"Bearer {token}"},
            "secure": True,
        }
        snapshot = api.post(api_url, {}, **api_options)
        self.assertEqual(snapshot.status_code, 200)
        self.assertEqual(snapshot.json(), {"revision": revision, "places": [home, sibling], "conflict": False})

        edit_area = reverse("timeline:wifi_area_edit", kwargs={"poi": home["poi"], "area_id": home["id"]})
        for url in (self.create, add_area, edit_area):
            page = self.client.get(url)
            self.assertContains(page, "wifi-position.js")
            self.assertIn("https://tile.openstreetmap.org", page.headers["Content-Security-Policy"])
        self.assertNotIn("https://tile.openstreetmap.org", self.client.get(self.overview).headers["Content-Security-Policy"])
        self.assertRedirects(self.client.post(edit_area, {
            "revision": revision, "area": home["area"], "lat": "50,123409", "lon": home["lon"],
            "radius": home["radius"],
        }), self.overview)
        expected_rows = [{**home, "lat": 50.123409}, sibling]
        self.assertEqual(self.places(), (revision + 1, expected_rows))

        updated = api.post(api_url, {}, **api_options)
        self.assertEqual(updated.status_code, 200)
        expected = {"revision": revision + 1, "places": expected_rows, "conflict": False}
        self.assertEqual(updated.json(), expected)
        stale = api.post(api_url, {"revision": revision, "places": [home, sibling]}, **api_options)
        self.assertEqual(stale.status_code, 200)
        self.assertEqual(stale.json(), {**expected, "conflict": True})
        self.assertEqual(self.places(), (revision + 1, expected_rows))

    def test_stale_create_edit_and_delete_leave_db_unchanged(self):
        self.client.post(self.create, self.new_place_data(0))
        rev, (first,) = self.places()
        poi = {"poi": first["poi"]}
        edit = reverse("timeline:wifi_place_edit", kwargs=poi)
        delete = reverse("timeline:wifi_place_delete", kwargs=poi)
        stale_responses = [
            self.client.post(self.create, self.new_place_data(0)),
            self.client.post(edit, {"revision": 0, "name": "Alt", "ssid": "Alt"}),
            self.client.post(delete, {"revision": 0}),
        ]
        for response in stale_responses:
            self.assertContains(response, "Aktuelle WLAN-Orte öffnen", status_code=409)
        self.assertEqual(self.places(), (rev, [first]))

    def test_validates_coordinates_radius_and_ssid_without_writing(self):
        response = self.client.post(self.create, self.new_place_data(0, lat="NaN", lon=181, radius=24, ssid="ä" * 33))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.context["form"].errors), {"lat", "lon", "radius", "ssid"})
        self.assertEqual(self.places(), (0, []))

    def test_account_scope_csrf_and_last_area(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get(self.overview).status_code, 302)
        self.sign_in(client, self.account)
        self.assertEqual(client.post(self.create, self.new_place_data(0)).status_code, 403)
        self.client.post(self.create, self.new_place_data(0))
        rev, (first,) = self.places()
        last = reverse("timeline:wifi_area_delete", kwargs={"poi": first["poi"], "area_id": first["id"]})
        self.assertContains(self.client.post(last, {"revision": rev}), "hat nur diesen einen Bereich")
        self.assertEqual(self.places(), (rev, [first]))
        self.sign_in(self.client, self.other)
        self.assertNotContains(self.client.get(self.overview), "Haupthaus")
        self.assertEqual(self.client.post(last, {"revision": rev}).status_code, 404)
        edit = reverse("timeline:wifi_place_edit", kwargs={"poi": first["poi"]})
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.places(self.other), (0, []))
