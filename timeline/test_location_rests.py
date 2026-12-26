from datetime import date, datetime
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .location_diary import diary_map
from .location_rests import day_rests
from .modes import _snapshot


DAY = date(2026, 3, 29)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class LocationRestDayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="rest-owner")
        cls.account = Account.objects.create(user=cls.owner)
        cls.other = Account.objects.create(user=users.create_user(username="other-rest-owner"))

    def rest(self, start, end, **fields):
        defaults = {
            "account": self.account, "rest_id": uuid4(), "session_id": uuid4(),
            "started_at": datetime.fromisoformat(start), "ended_at": datetime.fromisoformat(end),
            "sensor": "stationary_motion", "reason": "motion", "interval_s": 300,
        }
        return apps.get_model("lunch", "LocationRest").objects.create(**(defaults | fields))

    def test_overnight_rest_uses_elapsed_time_on_dst_day_and_keeps_real_battery_endpoints(self):
        self.rest("2026-03-28T22:55:00+00:00", "2026-03-29T01:06:00+00:00",
                  battery_start=80, battery_end=79, plugged_start=False, plugged_end=True)
        self.rest("2026-03-29T09:00:00+00:00", "2026-03-29T09:30:00+00:00", account=self.other)
        self.rest("2026-03-28T22:50:00+00:00", "2026-03-28T23:00:00+00:00")
        phases = day_rests(self.owner, DAY)
        self.assertEqual(len(phases), 1)
        phase = phases[0]
        self.assertEqual(phase["duration"], "02:06:00")
        self.assertEqual(phase["skipped"], 26)
        self.assertAlmostEqual(phase["width_percent"], 2.1 / 23 * 100)
        self.assertTrue(phase["clipped"])
        self.assertEqual((phase["battery_start"], phase["battery_end"], phase["battery_delta"]), (80, 79, -1))
        self.assertEqual((phase["plugged_start"], phase["plugged_end"]), (False, True))

    def test_rest_shows_version_when_known(self):
        self.rest("2026-03-29T08:02:00+00:00", "2026-03-29T08:06:00+00:00")
        self.rest("2026-03-29T09:02:00+00:00", "2026-03-29T09:06:00+00:00", app_version="0.6.3")
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertContains(response, "<dt>APK-Version</dt><dd>0.6.3</dd>", count=1)

    def test_rest_breaks_short_route_link_and_does_not_add_a_point(self):
        session = uuid4()
        self.rest("2026-03-29T08:02:00+00:00", "2026-03-29T08:06:00+00:00", session_id=session)
        for minute, missed in [(0, False), (7, False), (9, True)]:
            apps.get_model("lunch", "LocationDiaryPoint").objects.create(
                account=self.account, point_id=uuid4(), session_id=session, missed=missed,
                recorded_at=datetime.fromisoformat(f"2026-03-29T08:{minute:02}:00+00:00"),
                latitude=49, longitude=9, accuracy=10,
            )
        geometry, _, source = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [[[49, 9]], [[49, 9]], [[49, 9]]])
        self.assertEqual([(gap["rest"], gap["connected"]) for gap in source["gaps"]],
                         [(True, False), (False, True)])
        self.assertFalse(any(gap["doze_bridge"] for gap in source["gaps"]))

    def test_legacy_doze_bridge_requires_displacement_and_plausible_same_session_fixes(self):
        session_id = uuid4()
        point_model = apps.get_model("lunch", "LocationDiaryPoint")
        before = point_model.objects.create(
            account=self.account, point_id=uuid4(), session_id=session_id, missed=False,
            recorded_at=datetime.fromisoformat("2026-03-29T08:00:00+00:00"),
            latitude=49, longitude=9, accuracy=10,
        )
        after = point_model.objects.create(
            account=self.account, point_id=uuid4(), session_id=session_id, missed=False,
            recorded_at=datetime.fromisoformat("2026-03-29T08:12:00+00:00"),
            latitude=49.0016, longitude=9, accuracy=10,
        )
        self.rest("2026-03-29T08:01:00+00:00", "2026-03-29T08:11:00+00:00",
                  sensor="doze", reason="awake", session_id=session_id)

        cases = [
            ("plausible movement", 49.0016, 10, session_id, True),
            ("parked with GPS drift", 49.0004, 10, session_id, False),
            ("displacement just below 150 metres", 49.00134, 10, session_id, False),
            ("overlapping fix uncertainties", 49.0016, 95, session_id, False),
            ("implausible speed", 51, 10, session_id, False),
            ("different recording", 49.0016, 10, uuid4(), False),
        ]
        for label, latitude, accuracy, after_session, expected_bridge in cases:
            with self.subTest(case=label):
                point_model.objects.filter(pk=before.pk).update(accuracy=accuracy)
                point_model.objects.filter(pk=after.pk).update(
                    latitude=latitude, accuracy=accuracy, session_id=after_session,
                )
                geometry, _, source = diary_map(self.owner, DAY)
                self.assertEqual(geometry, [[[49, 9]], [[latitude, 9]]])
                gap, = source["gaps"]
                self.assertIs(gap["doze_bridge"], expected_bridge)
                self.assertIs(gap["connected"], expected_bridge)

        self.rest("2026-03-29T08:04:00+00:00", "2026-03-29T08:06:00+00:00",
                  session_id=session_id)
        point_model.objects.filter(pk=before.pk).update(accuracy=before.accuracy)
        point_model.objects.filter(pk=after.pk).update(
            latitude=after.latitude, accuracy=after.accuracy, session_id=after.session_id,
        )
        _, _, source = diary_map(self.owner, DAY)
        gap, = source["gaps"]
        self.assertFalse(gap["doze_bridge"])
        self.assertFalse(gap["connected"])

    def test_day_with_only_a_rest_is_available_by_default(self):
        self.rest("2026-03-29T21:40:00+00:00", "2026-03-29T22:00:00+00:00", reason="stop")
        self.rest("2026-03-30T10:00:00+00:00", "2026-03-30T12:00:00+00:00", account=self.other)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        response = self.client.get(reverse("timeline:overview"))
        self.assertEqual(response.context["day"], DAY)
        self.assertEqual(response.context["map_segments"], [])
        self.assertContains(response, 'id="ruhephasen"')
        self.assertContains(response, "Aufzeichnung beendet")

    def test_wifi_pois_show_each_visit_without_needing_track_points(self):
        poi_id = uuid4()
        self.rest(
            "2026-03-29T08:00:00+00:00", "2026-03-29T08:20:00+00:00", sensor="wifi",
            place="Rathaus <West>", poi_id=poi_id, poi_lat=49, poi_lon=9, poi_radius=25,
            poi_area="Saal <Nord>",
        )
        self.rest(
            "2026-03-29T09:00:00+00:00", "2026-03-29T09:20:00+00:00", sensor="wifi",
            place="Rathaus <West>", poi_id=poi_id,
        )
        self.rest(
            "2026-03-29T10:00:00+00:00", "2026-03-29T10:20:00+00:00", sensor="wifi",
            account=self.other, place="Anderes Rathaus", poi_id=poi_id, poi_lat=50, poi_lon=10,
            poi_radius=25,
        )
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual(response.context["map_segments"], [])
        self.assertEqual(len(response.context["rest_phases"]), 2)
        visit, = response.context["wifi_visits"]
        self.assertEqual(visit["point"], [49, 9])
        self.assertEqual(visit["area"], "Saal <Nord>")
        self.assertContains(response, 'id="timeline-map"')
        self.assertContains(response, 'id="timeline-wifi-visits"')
        visits = [event for event in response.context["events"] if event["detail"] == "WLAN-Aufenthalt"]
        self.assertEqual([event["title"] for event in visits], ["Rathaus <West>"] * 2)
        self.assertContains(response, "<strong>Rathaus &lt;West&gt;</strong>", count=2)
        self.assertContains(response, "Saal &lt;Nord&gt;")
        self.assertNotContains(response, "Anderes Rathaus")
        self.assertNotContains(response, "<West>")

    def test_ongoing_wifi_stay_shows_next_day_from_midnight_without_gps(self):
        self.rest(
            "2026-03-28T22:30:00+00:00", "2026-03-29T04:30:00+00:00",
            sensor="wifi", reason="ongoing", place="Zuhause",
            poi_id=uuid4(), poi_lat=49, poi_lon=9, poi_radius=25,
        )
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertEqual(response.context["map_segments"], [])
        visit, = response.context["wifi_visits"]
        self.assertEqual(visit["point"], [49, 9])
        self.assertEqual(visit["start"].split()[0], "00:00:00")
        self.assertEqual(visit["end"].split()[0], "06:30:00")
        self.assertContains(response, "WLAN-Aufenthalt bis zum letzten Abgleich bestätigt")

    def test_wifi_stay_has_a_map_link_to_the_departure_fix_and_no_interpolated_route(self):
        session = uuid4()
        point_model = apps.get_model("lunch", "LocationDiaryPoint")
        arrival = point_model.objects.create(
            account=self.account, point_id=uuid4(), session_id=session, missed=False,
            recorded_at=datetime.fromisoformat("2026-03-29T08:00:00+00:00"),
            latitude=49, longitude=9, accuracy=10,
        )
        departure = point_model.objects.create(
            account=self.account, point_id=uuid4(), session_id=session, missed=False,
            recorded_at=datetime.fromisoformat("2026-03-29T08:20:30+00:00"),
            latitude=49.01, longitude=9, accuracy=5,
        )
        self.rest(
            "2026-03-29T08:00:01+00:00", "2026-03-29T08:20:00+00:00",
            sensor="wifi", reason="disconnected", place="Ferienwohnung",
            session_id=session, before_id=arrival.point_id, after_id=departure.point_id,
        )
        self.rest(
            "2026-03-29T08:03:00+00:00", "2026-03-29T08:15:00+00:00",
            sensor="doze", reason="awake", session_id=session,
        )
        geometry, _, source = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [[[49, 9]], [[49.01, 9]]])
        self.assertTrue(source["gaps"][0]["wifi"])
        self.assertFalse(source["gaps"][0]["connected"])
        self.assertFalse(source["gaps"][0]["doze_bridge"])
        self.assertEqual(source["points"][1][0]["departure"], str(departure.point_id))
        phase, doze = day_rests(self.owner, DAY)
        self.assertTrue(doze["doze"])
        self.assertEqual(doze["duration"], "00:12:00")
        self.assertEqual(doze["skipped"], 0)
        self.assertEqual(phase["departure_time"], departure.recorded_at)
        self.assertEqual(phase["departure_id"], departure.point_id)
        self.client.force_login(self.owner)
        browser_session = self.client.session
        browser_session["account_epoch"] = self.account.epoch
        browser_session.save()
        response = self.client.get(reverse("timeline:overview"))
        self.assertContains(response, "Ferienwohnung")
        self.assertContains(response, "WLAN erreicht")
        self.assertContains(response, "WLAN verlassen")
        self.assertContains(response, f'data-wifi-departure="{departure.point_id}"')
        self.assertContains(response, "Android Doze")
        self.assertContains(response, "Android hat Doze beendet")
        response = self.client.get(reverse("timeline:measurements"), {"tag": DAY.isoformat()})
        self.assertContains(response, "?tag=2026-03-29#ruhephasen")

    def test_doze_skipped_estimate_only_counts_time_outside_overlapping_phases(self):
        session = uuid4()
        self.rest("2026-03-29T08:02:00+00:00", "2026-03-29T08:32:00+00:00",
                  sensor="doze", reason="awake", session_id=session)
        self.rest("2026-03-29T08:07:00+00:00", "2026-03-29T08:18:00+00:00",
                  sensor="wifi", reason="stop", session_id=session)
        self.rest("2026-03-29T08:21:00+00:00", "2026-03-29T08:27:00+00:00", session_id=session)
        # Another recording cannot account for this device's skipped measurements.
        self.rest("2026-03-29T08:00:00+00:00", "2026-03-29T08:34:00+00:00")
        doze, = (phase for phase in day_rests(self.owner, DAY) if phase["doze"])
        self.assertEqual(doze["duration"], "00:30:00")
        self.assertEqual(doze["skipped"], 1)

    def test_light_doze_is_informational_and_deep_doze_breaks_the_route(self):
        session_id = uuid4()
        for minute, latitude in [(0, 49), (12, 49.01)]:
            apps.get_model("lunch", "LocationDiaryPoint").objects.create(
                account=self.account, point_id=uuid4(), session_id=session_id, missed=False,
                recorded_at=datetime.fromisoformat(f"2026-03-29T08:{minute:02}:00+00:00"),
                latitude=latitude, longitude=9, accuracy=10,
            )
        _, fingerprint = _snapshot(self.owner, DAY, False)
        self.rest("2026-03-29T08:01:00+00:00", "2026-03-29T08:11:00+00:00",
                  sensor="light_doze", reason="transition", session_id=session_id)
        geometry, _, source = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [[[49, 9], [49.01, 9]]])
        self.assertEqual(source["gaps"], [])
        self.assertEqual(_snapshot(self.owner, DAY, False)[1], fingerprint)
        light, = day_rests(self.owner, DAY)
        self.assertTrue(light["light_doze"])
        self.assertIsNone(light["skipped"])

        self.client.force_login(self.owner)
        browser_session = self.client.session
        browser_session["account_epoch"] = self.account.epoch
        browser_session.save()
        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertContains(response, "Android Doze (leicht)")
        self.assertContains(response, "Android hat die Doze-Stufe gewechselt")
        self.assertNotContains(response, "Ausgelassene Messungen")
        self.assertNotContains(response, "timeline-rest-chart")

        self.rest("2026-03-29T08:11:00+00:00", "2026-03-29T08:22:00+00:00",
                  sensor="deep_doze", reason="awake", session_id=session_id)
        geometry, _, source = diary_map(self.owner, DAY)
        self.assertEqual(geometry, [[[49, 9]], [[49.01, 9]]])
        self.assertTrue(source["gaps"][0]["rest"])
        self.assertTrue(source["gaps"][0]["connected"])
        self.assertTrue(source["gaps"][0]["doze_bridge"])
        self.assertNotEqual(_snapshot(self.owner, DAY, False)[1], fingerprint)
        light, deep = day_rests(self.owner, DAY)
        self.assertIsNone(light["skipped"])
        self.assertEqual(deep["skipped"], 2)
        response = self.client.get(reverse("timeline:overview"), {"tag": DAY.isoformat()})
        self.assertContains(response, "Android Doze (tief)")
        self.assertContains(response, "Ausgelassene Messungen", count=1)
        self.assertContains(response, "data-offset=", count=1)
