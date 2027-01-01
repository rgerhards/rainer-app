from datetime import date
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from core.tests.profiles import full_account
from core.valhalla import ValhallaUnavailable

from .ev_models import ChargingSite, DrivePlan
from .ev_routing import PlanningError, plan, reachable
from .management.commands.import_chargers import replace


HEADER = (
    "Letzte Aktualisierung vom: 08.12.2026\n"
    "Ladeeinrichtungs-ID;Betreiber;Status;Straße;Hausnummer;Postleitzahl;Ort;Breitengrad;"
    "Längengrad;Anzahl Ladepunkte;Steckertypen1;Nennleistung Stecker1\n"
)
ROW = (
    '123;EWE Go GmbH;In Betrieb;Hauptstraße;2;12345;Beispiel;49,001;7,01;1;'
    '"DC Fahrzeugkupplung Typ Combo 2 (CCS); DC CHAdeMO";"150; 50"\n'
)


class RegisterTests(TestCase):
    def test_import_counts_cables_as_one_point_and_preserves_each_rating(self):
        csv = HEADER + ROW + ROW + ROW.replace("In Betrieb", "In Wartung")
        # A duplicate in a tiny sample exceeds the guard against truncated files.
        with self.assertRaises(CommandError):
            replace(StringIO(csv), minimum=1)
        self.assertEqual(replace(StringIO(HEADER + ROW), minimum=1), (1, 1, 0))
        site = ChargingSite.objects.get()
        self.assertEqual(site.data_date, date(2026, 12, 8))
        self.assertEqual(len(site.points), 1)
        self.assertEqual(site.points[0]["dc_kw"], 150)
        self.assertEqual(site.points[0]["ratings"], {"CCS": 150, "CHAdeMO": 50})
        with self.assertRaises(CommandError):
            replace(StringIO(HEADER + ROW.replace("In Betrieb", "In Wartung")), minimum=1)
        self.assertEqual(ChargingSite.objects.get().pk, "123")


@override_settings(OSRM_URL="http://127.0.0.1:5000", EV_ROUTER="osrm")
class PlannerTests(TestCase):
    def setUp(self):
        self.owner = full_account(user=get_user_model().objects.create_user(username="ev-test"))
        self.other = full_account(user=get_user_model().objects.create_user(username="ev-test-2"))
        self.url = reverse("timeline:ev")
        self.login(self.owner)
        replace(StringIO(HEADER + ROW + ROW.replace("123;", "456;")), minimum=1)

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    @override_settings(EV_ROUTER="valhalla", VALHALLA_URL="http://valhalla:8002")
    @patch("timeline.ev_routing.request_osrm")
    @patch("timeline.ev_valhalla.request")
    def test_ev_provider_and_whole_plan_fallback(self, valhalla, osrm):
        route = {"routes": [{"distance": 1460, "duration": 120, "geometry": {
            "coordinates": [[7, 49], [7.01, 49], [7.02, 49]],
        }}], "waypoints": [{"distance": 0}, {"distance": 0}]}
        table = {"distances": [[0, 1460, 900], [], [0, 860]], "durations": [[0, 120, 80], [], [0, 90]],
                 "sources": [{"distance": 0}] * 3}
        valhalla.side_effect = [route, table]
        data = {"start": "49,7", "end": "49,7.02"}
        self.assertRedirects(self.client.post(self.url, data), self.url)
        stored = DrivePlan.objects.get(owner=self.owner).payload
        self.assertEqual(stored["router"], "valhalla")
        self.assertEqual(stored["stops"][0]["detour_m"], 300)
        osrm.assert_not_called()
        valhalla.side_effect = PlanningError("Keine Verbindung")
        self.assertContains(self.client.post(self.url, data), "Keine Verbindung")
        osrm.assert_not_called()
        valhalla.side_effect = ValhallaUnavailable
        with self.assertRaises(PlanningError):
            plan(**data, via="49.001,7.01", provider=stored["router"])
        osrm.assert_not_called()
        valhalla.side_effect = [route, ValhallaUnavailable()]
        osrm.side_effect = [route, table]
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertEqual(DrivePlan.objects.get(owner=self.owner).payload["router"], "osrm")
        self.assertEqual([call.args[0] for call in osrm.call_args_list], ["route", "table"])

    @patch("timeline.ev_routing.request_osrm")
    def test_private_plan_includes_access_distance_and_grouped_sites(self, osrm):
        osrm.side_effect = [
            {"routes": [{"distance": 1460, "duration": 120, "geometry": {
                "coordinates": [[7, 49], [7.01, 49], [7.02, 49]],
            }}], "waypoints": [{"distance": 0}, {"distance": 0}]},
            {"distances": [[0, 1460, 900], [], [0, 860]], "durations": [[0, 120, 80], [], [0, 90]],
             "sources": [{"distance": 0}] * 3},
        ]
        response = self.client.post(self.url, {"start": "49,7", "end": "49,7.02"})
        self.assertRedirects(response, self.url)
        stored = DrivePlan.objects.get(owner=self.owner).payload
        self.assertEqual(len(stored["stops"]), 1)
        stop = stored["stops"][0]
        self.assertEqual(stop["count"], 2)
        self.assertEqual(stop["at_m"], 730)
        self.assertEqual(stop["access_m"], 170)
        self.assertEqual(stop["detour_m"], 300)
        self.assertEqual(stop["detour_s"], 50)
        self.assertNotIn("cards", stop)
        response = self.client.get(self.url)
        self.assertContains(response, "EWE Go GmbH")
        self.assertIn("tile.openstreetmap.org", response.headers["Content-Security-Policy"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.login(self.other)
        self.assertNotContains(self.client.get(self.url), "EWE Go GmbH")
        self.client.post(self.url, {"action": "delete"})
        self.assertTrue(DrivePlan.objects.filter(owner=self.owner).exists())
        self.login(self.owner)
        self.client.post(self.url, {"action": "delete"})
        self.assertFalse(DrivePlan.objects.exists())

    @patch("timeline.ev_routing.request_osrm")
    def test_alternatives_route_via_waypoint_and_preserve_main_plan(self, osrm):
        def service(method, locations, options, timeout):
            if method == "table":
                return {"distances": [[0, 2500, 1300], [], [0, 1400]],
                        "durations": [[0, 240, 100], [], [0, 150]], "sources": [{"distance": 0}] * 3}
            return {"routes": [{"distance": 2500, "duration": 240, "geometry": {
                "coordinates": [[lon, lat] for lat, lon in locations],
            }}], "waypoints": [{"distance": 0} for _ in locations]}

        osrm.side_effect = service
        self.assertRedirects(self.client.post(self.url, {"start": "49,7", "end": "49,7.02"}), self.url)
        saved = DrivePlan.objects.get(owner=self.owner)
        main = saved.payload
        saved.motorway_access = {"test": [400, True]}
        saved.save(update_fields=["motorway_access"])
        for slot, via in ((2, "49.001,7.01"), (1, "49.002,7.01")):
            request = {"action": f"alternative-{slot}", f"alternative-{slot}-via": via,
                       "created": main["created_at"]}
            osrm.reset_mock()
            self.assertRedirects(self.client.post(self.url, request), self.url)
            routes = [call.args[1] for call in osrm.call_args_list if call.args[0] == "route"]
            self.assertEqual(routes, [[(49, 7), tuple(map(float, via.split(","))), (49, 7.02)]])
        saved.refresh_from_db()
        self.assertEqual(saved.motorway_access, {"test": [400, True]})
        self.assertEqual({key: saved.payload[key] for key in main}, main)
        self.assertEqual([item["slot"] for item in saved.payload["alternatives"]], [1, 2])
        self.assertTrue(all(item["stops"] for item in saved.payload["alternatives"]))
        page = self.client.get(self.url)
        self.assertContains(page, "Alternativen bei Stau")
        self.assertContains(page, "ev-alternative-preview")
        self.assertNotIn("alternatives", page.context["plan"])
        self.assertEqual(page.context["alternative_preview"][0].keys(), {"slot", "route"})

        request = {"action": "remove-alternative-1", "created": "old"}
        self.assertContains(self.client.post(self.url, request), "Die Hauptroute wurde geändert")
        self.login(self.other)
        request["created"] = main["created_at"]
        self.assertContains(self.client.post(self.url, request), "zuerst eine Hauptroute speichern")
        saved.refresh_from_db()
        self.assertEqual(len(saved.payload["alternatives"]), 2)
        self.login(self.owner)
        self.assertRedirects(self.client.post(self.url, request), self.url)
        saved.refresh_from_db()
        self.assertEqual([item["slot"] for item in saved.payload["alternatives"]], [2])

        self.assertRedirects(self.client.post(self.url, {"start": "49,7", "end": "49,7.03"}), self.url)
        saved.refresh_from_db()
        self.assertNotIn("alternatives", saved.payload)

    @patch("timeline.ev_routing.request_osrm")
    def test_unreachable_and_opposite_carriageway_rejected(self, osrm):
        osrm.return_value = {
            "distances": [[0, 1000, 400, None, 10000], [], [0, 600], [0, 35], [0, 4000]],
            "durations": [[0, 80, 40, None, 750], [], [0, 40], [0, 4], [0, 300]],
            "sources": [{"distance": 0}] * 2 + [{"distance": 260}] + [{"distance": 0}] * 2,
        }
        stops = [{"lat": 49, "lon": 7, "at_m": at} for at in (400, 500, 600)]
        self.assertEqual(list(reachable([[49, 7], [49, 7.01]], [0, 1000], stops, float("inf"))), [])

    @override_settings(OSRM_URL="")
    def test_no_service_fails_closed_without_replacing_saved_route(self):
        with self.assertRaises(PlanningError):
            plan("Beispiel", "49,7")
        DrivePlan.objects.create(owner=self.owner, payload={"name": "Alte Route", "stops": []})
        response = self.client.post(self.url, {"start": "12345", "end": "49,7"})
        self.assertContains(response, "Alte Route")
        self.assertContains(response, "nicht eingerichtet")
        self.assertIn("tile.openstreetmap.org", response.headers["Content-Security-Policy"])
