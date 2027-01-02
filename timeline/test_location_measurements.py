from datetime import date, datetime, timedelta, timezone
from unittest import skipUnless
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.tests.profiles import full_account


DAY = date(2026, 3, 29)
START = datetime(2026, 3, 28, 23, tzinfo=timezone.utc)
END = datetime(2026, 3, 29, 22, tzinfo=timezone.utc)


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
class LocationMeasurementDayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.user = users.create_user(username="measurement-owner")
        cls.account = full_account(user=cls.user)
        cls.other = full_account(user=users.create_user(username="other-measurement-owner"))

    def setUp(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.url = reverse("timeline:measurements")

    def measurement(self, recorded_at, **fields):
        defaults = {
            "account": self.account, "measurement_id": uuid4(), "session_id": uuid4(),
            "recorded_at": recorded_at, "duration_ms": 1500, "mode": "periodic",
            "result": "fix", "interval_s": 300, "target_m": 20,
        }
        return apps.get_model("lunch", "LocationMeasurement").objects.create(**(defaults | fields))

    def power_event(self, recorded_at, kind, **fields):
        defaults = {
            "account": self.account, "event_id": uuid4(), "session_id": uuid4(),
            "recorded_at": recorded_at, "kind": kind, "elapsed_ms": 60000,
            "deep_idle": False, "interactive": False, "locked": True,
            "power_save": False, "home_test": False,
        }
        return apps.get_model("lunch", "PowerEvent").objects.create(**(defaults | fields))

    def test_selected_day_partitions_modes_at_local_midnight_and_scopes_owner(self):
        self.measurement(START - timedelta(seconds=1), battery=100)
        self.measurement(START, battery=90, plugged=False)
        self.measurement(START + timedelta(seconds=1), duration_ms=3500, result="timeout")
        for minutes, result in enumerate(("first_fix", "fix", "cancelled"), start=1):
            self.measurement(START + timedelta(minutes=minutes), mode="live", result=result)
        self.measurement(END - timedelta(seconds=1), battery=0, plugged=True, mode="live")
        self.measurement(END, battery=70)
        self.measurement(START, account=self.other, battery=88, result="timeout")

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        data = response.context["measurements"]
        summary = data["summary"]
        self.assertEqual(len(data["page"]), 6)
        self.assertEqual(summary["periodic_count"], 2)
        self.assertEqual(summary["periodic_average_s"], 2.5)
        self.assertEqual(summary["periodic_timeouts"], 1)
        self.assertEqual(summary["live_count"], 4)
        self.assertEqual(summary["live_first_fixes"], 1)
        self.assertEqual(summary["live_fix_intervals"], 2)
        self.assertEqual(summary["live_ends"], 1)
        self.assertEqual(summary["first_battery"], 90)
        self.assertEqual(summary["last_battery"], 0)
        self.assertEqual(summary["plugged_count"], 1)
        self.assertEqual(summary["unplugged_count"], 1)
        self.assertContains(response, f'href="{reverse("timeline:overview")}?tag={DAY.isoformat()}"')
        self.assertContains(response, "Zeit bis zum ersten Fix")
        self.assertContains(response, "Seit letzter Live-Messung")
        self.assertContains(response, "Restzeit bis zum Ende")
        self.assertNotContains(response, "88 %")

    def test_timeout_breakdown_uses_saved_points_and_their_reported_accuracy(self):
        self.measurement(START, result="timeout", point_id=uuid4(), accuracy=24)
        self.measurement(START, result="timeout", point_id=uuid4(), accuracy=40)
        self.measurement(START, result="timeout")
        self.measurement(START, result="fix", point_id=uuid4(), accuracy=10)
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        summary = response.context["measurements"]["summary"]
        self.assertEqual(summary["periodic_timeouts_with_point"], 2)
        self.assertEqual(summary["periodic_timeouts_without_point"], 1)
        self.assertEqual(summary["periodic_timeout_accuracy"], 32)
        self.assertContains(response, "Zeitlimit · Punkt gespeichert", count=2)
        self.assertContains(response, "Zeitlimit · ohne Position", count=1)

    def test_day_overview_never_reads_measurements_or_power_events(self):
        self.measurement(START)
        self.power_event(START, "start")
        overview_url = reverse("timeline:overview")
        for params in ({}, {"tag": DAY.isoformat()}):
            with self.subTest(params=params), CaptureQueriesContext(connection) as queries:
                response = self.client.get(overview_url, params)
                self.assertEqual(response.status_code, 200)
                day = response.context["day"].isoformat()
                self.assertContains(response, f'href="{self.url}?tag={day}"')
                self.assertNotContains(response, 'id="messungen"')
                self.assertFalse(any("lunch_locationmeasurement" in query["sql"] for query in queries))
                self.assertFalse(any("lunch_powerevent" in query["sql"] for query in queries))

    def test_measurement_only_days_remain_accessible_and_empty_day_is_explained(self):
        self.measurement(END)
        response = self.client.get(self.url, {"tag": "2026-03-30"})
        self.assertContains(response, 'id="messungen"')
        self.assertContains(response, "Für diesen Tag wurden keine Akkustände")

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Für diesen Tag liegen keine Messdaten")
        self.assertNotContains(response, "Android-Diagnoseprotokoll")

    def test_power_events_are_chronological_for_owner_and_local_day_without_measurements(self):
        last = self.power_event(
            END - timedelta(seconds=1), "deep_changed", light_idle=False, deep_idle=True,
            power_save=True, plugged=False, home_test=True, battery=0,
        )
        first = self.power_event(START, "screen_off")
        self.power_event(START - timedelta(milliseconds=1), "screen_on")
        self.power_event(END, "user_present")
        self.power_event(START, "motion", account=self.other)

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertEqual(response.context["measurements"]["power_events"], [first, last])
        self.assertContains(response, '<details class="timeline-power-log">')
        self.assertContains(response, "Android-Diagnoseprotokoll (2)")
        self.assertContains(response, "Für diesen Tag liegen keine Standortmessungen vor.")
        self.assertContains(response, 'datetime="2026-03-29T00:00:00+01:00"')
        self.assertContains(response, 'datetime="2026-03-29T23:59:59+02:00"')
        self.assertContains(response, "Bildschirm ausgeschaltet")
        self.assertContains(response, "Tiefer Doze geändert")
        self.assertContains(response, "Doze leicht unbekannt")
        self.assertContains(response, "Stromanschluss unbekannt")
        self.assertContains(response, "Doze tief an")
        self.assertContains(response, "Energiesparmodus an")
        self.assertContains(response, "Doze-Test im Heimnetz aktiv")
        self.assertContains(response, "Akku 0 %")
        self.assertNotContains(response, str(first.event_id))
        self.assertNotContains(response, str(first.session_id))

    def test_invalid_or_missing_day_returns_not_found_without_reading_measurements(self):
        for params in ({}, {"tag": "9999-12-31"}, {"tag": "broken"}):
            with self.subTest(params=params), CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(self.url, params).status_code, 404)
                self.assertFalse(any("lunch_locationmeasurement" in query["sql"] for query in queries))

    def test_activity_transitions_show_estimated_time_and_receipt_delay(self):
        self.power_event(START + timedelta(seconds=3), "vehicle_enter", activity_elapsed_ms=55_500)
        self.power_event(START + timedelta(seconds=5), "walk_exit", activity_elapsed_ms=60_000)
        self.power_event(START + timedelta(seconds=6), "screen_off")
        self.measurement(
            START + timedelta(seconds=7), planned_at=START, started_at=START,
            idle_mode="active", trigger="activity", missed_intervals=0,
        )

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Fahrt begonnen")
        self.assertContains(response, "Gehen beendet")
        self.assertContains(response, 'datetime="2026-03-29T00:00:03+01:00"')
        self.assertContains(response, 'datetime="2026-03-28T23:59:58.500000+01:00"')
        self.assertContains(response, "Empfangsverzögerung 4,500 s")
        self.assertContains(response, "Empfangsverzögerung 0 s")
        self.assertContains(response, "Übergang ca.", count=2)
        self.assertContains(response, "Android-Aktivität erkannt")

    def test_activity_samples_show_estimated_time_delay_and_sorted_confidences(self):
        self.power_event(
            START + timedelta(seconds=3), "activity_sample", activity_elapsed_ms=55_500,
            confidences={"still": 0, "walk": 82, "vehicle": 10}, deep_idle=True, app_version="0.6.4",
        )
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Aktivitätseinschätzung")
        self.assertContains(response, "Erkennung ca.")
        self.assertContains(response, 'datetime="2026-03-28T23:59:58.500000+01:00"')
        self.assertContains(response, "Empfangsverzögerung 4,500 s")
        self.assertContains(response, "Doze tief an")
        self.assertContains(response, "APK 0.6.4")
        rendered = response.content.decode()
        self.assertLess(rendered.index("Gehen 82 von 100"), rendered.index("Im Fahrzeug 10 von 100"))
        self.assertLess(rendered.index("Im Fahrzeug 10 von 100"), rendered.index("Stillstand 0 von 100"))

    def test_car_trigger_labels_and_target_accuracy_are_visible(self):
        triggers = {
            "car_start": "Fahrtbeginn erkannt",
            "car_end": "Fahrtende erkannt",
            "bt_start": "Bluetooth-Verbindung zum Auto hergestellt",
            "bt_end": "Bluetooth-Verbindung zum Auto getrennt",
        }
        for trigger in triggers:
            self.measurement(
                START + timedelta(seconds=2), planned_at=START, started_at=START,
                idle_mode="active", trigger=trigger, missed_intervals=0, target_m=5,
            )

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        for label in triggers.values():
            self.assertContains(response, f"<dt>Auslöser</dt><dd>{label}</dd>", count=1)
        self.assertContains(response, "<dt>Zielgenauigkeit</dt><dd>5 m</dd>", count=4)

    def test_movement_diagnostics_show_reason_and_service_restart(self):
        self.power_event(START, "activity_deep", deep_idle=True)
        self.power_event(START + timedelta(seconds=1), "service_recovered")
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Bewegungsmessung in tiefem Doze übersprungen")
        self.assertContains(response, "Aufzeichnungsdienst wieder gestartet")
        self.assertContains(response, "Doze tief an")
        self.assertNotContains(response, "Empfangsverzögerung")
        self.assertNotContains(response, "Unbekanntes Ereignis")

    def test_deep_drive_diagnostics_show_requests_and_measurement_outcomes(self):
        self.power_event(START, "drive_request", deep_idle=True)
        self.measurement(
            START + timedelta(seconds=2), planned_at=START, started_at=START,
            idle_mode="deep", trigger="deep_drive", missed_intervals=0,
            result="fix", point_id=uuid4(), accuracy=8, interval_s=45,
        )
        second_due = START + timedelta(seconds=45)
        self.measurement(
            second_due + timedelta(seconds=40), planned_at=second_due, started_at=second_due,
            idle_mode="deep", trigger="deep_drive", missed_intervals=0, result="timeout", interval_s=45,
        )
        third_due = second_due + timedelta(seconds=45)
        self.measurement(
            third_due + timedelta(seconds=2), planned_at=third_due, started_at=third_due,
            idle_mode="deep", end_idle_mode="deep", trigger="deep_drive",
            missed_intervals=0, result="cancelled", interval_s=45,
        )
        self.power_event(third_due + timedelta(seconds=2), "drive_release", deep_idle=True)
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Standortabfrage für Autofahrt in tiefem Doze gestartet")
        self.assertContains(response, "Standortabfrage für Autofahrt in tiefem Doze beendet")
        self.assertContains(response, "<dt>Auslöser</dt><dd>Autofahrt in tiefem Doze</dd>", count=3)
        self.assertContains(response, "Periodisch · Fix")
        self.assertContains(response, "Periodisch · Zeitlimit · ohne Position")
        self.assertContains(response, "Periodisch · Abgebrochen")
        self.assertNotContains(response, "Abbruch durch tiefen Android-Doze")

    def test_wifi_diagnostics_show_reasons_in_chronological_order(self):
        events = [
            ("wifi_grace", "WLAN-Verbindung unterbrochen, 15 Sekunden Wartezeit gestartet"),
            ("wifi_rejoined", "Mit demselben WLAN wieder verbunden"),
            ("wifi_expired", "WLAN nach 15 Sekunden weiterhin getrennt"),
            ("wifi_switch", "Mit einem anderen WLAN verbunden"),
            ("wifi_vehicle", "WLAN-Wartezeit wegen erkannter Fahrt übersprungen"),
        ]
        for seconds, (kind, _) in enumerate(events):
            self.power_event(START + timedelta(seconds=seconds), kind)

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Android-Diagnoseprotokoll (5)")
        rendered = response.content.decode()
        label_positions = [rendered.index(label) for _, label in events]
        self.assertEqual(label_positions, sorted(label_positions))

    def test_wifi_identity_diagnostics_show_kind_tag_and_configuration_status(self):
        self.power_event(START, "wifi_snapshot")
        self.power_event(
            START + timedelta(seconds=1), "wifi_identified", wifi_tag="0123456789abcdef", wifi_known=True,
        )
        self.power_event(
            START + timedelta(seconds=2), "wifi_lost", wifi_tag="0123456789abcdef", wifi_known=True,
        )
        self.power_event(
            START + timedelta(seconds=3), "wifi_connected", wifi_tag="fedcba9876543210", wifi_known=False,
        )
        self.power_event(START + timedelta(seconds=4), "wifi_switch")
        self.power_event(START + timedelta(seconds=5), "screen_off")
        self.power_event(START, "wifi_connected", account=self.other, wifi_tag="1111111111111111", wifi_known=True)

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "WLAN beim Start bereits verbunden")
        self.assertContains(response, "WLAN-Name nachträglich lesbar")
        self.assertContains(response, "WLAN-Verbindung verloren")
        self.assertContains(response, "WLAN verbunden")
        self.assertContains(response, "WLAN-Name nicht lesbar", count=1)
        self.assertContains(response, "WLAN-Name konfiguriert", count=2)
        self.assertContains(response, "WLAN-Name nicht konfiguriert", count=1)
        self.assertContains(response, "WLAN-Kennung <code>0123456789abcdef</code>", count=2)
        self.assertContains(response, "WLAN-Kennung <code>fedcba9876543210</code>", count=1)
        self.assertNotContains(response, "1111111111111111")

    def test_bluetooth_diagnostics_show_tag_and_type_in_chronological_order(self):
        tag = "0123456789abcdef"
        self.power_event(START, "bt_connected", bt_tag=tag, bt_type="car_audio")
        self.power_event(START + timedelta(seconds=1), "bt_disconnected", bt_tag=tag)
        self.power_event(START, "bt_connected", account=self.other, bt_tag="1111111111111111", bt_type="headset")

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "Android-Diagnoseprotokoll (2)")
        self.assertContains(response, "Bluetooth-Kennung <code>0123456789abcdef</code>", count=2)
        self.assertContains(response, "Gerätetyp Auto-Audio", count=1)
        self.assertNotContains(response, "1111111111111111")
        rendered = response.content.decode()
        self.assertLess(
            rendered.index("Bluetooth-Gerät verbunden"), rendered.index("Bluetooth-Verbindung getrennt"),
        )

    def test_measurements_and_power_events_show_version_when_known(self):
        self.measurement(START)
        self.measurement(START + timedelta(seconds=1), app_version="0.6.3")
        self.power_event(START, "screen_off")
        self.power_event(START + timedelta(seconds=1), "screen_on", app_version="0.6.2")

        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "<dt>APK-Version</dt><dd>0.6.3</dd>", count=1)
        self.assertContains(response, "APK 0.6.2", count=1)

    def test_pagination_keeps_the_date_and_summary_covers_the_entire_day(self):
        for index in range(51):
            self.measurement(START + timedelta(seconds=index))
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertEqual(len(response.context["measurements"]["page"]), 50)
        self.assertContains(response, "?tag=2026-03-29&amp;messseite=2#messungen")

        response = self.client.get(self.url, {"tag": DAY.isoformat(), "messseite": 2})
        data = response.context["measurements"]
        self.assertEqual(len(data["page"]), 1)
        self.assertEqual(data["summary"]["periodic_count"], 51)

    def test_periodic_diagnostics_distinguish_delay_from_measurement_duration(self):
        planned = START - timedelta(minutes=5)
        started = START + timedelta(milliseconds=125)
        self.measurement(
            START + timedelta(seconds=2), planned_at=planned, started_at=started,
            idle_mode="light", end_idle_mode="deep", trigger="interval",
            missed_intervals=1, result="cancelled",
        )
        self.measurement(START + timedelta(seconds=3))
        self.measurement(START + timedelta(seconds=4), mode="live", result="fix")
        response = self.client.get(self.url, {"tag": DAY.isoformat()})

        self.assertContains(response, 'datetime="2026-03-28T23:55:00+01:00"')
        self.assertContains(response, 'datetime="2026-03-29T00:00:00.125000+01:00"')
        self.assertContains(response, "<dt>Startverzögerung</dt><dd>300,125 s</dd>", count=1)
        self.assertContains(response, "<dt>Messdauer</dt><dd>1,500 s</dd>", count=2)
        self.assertContains(response, "Android Doze (leicht) → Android Doze (tief)")
        self.assertContains(response, "Abbruch durch tiefen Android-Doze")
        self.assertContains(response, "Reguläres Intervall", count=1)
        self.assertContains(response, "<dt>Verpasste Intervalle</dt><dd>1</dd>", count=1)

    def test_periodic_diagnostics_show_zero_delay_and_unknown_idle_mode(self):
        self.measurement(
            START + timedelta(seconds=2), planned_at=START, started_at=START,
            idle_mode="unknown", trigger="wifi_exit", missed_intervals=0,
        )
        response = self.client.get(self.url, {"tag": DAY.isoformat()})
        self.assertContains(response, "<dt>Startverzögerung</dt><dd>0 s</dd>")
        self.assertContains(response, "<dt>Gerätezustand beim Start</dt><dd>Unbekannt</dd>")
        self.assertContains(response, "WLAN verlassen")
        self.assertContains(response, "<dt>Verpasste Intervalle</dt><dd>0</dd>")
