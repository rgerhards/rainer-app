import base64
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Account
from core.tests.profiles import full_account

from .models import (
    DeparturePreferences, Dish, LocationDiaryPoint, LocationMeasurement, LocationRest, LunchEntry,
    MobileDevice, MobileWrite, PowerEvent,
)


TODAY = date(2026, 12, 12)


def image_bytes():
    image = BytesIO()
    Image.new("RGBA", (16, 8), (230, 120, 10, 128)).save(image, format="PNG")
    return image.getvalue()


class MobileLunchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = full_account(user=create(username="owner"))
        cls.other = full_account(user=create(username="other"))
        cls.emergency = full_account(user=create(username="emergency"), emergency=True)

    def setUp(self):
        localdate = patch("lunch.mobile.timezone.localdate", return_value=TODAY)
        localdate.start()
        self.addCleanup(localdate.stop)
        self.browser = self._sign_in(self.owner)
        self.api = Client(enforce_csrf_checks=True)

    def _sign_in(self, account):
        browser = Client()
        browser.force_login(account.user)
        session = browser.session
        session["account_epoch"] = account.epoch
        session.save()
        return browser

    def _code(self, browser=None):
        response = (browser or self.browser).post(reverse("lunch:mobile_manage"), secure=True)
        self.assertContains(response, "Neuen Kopplungscode erstellen")
        self.assertContains(response, f'<code>{response.context["pairing_code"]}</code>', html=True)
        self.assertIn("no-store", response.headers["Cache-Control"])
        return response.context["pairing_code"]

    def _post(self, endpoint, payload, token=""):
        return self.api.post(
            reverse(f"lunch:mobile_{endpoint}"), payload, content_type="application/json",
            headers={"Authorization": f"Bearer {token}"} if token else {}, secure=True,
        )

    def _pair(self, browser=None):
        code = self._code(browser)
        response = self._post("pair", {"code": code.lower().replace("-", "")})
        self.assertEqual(response.status_code, 200)
        return response.json()["token"]

    def _data(self, token):
        return self.api.get(
            reverse("lunch:mobile_data"), headers={"Authorization": f"Bearer {token}"}, secure=True,
        )

    def _save_payload(self, **overrides):
        return {
            "date": TODAY.isoformat(),
            "meal": "Suppe",
            "comment": "Heiß serviert",
            "photo": "",
            "version": "",
            "request_id": str(uuid4()),
            **overrides,
        }

    def _companion_get(self, endpoint, token):
        return self.api.get(reverse("lunch:mobile_" + endpoint),
                            headers={"Authorization": f"Bearer {token}"}, secure=True)

    def test_mobile_profile_syncs_current_departure_settings_for_timeline_account(self):
        token = self._pair()
        other_token = self._pair(self._sign_in(self.other))
        defaults = {"enabled": True, "duration_minutes": 5, "interval_seconds": 60}
        self.assertEqual(self._companion_get("modules", token).json()["departure_settings"], defaults)
        self.assertFalse(DeparturePreferences.objects.filter(user=self.owner.user).exists())

        DeparturePreferences.objects.create(
            user=self.owner.user, enabled=False, duration_minutes=12, interval_seconds=45,
        )
        self.assertEqual(
            self._companion_get("modules", token).json()["departure_settings"],
            {"enabled": False, "duration_minutes": 12, "interval_seconds": 45},
        )
        self.assertEqual(self._companion_get("modules", other_token).json()["departure_settings"], defaults)

        Account.objects.filter(pk=self.owner.pk).update(
            module_keys=[key for key in self.owner.module_keys if key != "timeline"],
        )
        profile = self._companion_get("modules", token).json()
        self.assertNotIn("timeline", profile["modules"])
        self.assertNotIn("departure_settings", profile)

    def test_mobile_companion_scoped_data_and_cards(self):
        from timeline.ev_models import DrivePlan
        from .models import ChargingPreferences
        token = self._pair()
        other = self._pair(self._sign_in(self.other))
        for key in ("trips", "drive", "today"):
            self.assertEqual(self._companion_get(key, "invalid").status_code, 401)
        DrivePlan.objects.create(owner=self.owner, payload={"stops": [
            {"operator": "EWE Go GmbH"}, {"operator": "IONITY GmbH"},
            {"operator": "IONITY GmbH", "name": "West, Ort"}, {"operator": "Test"},
        ], "route": [], "alternatives": [{"name": "Via Testort", "slot": 2, "route": [[49, 7], [49, 8]],
                                          "stops": [{"operator": "IONITY GmbH", "name": "West, Ort"}]}]})
        ChargingPreferences.objects.create(account=self.owner, networks=["IONITY"], cards=[
            {"name": "EWE Go", "yes": ["IONITY @ West, Ort"], "no": ["Test"], "preferred": False},
        ])
        self.assertEqual(self._companion_get("drive", other).json(), {"route": [], "stops": []})
        drive = self._companion_get("drive", token)
        self.assertIn("no-store", drive.headers["Cache-Control"])
        stops = drive.json()["stops"]
        self.assertTrue(stops[0]["ewe_go"])
        self.assertTrue(stops[1]["preferred"])
        self.assertEqual(stops[1]["unknown_cards"], ["EWE Go"])
        self.assertTrue(stops[2]["ewe_go"])
        self.assertEqual(stops[3]["excluded_cards"], ["EWE Go"])
        alternative = drive.json()["alternatives"][0]
        self.assertEqual(alternative["route"], [[49, 7], [49, 8]])
        self.assertEqual(alternative["slot"], 2)
        self.assertTrue(alternative["stops"][0]["ewe_go"])
        now = datetime.combine(TODAY, datetime.min.time(), tzinfo=UTC)
        point = self._diary_point(time=int(now.timestamp()*1000))
        self.assertEqual(self._post("diary", {"diary": [point]}, token).status_code, 200)
        self.assertEqual(self._companion_get("today", token).json()["points"][0]["id"], point["id"])
        self.assertEqual(self._companion_get("today", other).json()["points"], [])

    def test_ewe_confirmation_belongs_to_current_plan_and_account(self):
        from timeline.ev_models import DrivePlan
        url = reverse("lunch:card_confirm")
        plan = {"created_at": "test-version", "stops": [{"operator": "Test", "name": "West, Ort"}]}
        DrivePlan.objects.create(owner=self.owner, payload=plan)
        payload = {"choice": "yes", "index": "0", "created": "test-version"}
        self.assertEqual(self._sign_in(self.other).post(url, payload, secure=True).status_code, 409)
        self.assertEqual(self.browser.post(url, {**payload, "created": "old"}, secure=True).status_code, 409)
        self.assertEqual(self.browser.post(url, {**payload, "index": "-1"}, secure=True).status_code, 409)
        token = self._pair()
        for choice, key in [("yes", "cards"), ("no", "excluded_cards"), ("", "unknown_cards")]:
            result = self.browser.post(url, {**payload, "choice": choice}, secure=True)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()[key], ["EWE Go"])
            stop = self._companion_get("drive", token).json()["stops"][0]
            self.assertEqual(stop["ewe_go"], choice == "yes")

    def test_mobile_travel_notes_idempotency_and_scope(self):
        token = self._pair()
        other = self._pair(self._sign_in(self.other))
        trip = {"title": "Küstenfahrt", "start": "2026-03-10", "end": "2026-03-12",
                "request_id": str(uuid4()), "comment": "Frühling"}
        created = self._post("trips", trip, token)
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json(), self._post("trips", trip, token).json())
        note = {"id": created.json()["id"], "date": "2026-03-11", "comment": "Sonne",
                "request_id": str(uuid4())}
        self.assertEqual(self._post("trips", note, other).status_code, 400)
        self.assertEqual(self._post("trips", {**note, "date": "2026-03-22"}, token).status_code, 400)
        for _ in range(2):
            self.assertEqual(self._post("trips", note, token).status_code, 200)
        self.assertEqual(self._post("trips", {**note, "comment": "Geändert"}, token).status_code, 409)
        self.assertEqual(self._companion_get("trips", other).json()["trips"], [])
        result = self._companion_get("trips", token).json()["trips"]
        self.assertEqual(len(result), 1)
        self.assertEqual(len(result[0]["comments"]), 2)

    def _diary_point(self, **overrides):
        return {
            "id": str(uuid4()),
            "time": 1_767_225_600_123,
            "lat": 49.757,
            "lon": 6.642,
            "accuracy": 14.5,
            **overrides,
        }

    def _measurement(self, **overrides):
        return {
            "id": str(uuid4()),
            "session": str(uuid4()),
            "time": 1_767_225_600_123,
            "duration_ms": 5_000,
            "battery": 99,
            "plugged": False,
            "mode": "periodic",
            "result": "fix",
            "point": str(uuid4()),
            "accuracy": 14.5,
            "interval_s": 120,
            "target_m": 20,
            **overrides,
        }

    def _timed_measurement(self, **overrides):
        measurement = self._measurement()
        return {
            **measurement,
            "planned_at": measurement["time"] - 125_000,
            "started_at": measurement["time"] - measurement["duration_ms"],
            "idle_mode": "light",
            "end_idle_mode": "deep",
            "trigger": "resume",
            "missed_intervals": 1,
            **overrides,
        }

    def _rest(self, **overrides):
        return {
            "id": str(uuid4()),
            "session": str(uuid4()),
            "start": 1_767_225_600_123,
            "end": 1_767_225_720_123,
            "before": str(uuid4()),
            "after": str(uuid4()),
            "battery_start": 99,
            "battery_end": 98,
            "plugged_start": False,
            "plugged_end": True,
            "sensor": "stationary_motion",
            "reason": "motion",
            "interval_s": 120,
            **overrides,
        }

    def _power_event(self, **overrides):
        return {
            "id": str(uuid4()),
            "session": str(uuid4()),
            "time": 1_767_225_600_123,
            "kind": "screen_off",
            "elapsed_ms": 125_000,
            "light_idle": False,
            "deep_idle": False,
            "interactive": False,
            "locked": True,
            "power_save": True,
            "battery": 99,
            "plugged": False,
            "home_test": True,
            **overrides,
        }

    def test_location_telemetry_accepts_version_and_legacy_rows_in_same_batch(self):
        token = self._pair()
        endpoints = (
            ("diary", "diary", "diary_ids", self._diary_point, LocationDiaryPoint, "point_id"),
            ("measurements", "measurements", "measurement_ids", self._timed_measurement,
             LocationMeasurement, "measurement_id"),
            ("rests", "rests", "rest_ids", self._rest, LocationRest, "rest_id"),
            ("diagnostics", "events", "event_ids", self._power_event, PowerEvent, "event_id"),
        )
        for endpoint, key, ack, make, model, field in endpoints:
            with self.subTest(endpoint=endpoint):
                legacy = make()
                versioned = make(app_version="0.6.3")
                maximum = make(app_version="255.255.255")
                rows = [legacy, versioned, maximum]
                response = self._post(endpoint, {key: rows}, token)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {ack: [row["id"] for row in rows]})
                versions = dict(model.objects.values_list(field, "app_version"))
                self.assertEqual([versions[UUID(row["id"])] for row in rows], [None, "0.6.3", "255.255.255"])

        live = self._measurement(mode="live", result="first_fix", app_version="0.6.3")
        response = self._post("measurements", {"measurements": [live]}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(LocationMeasurement.objects.get(measurement_id=live["id"]).app_version, "0.6.3")

    def test_location_telemetry_rejects_malformed_version_on_every_endpoint(self):
        token = self._pair()
        endpoints = (
            ("diary", "diary", self._diary_point, LocationDiaryPoint),
            ("measurements", "measurements", self._measurement, LocationMeasurement),
            ("rests", "rests", self._rest, LocationRest),
            ("diagnostics", "events", self._power_event, PowerEvent),
        )
        invalid = (
            None, 63, True, "", "0.6", "0.6.3.0", "00.6.3", "0.06.3", "0.6.03", "256.0.0",
            "0.256.0", "0.0.256", "0.6.-3", "0.6.３", "0.6.3-beta", " 0.6.3", "0.6.3\n",
        )
        for endpoint, key, make, model in endpoints:
            for version in invalid:
                with self.subTest(endpoint=endpoint, version=version):
                    payload = {key: [make(), make(app_version=version)]}
                    self.assertEqual(self._post(endpoint, payload, token).status_code, 400)
            self.assertFalse(model.objects.exists())

    def test_diagnostics_upload_is_idempotent_per_account(self):
        token = self._pair()
        another_device = self._pair()
        another_account = self._pair(self._sign_in(self.other))
        event = self._power_event()
        expected = {"event_ids": [event["id"]]}
        response = self._post("diagnostics", {"events": [event, event]}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertIn("no-store", response.headers["Cache-Control"])

        updated = {"events": [{**event, "battery": 50}]}
        self.assertEqual(self._post("diagnostics", updated, another_device).json(), expected)
        self.assertEqual(self._post("diagnostics", updated, another_account).json(), expected)
        self.assertEqual(PowerEvent.objects.count(), 2)

        saved = PowerEvent.objects.get(account=self.owner)
        self.assertEqual(saved.event_id, UUID(event["id"]))
        self.assertEqual(saved.session_id, UUID(event["session"]))
        self.assertEqual(saved.recorded_at, datetime(2026, 1, 1, 0, 0, 0, 123000, tzinfo=UTC))
        for key in ("kind", "elapsed_ms", "light_idle", "deep_idle", "interactive",
                    "locked", "power_save", "battery", "plugged", "home_test"):
            self.assertEqual(getattr(saved, key), event[key])
        self.assertIsNone(saved.activity_elapsed_ms)
        self.assertEqual(PowerEvent.objects.get(account=self.other).battery, 50)

    def test_diagnostics_accept_full_batch_with_unavailable_telemetry(self):
        token = self._pair()
        events = [
            self._power_event(
                kind=kind, light_idle=None, plugged=None, battery=None,
                activity_elapsed_ms=120_000 if kind in PowerEvent.ACTIVITY_KINDS else None,
                **({"bt_tag": "0123456789abcdef"} if kind in PowerEvent.BLUETOOTH_KINDS else {}),
            )
            for kind in PowerEvent.Kind.values if kind != PowerEvent.Kind.ACTIVITY_SAMPLE
        ]
        events.extend(self._power_event() for _ in range(100 - len(events)))
        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertEqual(PowerEvent.objects.count(), 100)
        saved = PowerEvent.objects.get(event_id=events[0]["id"])
        self.assertIsNone(saved.light_idle)
        self.assertIsNone(saved.plugged)
        self.assertIsNone(saved.battery)
        self.assertTrue(PowerEvent.objects.filter(kind="vehicle_enter", activity_elapsed_ms=120_000).exists())

    def test_wifi_diagnostics_accept_event_kinds_without_network_identifier(self):
        token = self._pair()
        kinds = ["wifi_grace", "wifi_rejoined", "wifi_expired", "wifi_switch", "wifi_vehicle"]
        events = [self._power_event(kind=kind, app_version="0.6.4") for kind in kinds]

        payload = {"events": [*events, self._power_event(kind="wifi_switch", ssid="Example")]}
        self.assertEqual(self._post("diagnostics", payload, token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())

        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertCountEqual(PowerEvent.objects.values_list("kind", flat=True), kinds)

    def test_wifi_identity_diagnostics_accept_readable_and_unreadable_networks(self):
        token = self._pair()
        events = [
            self._power_event(kind="wifi_connected", wifi_tag="0123456789abcdef", wifi_known=True),
            self._power_event(kind="wifi_lost", wifi_tag="0123456789abcdef", wifi_known=True),
            self._power_event(kind="wifi_snapshot"),
            self._power_event(kind="wifi_identified", wifi_tag="fedcba9876543210", wifi_known=False),
        ]
        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        saved = {
            kind: (tag, known)
            for kind, tag, known in PowerEvent.objects.values_list("kind", "wifi_tag", "wifi_known")
        }
        self.assertEqual(saved, {
            event["kind"]: (event.get("wifi_tag"), event.get("wifi_known")) for event in events
        })

    def test_wifi_identity_diagnostics_reject_invalid_fields_for_entire_batch(self):
        token = self._pair()
        tag = "0123456789abcdef"
        connected = {"kind": "wifi_connected"}
        invalid_events = [
            connected | {"wifi_tag": tag},
            connected | {"wifi_known": True},
            connected | {"wifi_tag": None, "wifi_known": None},
            connected | {"wifi_tag": tag, "wifi_known": 0},
            connected | {"wifi_tag": tag, "wifi_known": "false"},
            connected | {"wifi_tag": tag, "wifi_known": None},
            connected | {"wifi_tag": tag, "wifi_known": True, "ssid": "Example"},
            connected | {"wifi_tag": tag, "wifi_known": False, "bssid": "00:00:00:00:00:00"},
            {"kind": "screen_off", "wifi_tag": tag, "wifi_known": False},
            {"kind": "wifi_switch", "wifi_tag": tag, "wifi_known": True},
        ]
        invalid_events.extend(
            connected | {"wifi_tag": value, "wifi_known": True}
            for value in (0, "", tag[:-1], tag + "0", tag.upper(), tag[:-1] + "g", tag + "\n")
        )
        for overrides in invalid_events:
            with self.subTest(overrides=overrides):
                events = [self._power_event(), self._power_event(**overrides)]
                self.assertEqual(self._post("diagnostics", {"events": events}, token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())

    def test_bluetooth_diagnostics_store_tags_and_optional_types(self):
        token = self._pair()
        tag = "0123456789abcdef"
        events = [
            self._power_event(kind="bt_connected", bt_tag=tag, bt_type=bt_type)
            for bt_type in ("car_audio", "headset", "wearable", "other", "unknown")
        ]
        events.append(self._power_event(kind="bt_disconnected", bt_tag=tag))

        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertCountEqual(
            PowerEvent.objects.values_list("kind", "bt_tag", "bt_type"),
            [(event["kind"], tag, event.get("bt_type")) for event in events],
        )

    def test_bluetooth_diagnostics_reject_invalid_fields_for_entire_batch(self):
        token = self._pair()
        tag = "0123456789abcdef"
        connected = {"kind": "bt_connected", "bt_tag": tag}
        invalid_events = [
            {"kind": "bt_connected"},
            {"kind": "bt_disconnected", "bt_type": "headset"},
            {"kind": "screen_off", "bt_tag": None},
            {"kind": "wifi_connected", "bt_type": "headset"},
            connected | {"name": "Example"},
            connected | {"address": "00:00:00:00:00:00"},
            connected | {"wifi_tag": tag, "wifi_known": True},
        ]
        invalid_events.extend(
            connected | {"bt_tag": value}
            for value in (None, 0, "", tag[:-1], tag + "0", tag.upper(), tag[:-1] + "g", tag + "\n")
        )
        invalid_events.extend(
            connected | {"bt_type": value}
            for value in (None, 0, "", "Headset", "Example")
        )
        for overrides in invalid_events:
            with self.subTest(overrides=overrides):
                events = [self._power_event(**connected), self._power_event(**overrides)]
                self.assertEqual(self._post("diagnostics", {"events": events}, token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())

    def test_activity_diagnostics_require_valid_transition_time(self):
        token = self._pair()
        for overrides in (
            {}, {"activity_elapsed_ms": None}, {"activity_elapsed_ms": -1},
            {"activity_elapsed_ms": True}, {"activity_elapsed_ms": 3.5},
            {"activity_elapsed_ms": 125_001}, {"activity_elapsed_ms": 0, "elapsed_ms": 2**63 - 1},
            {"kind": "screen_off", "activity_elapsed_ms": 100_000},
        ):
            with self.subTest(overrides=overrides):
                event = self._power_event(**({"kind": "walk_enter"} | overrides))
                self.assertEqual(self._post("diagnostics", {"events": [event]}, token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())

        events = [
            self._power_event(kind="walk_enter", activity_elapsed_ms=0),
            self._power_event(kind="walk_exit", activity_elapsed_ms=125_000),
        ]
        self.assertEqual(
            self._post("diagnostics", {"events": events}, token).json(),
            {"event_ids": [event["id"] for event in events]},
        )
        self.assertEqual(
            list(PowerEvent.objects.order_by("activity_elapsed_ms").values_list("activity_elapsed_ms", flat=True)),
            [0, 125_000],
        )

    def test_activity_samples_accept_full_batch_with_all_scores_and_deduplicate_replay(self):
        token = self._pair()
        scores = dict.fromkeys(("vehicle", "bike", "foot", "still", "unknown", "tilt", "walk", "run"), 100)
        events = [
            self._power_event(
                kind="activity_sample", activity_elapsed_ms=2**63 - 2, elapsed_ms=2**63 - 1,
                confidences=scores, app_version="255.255.255",
            )
            for _ in range(100)
        ]
        for _ in range(2):
            response = self._post("diagnostics", {"events": events}, token)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertEqual(PowerEvent.objects.count(), 100)
        row = PowerEvent.objects.get(event_id=events[0]["id"])
        self.assertEqual(row.activity_elapsed_ms, 2**63 - 2)
        self.assertEqual(row.confidences, scores)

    def test_activity_samples_validate_scores_and_timestamp_atomically(self):
        token = self._pair()
        base = {"kind": "activity_sample", "activity_elapsed_ms": 120_000}
        invalid_scores = (None, {}, [], "walk", {"unknown_type": 1}, {"walk": -1},
                          {"walk": 101}, {"walk": True}, {"walk": 5.2}, {"walk": "8"})
        valid = self._power_event(**base, confidences={"walk": 82, "still": 0})
        invalid_events = [self._power_event(**base)]
        invalid_events.extend(self._power_event(**base, confidences=scores) for scores in invalid_scores)
        invalid_events.extend(
            self._power_event(kind="activity_sample", confidences={"walk": 82}, **timing)
            for timing in ({}, {"activity_elapsed_ms": None}, {"activity_elapsed_ms": 125_001},
                           {"activity_elapsed_ms": 0, "elapsed_ms": 2**63 - 1})
        )
        invalid_events.append(self._power_event(kind="walk_enter", activity_elapsed_ms=120_000,
                                                confidences={"walk": 82}))
        invalid_events.append(self._power_event(kind="screen_off", confidences=None))
        for event in invalid_events:
            with self.subTest(event=event):
                self.assertEqual(self._post("diagnostics", {"events": [valid, event]}, token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())
        response = self._post("diagnostics", {"events": [valid, self._power_event()]}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PowerEvent.objects.get(kind="activity_sample").confidences, {"walk": 82, "still": 0})
        self.assertIsNone(PowerEvent.objects.get(kind="screen_off").confidences)

    def test_measurement_accepts_activity_trigger_during_deep_doze(self):
        token = self._pair()
        measurement = self._timed_measurement(trigger="activity", idle_mode="deep", end_idle_mode="deep")
        response = self._post("measurements", {"measurements": [measurement]}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"measurement_ids": [measurement["id"]]})
        saved = LocationMeasurement.objects.get()
        self.assertEqual((saved.trigger, saved.idle_mode, saved.end_idle_mode), ("activity", "deep", "deep"))

    def test_movement_diagnostics_do_not_use_activity_transition_timestamps(self):
        token = self._pair()
        events = [
            self._power_event(kind=kind, deep_idle=True)
            for kind in (
                "activity_wifi", "activity_busy", "activity_recent", "activity_deep",
                "activity_stale", "activity_off", "activity_blocked", "service_recovered",
            )
        ]
        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertEqual(PowerEvent.objects.filter(deep_idle=True, activity_elapsed_ms=None).count(), len(events))

        event = self._power_event(kind="activity_deep", activity_elapsed_ms=120_000)
        self.assertEqual(self._post("diagnostics", {"events": [event]}, token).status_code, 400)

    def test_deep_drive_events_are_uploaded_with_the_power_state(self):
        token = self._pair()
        events = [
            self._power_event(kind="drive_request", deep_idle=True),
            self._power_event(kind="drive_release", deep_idle=False),
        ]
        response = self._post("diagnostics", {"events": events}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"event_ids": [event["id"] for event in events]})
        self.assertCountEqual(
            PowerEvent.objects.filter(account=self.owner).values_list("kind", "deep_idle"),
            [("drive_request", True), ("drive_release", False)],
        )

    def test_diagnostics_reject_invalid_batches_without_partial_writes(self):
        token = self._pair()
        missing_key = self._power_event()
        del missing_key["light_idle"]
        invalid_fields = [
            {"id": "invalid"}, {"session": None}, {"time": True}, {"time": 2**63 - 1},
            {"elapsed_ms": -1}, {"elapsed_ms": 2**63}, {"elapsed_ms": 1.0}, {"kind": "unknown"},
            {"light_idle": 0}, {"deep_idle": None}, {"interactive": "false"}, {"locked": 1},
            {"power_save": None}, {"home_test": 1}, {"battery": True}, {"battery": 101},
            {"plugged": 0}, {"lat": 49.757}, {"ssid": "private"},
        ]
        valid_event = self._power_event()
        for invalid_event in [missing_key, *(self._power_event(**fields) for fields in invalid_fields)]:
            with self.subTest(event=invalid_event):
                payload = {"events": [valid_event, invalid_event]}
                self.assertEqual(self._post("diagnostics", payload, token).status_code, 400)
        self.assertEqual(self._post("diagnostics", {"events": [valid_event] * 101}, token).status_code, 400)
        self.assertEqual(self._post("diagnostics", " " * 64_000 + '{"events":[]}', token).status_code, 400)
        self.assertFalse(PowerEvent.objects.exists())

    def test_diagnostics_upload_requires_current_device_token(self):
        payload = {"events": [self._power_event()]}
        self.assertEqual(self._post("diagnostics", payload).status_code, 401)
        token = self._pair()
        MobileDevice.objects.filter(account=self.owner).delete()
        self.assertEqual(self._post("diagnostics", payload, token).status_code, 401)
        self.assertFalse(PowerEvent.objects.exists())

    def test_rest_upload_is_idempotent_per_account_before_points_arrive(self):
        token = self._pair()
        another_device = self._pair()
        another_account = self._pair(self._sign_in(self.other))
        before, after = self._diary_point(), self._diary_point()
        phase = self._rest(before=before["id"], after=after["id"])
        payload = {"rests": [phase, phase]}
        expected = {"rest_ids": [phase["id"]]}
        response = self._post("rests", payload, token)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), expected)
        self.assertEqual(self._post("rests", payload, another_device).json(), expected)
        changed = {"rests": [{**phase, "battery_end": 97}]}
        self.assertEqual(self._post("rests", changed, another_device).json(), expected)
        self.assertEqual(self._post("rests", changed, another_account).json(), expected)
        saved = LocationRest.objects.get(account=self.owner)
        self.assertEqual(saved.session_id, UUID(phase["session"]))
        self.assertEqual(saved.started_at, datetime(2026, 1, 1, microsecond=123_000, tzinfo=UTC))
        self.assertEqual(saved.ended_at - saved.started_at, timedelta(minutes=2))
        self.assertEqual((saved.before_id, saved.after_id), (UUID(before["id"]), UUID(after["id"])))
        self.assertEqual((saved.battery_start, saved.battery_end), (99, 98))
        self.assertEqual((saved.plugged_start, saved.plugged_end), (False, True))
        self.assertEqual(saved.sensor, "stationary_motion")
        self.assertEqual(saved.reason, "motion")
        self.assertEqual(saved.interval_s, 120)
        self.assertEqual(LocationRest.objects.get(account=self.other).battery_end, 97)
        self.assertFalse(LocationDiaryPoint.objects.exists())
        self.assertEqual(self._post("diary", {"diary": [before, after]}, token).json(), {
            "diary_ids": [before["id"], after["id"]],
        })

    def test_wifi_progress_extends_then_finalizes_the_same_rest(self):
        token = self._pair()
        progress = self._rest(sensor="wifi", reason="ongoing", place="Zuhause", after=None)
        later = {**progress, "end": progress["end"] + 60_000, "battery_end": 97}
        bad_identity = {**later, "end": later["end"] + 60_000, "session": str(uuid4())}
        final = {**progress, "end": progress["end"] + 30_000, "reason": "disconnected", "after": str(uuid4())}

        for rows in ([progress, later], [bad_identity], [progress]):
            response = self._post("rests", {"rests": rows}, token)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"rest_ids": [progress["id"]]})
        saved = LocationRest.objects.get(account=self.owner)
        self.assertEqual(saved.reason, "ongoing")
        self.assertEqual(saved.ended_at - saved.started_at, timedelta(minutes=3))
        self.assertEqual(saved.battery_end, 97)

        later = {**later, "end": later["end"] + 60_000}
        self.assertEqual(self._post("rests", {"rests": [later]}, token).status_code, 200)
        saved.refresh_from_db()
        self.assertEqual(saved.ended_at - saved.started_at, timedelta(minutes=4))

        for rows in ([final], [later], [progress, later]):
            self.assertEqual(self._post("rests", {"rests": rows}, token).status_code, 200)
        saved.refresh_from_db()
        self.assertEqual(saved.ended_at - saved.started_at, timedelta(seconds=150))
        self.assertEqual(saved.reason, "disconnected")
        self.assertEqual(saved.after_id, UUID(final["after"]))
        self.assertEqual(LocationRest.objects.count(), 1)

    def test_wifi_midnight_point_survives_departure_and_retries(self):
        from .models import WifiMidnightPoint

        token = self._pair()
        midnight = 1_767_225_600_000 - 3_600_000
        row = self._rest(sensor="wifi", reason="ongoing", place="Home", after=None,
                         poi_id=str(uuid4()), poi_lat=49, poi_lon=9, poi_radius=150,
                         start=midnight-60_000, end=midnight+30_000)
        final = {**row, "reason": "disconnected", "after": str(uuid4()), "end": midnight+120_000}
        for phase in (row, row, final, row):
            self.assertEqual(self._post("rests", {"rests": [phase]}, token).status_code, 200)
            point = WifiMidnightPoint.objects.get(stay__account=self.owner)
            self.assertEqual(point.recorded_at.timestamp()*1000, midnight)
            self.assertEqual(point.confirmed_at.timestamp()*1000, row["end"])
            self.assertEqual((point.latitude, point.longitude), (49, 9))
        self.assertEqual(point.stay.reason, "disconnected")
        self.assertFalse(LocationDiaryPoint.objects.exists())

    def test_ongoing_requires_wifi_without_a_departure_point(self):
        token = self._pair()
        for phase in (
            self._rest(reason="ongoing", after=None),
            self._rest(sensor="wifi", reason="ongoing"),
        ):
            self.assertEqual(self._post("rests", {"rests": [phase]}, token).status_code, 400)
        self.assertFalse(LocationRest.objects.exists())

    def test_rests_accept_a_full_batch_of_phases_with_unavailable_telemetry(self):
        token = self._pair()
        phases = [
            self._rest(
                before=None, after=None, battery_start=None, battery_end=None,
                plugged_start=None, plugged_end=None, reason="stop",
            )
            for _ in range(100)
        ]
        response = self._post("rests", {"rests": phases}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"rest_ids": [phase["id"] for phase in phases]})
        self.assertEqual(LocationRest.objects.filter(
            account=self.owner, before_id=None, after_id=None, battery_start=None, battery_end=None,
            plugged_start=None, plugged_end=None, reason=LocationRest.Reason.STOP,
        ).count(), 100)

    def test_rests_reject_invalid_or_incomplete_phases_without_partial_writes(self):
        token = self._pair()
        phase = self._rest()
        invalid = [
            {"id": None}, {"session": None}, {"start": False}, {"end": None}, {"end": phase["start"] - 1},
            {"before": ""}, {"after": 20}, {"battery_start": -1}, {"battery_end": True}, {"battery_end": 101},
            {"plugged_start": 0}, {"plugged_end": "true"}, {"sensor": "gps"}, {"reason": "unknown"},
            {"interval_s": 0}, {"interval_s": 1.5}, {"interval_s": 2**31}, {"extra": 0},
        ]
        for field in invalid:
            with self.subTest(field=field):
                payload = {"rests": [phase, self._rest(**field)]}
                self.assertEqual(self._post("rests", payload, token).status_code, 400)
        self.assertEqual(self._post("rests", {"rests": [phase] * 101}, token).status_code, 400)
        self.assertFalse(LocationRest.objects.exists())

    def test_wifi_rest_can_log_arrival_and_departure_with_a_label(self):
        token = self._pair()
        phase = self._rest(sensor="wifi", reason="disconnected", place=" Ferienwohnung ")
        self.assertEqual(self._post("rests", {"rests": [phase]}, token).json(), {"rest_ids": [phase["id"]]})
        saved = LocationRest.objects.get(account=self.owner)
        self.assertEqual((saved.sensor, saved.reason, saved.place), ("wifi", "disconnected", "Ferienwohnung"))
        self.assertEqual((saved.before_id, saved.after_id), (UUID(phase["before"]), UUID(phase["after"])))

    def test_wifi_rest_preserves_poi_and_optional_area_per_account(self):
        token = self._pair()
        other_token = self._pair(self._sign_in(self.other))
        poi_id = str(uuid4())
        area = self._rest(
            sensor="wifi", reason="disconnected", place="Rathaus", poi_id=poi_id,
            poi_lat=49.75, poi_lon=9.75, poi_radius=25, poi_area=" Sitzungssaal ",
        )
        same_poi = self._rest(sensor="wifi", reason="disconnected", place="Rathaus", poi_id=poi_id)
        legacy = self._rest(sensor="wifi", reason="disconnected", place="Ferienwohnung")
        payload = {"rests": [area, same_poi, legacy]}
        response = self._post("rests", payload, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"rest_ids": [phase["id"] for phase in payload["rests"]]})

        replay = {"rests": [{**area, "poi_area": "Anderer Raum"}]}
        self.assertEqual(self._post("rests", replay, token).status_code, 200)
        self.assertEqual(self._post("rests", replay, other_token).status_code, 200)
        saved = LocationRest.objects.get(account=self.owner, rest_id=area["id"])
        self.assertEqual(saved.poi_id, UUID(poi_id))
        self.assertEqual((saved.poi_lat, saved.poi_lon, saved.poi_radius, saved.poi_area),
                         (49.75, 9.75, 25, "Sitzungssaal"))
        self.assertEqual(LocationRest.objects.get(account=self.other, rest_id=area["id"]).poi_area,
                         "Anderer Raum")
        saved = LocationRest.objects.get(account=self.owner, rest_id=same_poi["id"])
        self.assertEqual(saved.poi_id, UUID(poi_id))
        self.assertEqual((saved.poi_lat, saved.poi_lon, saved.poi_radius, saved.poi_area),
                         (None, None, None, ""))
        self.assertIsNone(LocationRest.objects.get(account=self.owner, rest_id=legacy["id"]).poi_id)

    def test_rest_rejects_invalid_poi_metadata_without_partial_writes(self):
        token = self._pair()
        wifi = self._rest(sensor="wifi", reason="disconnected", place="Rathaus", poi_id=str(uuid4()))
        located = {**wifi, "poi_lat": 49.75, "poi_lon": 9.75, "poi_radius": 25}
        invalid = [
            self._rest(poi_id=wifi["poi_id"]),
            {**wifi, "place": " "}, {**wifi, "poi_id": None}, {**wifi, "poi_id": False},
            {**wifi, "poi_lat": 49.75}, {**wifi, "poi_area": "Saal"},
            {**located, "poi_id": "invalid"}, {**located, "poi_lat": True},
            {**located, "poi_lat": 91}, {**located, "poi_lon": -181}, {**located, "poi_lon": None},
            {**located, "poi_radius": 24}, {**located, "poi_radius": 1001}, {**located, "poi_radius": 25.0},
            {**located, "poi_area": "x" * 61}, {**located, "poi_area": "\x00"},
            {**located, "poi_area": " "}, {**located, "ssid": "private"},
            {key: value for key, value in located.items() if key != "poi_id"},
        ]
        for phase in invalid:
            with self.subTest(phase=phase):
                self.assertEqual(self._post("rests", {"rests": [wifi, phase]}, token).status_code, 400)
        self.assertFalse(LocationRest.objects.exists())

    def test_rest_rejects_wifi_fields_for_motion_and_invalid_wifi_labels(self):
        token = self._pair()
        invalid = [
            self._rest(place="Zuhause"),
            self._rest(reason="changed"),
            self._rest(sensor="wifi", reason="motion"),
            self._rest(sensor="wifi", reason="changed", ssid="Guest"),
            self._rest(sensor="wifi", reason="changed", place="x" * 81),
            self._rest(sensor="wifi", reason="changed", place="\x00"),
        ]
        for phase in invalid:
            self.assertEqual(self._post("rests", {"rests": [phase]}, token).status_code, 400)
        self.assertFalse(LocationRest.objects.exists())

    def test_doze_rest_accepts_wake_stop_and_interrupted_with_optional_point_refs(self):
        token = self._pair()
        phases = [
            self._rest(sensor=sensor, reason=reason, before=None, after=None)
            for sensor in ("doze", "light_doze", "deep_doze")
            for reason in ("awake", "stop", "interrupted")
        ]
        phases.extend([
            self._rest(sensor="light_doze", reason="transition", before=None, after=None),
            self._rest(sensor="deep_doze", reason="transition", before=None, after=None),
        ])
        response = self._post("rests", {"rests": phases}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"rest_ids": [phase["id"] for phase in phases]})
        self.assertEqual(
            set(LocationRest.objects.values_list("sensor", "reason", "before_id", "after_id")),
            {(phase["sensor"], phase["reason"], None, None) for phase in phases},
        )

    def test_doze_rejects_mismatched_reason_or_wifi_place(self):
        token = self._pair()
        phases = [
            self._rest(sensor="doze", reason="motion"),
            self._rest(sensor="doze", reason="disconnected"),
            self._rest(sensor="doze", reason="awake", place="Zuhause"),
            self._rest(sensor="doze", reason="transition"),
            self._rest(sensor="light_doze", reason="motion"),
            self._rest(sensor="deep_doze", reason="awake", place="Zuhause"),
            self._rest(reason="awake"),
            self._rest(sensor="wifi", reason="awake"),
        ]
        for phase in phases:
            with self.subTest(sensor=phase["sensor"], reason=phase["reason"]):
                self.assertEqual(self._post("rests", {"rests": [phase]}, token).status_code, 400)
        self.assertFalse(LocationRest.objects.exists())

    def test_rest_upload_requires_current_device_token(self):
        payload = {"rests": [self._rest()]}
        self.assertEqual(self._post("rests", payload).status_code, 401)
        token = self._pair()
        self.browser.post(reverse("lunch:mobile_revoke", args=[MobileDevice.objects.get().pk]), secure=True)
        self.assertEqual(self._post("rests", payload, token).status_code, 401)
        self.assertFalse(LocationRest.objects.exists())

    def test_measurement_replay_is_account_scoped_and_can_precede_diary_upload(self):
        token = self._pair()
        another_device = self._pair()
        another_account = self._pair(self._sign_in(self.other))
        point = self._diary_point()
        measurement = self._measurement(point=point["id"])
        payload = {"measurements": [measurement, measurement]}
        expected = {"measurement_ids": [measurement["id"]]}
        response = self._post("measurements", payload, token)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), expected)
        self.assertEqual(self._post("measurements", payload, another_device).json(), expected)
        changed = {"measurements": [{**measurement, "battery": 42}]}
        self.assertEqual(self._post("measurements", changed, another_device).json(), expected)
        self.assertEqual(self._post("measurements", changed, another_account).json(), expected)
        saved = LocationMeasurement.objects.get(account=self.owner)
        self.assertEqual(saved.session_id, UUID(measurement["session"]))
        self.assertEqual(saved.recorded_at, datetime(2026, 1, 1, microsecond=123_000, tzinfo=UTC))
        self.assertEqual(saved.duration_ms, 5_000)
        self.assertEqual(saved.battery, 99)
        self.assertIs(saved.plugged, False)
        self.assertEqual(saved.mode, "periodic")
        self.assertEqual(saved.result, "fix")
        self.assertEqual(saved.point_id, UUID(point["id"]))
        self.assertEqual(saved.accuracy, 14.5)
        self.assertEqual(saved.interval_s, 120)
        self.assertEqual(saved.target_m, 20)
        self.assertIsNone(saved.planned_at)
        self.assertIsNone(saved.started_at)
        self.assertIsNone(saved.idle_mode)
        self.assertIsNone(saved.end_idle_mode)
        self.assertIsNone(saved.trigger)
        self.assertIsNone(saved.missed_intervals)
        self.assertEqual(LocationMeasurement.objects.get(account=self.other).battery, 42)

        self.assertFalse(LocationDiaryPoint.objects.exists())
        self.assertEqual(self._post("diary", {"diary": [point]}, token).json(), {"diary_ids": [point["id"]]})
        self.assertEqual(LocationDiaryPoint.objects.get(account=self.owner).point_id, saved.point_id)
        self.assertEqual(self._data(token).json(), {"entries": []})

    def test_measurements_accept_a_full_batch_with_periodic_timing_diagnostics(self):
        token = self._pair()
        measurements = [self._timed_measurement() for _ in range(100)]
        measurements[-1].pop("end_idle_mode")
        payload = {"measurements": measurements}
        expected = {"measurement_ids": [measurement["id"] for measurement in measurements]}
        self.assertEqual(self._post("measurements", payload, token).json(), expected)
        self.assertEqual(self._post("measurements", payload, token).json(), expected)
        self.assertEqual(LocationMeasurement.objects.filter(account=self.owner).count(), 100)
        saved = LocationMeasurement.objects.get(measurement_id=measurements[0]["id"])
        self.assertEqual(saved.started_at - saved.planned_at, timedelta(minutes=2))
        self.assertEqual(saved.recorded_at - saved.started_at, timedelta(seconds=5))
        self.assertEqual(saved.idle_mode, "light")
        self.assertEqual(saved.end_idle_mode, "deep")
        self.assertEqual(saved.trigger, "resume")
        self.assertEqual(saved.missed_intervals, 1)
        self.assertIsNone(LocationMeasurement.objects.get(measurement_id=measurements[-1]["id"]).end_idle_mode)

    def test_measurements_accept_and_acknowledge_car_triggers_on_retry(self):
        token = self._pair()
        triggers = ("car_start", "car_end", "bt_start", "bt_end", "deep_drive")
        measurements = [
            self._timed_measurement(trigger=trigger, target_m=5, accuracy=5.0)
            for trigger in triggers
        ]
        payload = {"measurements": measurements}
        expected = {"measurement_ids": [measurement["id"] for measurement in measurements]}
        for _ in range(2):
            response = self._post("measurements", payload, token)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), expected)

        self.assertCountEqual(
            LocationMeasurement.objects.filter(account=self.owner).values_list("trigger", "target_m", "accuracy"),
            [(trigger, 5, 5.0) for trigger in triggers],
        )

    def test_measurements_reject_invalid_or_incomplete_timing_diagnostics(self):
        token = self._pair()
        measurement = self._timed_measurement()
        invalid = [
            {"mode": "live"}, {"planned_at": None}, {"planned_at": measurement["started_at"] + 1},
            {"started_at": True}, {"started_at": measurement["time"] + 1},
            {"idle_mode": "doze"}, {"end_idle_mode": "doze"}, {"trigger": "manual"},
            {"missed_intervals": -1}, {"missed_intervals": False}, {"missed_intervals": 2**31},
        ]
        incomplete = measurement.copy()
        incomplete.pop("missed_intervals")
        for invalid_measurement in [incomplete, *({**measurement, **fields} for fields in invalid)]:
            with self.subTest(measurement=invalid_measurement):
                payload = {"measurements": [self._measurement(), invalid_measurement]}
                self.assertEqual(self._post("measurements", payload, token).status_code, 400)
        self.assertFalse(LocationMeasurement.objects.exists())

    def test_measurements_accept_a_full_batch_with_optional_values_null(self):
        token = self._pair()
        measurements = [
            self._measurement(
                duration_ms=0, battery=None, plugged=None, mode="live", result="cancelled",
                point=None, accuracy=None, interval_s=1,
            )
            for _ in range(100)
        ]
        response = self._post("measurements", {"measurements": measurements}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"measurement_ids": [measurement["id"] for measurement in measurements]})
        self.assertEqual(LocationMeasurement.objects.filter(
            account=self.owner, battery=None, plugged=None, point_id=None, accuracy=None,
        ).count(), 100)

    def test_measurements_reject_invalid_batches_without_partial_writes(self):
        token = self._pair()
        measurement = self._measurement()
        invalid = [
            {"id": None}, {"session": None}, {"time": True}, {"time": 10**30},
            {"duration_ms": -1}, {"duration_ms": 2**63}, {"battery": 101}, {"battery": True},
            {"plugged": 0}, {"mode": "background"}, {"result": "unknown"}, {"point": ""},
            {"accuracy": 0}, {"accuracy": -0.5}, {"interval_s": 0.5}, {"interval_s": -1}, {"target_m": 0}, {"target_m": True}, {"extra": 0},
        ]
        for field in invalid:
            with self.subTest(field=field):
                payload = {"measurements": [measurement, self._measurement(**field)]}
                self.assertEqual(self._post("measurements", payload, token).status_code, 400)
        self.assertEqual(self._post("measurements", {"measurements": [measurement] * 101}, token).status_code, 400)
        oversized = " " * 64_000 + '{"measurements":[]}'
        self.assertEqual(self._post("measurements", oversized, token).status_code, 400)
        self.assertFalse(LocationMeasurement.objects.exists())

    def test_measurement_upload_requires_current_device_token(self):
        payload = {"measurements": [self._measurement()]}
        self.assertEqual(self._post("measurements", payload).status_code, 401)
        token = self._pair()
        self.browser.post(reverse("lunch:mobile_revoke", args=[MobileDevice.objects.get().pk]), secure=True)
        self.assertEqual(self._post("measurements", payload, token).status_code, 401)
        self.assertFalse(LocationMeasurement.objects.exists())

    def test_diary_tracks_retries_and_devices_per_account(self):
        token = self._pair()
        second_token = self._pair()
        other_token = self._pair(self._sign_in(self.other))
        first = self._diary_point()
        second = self._diary_point()
        payload = {"diary": [first, second, first]}
        response = self._post("diary", payload, token)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json(), {"diary_ids": [first["id"], second["id"]]})
        self.assertEqual(self._post("diary", payload, token).json(), response.json())
        changed = {"diary": [{**first, "lat": 50}]}
        self.assertEqual(self._post("diary", changed, second_token).json(), {"diary_ids": [first["id"]]})
        self.assertEqual(self._post("diary", changed, other_token).json(), {"diary_ids": [first["id"]]})

        self.assertEqual(LocationDiaryPoint.objects.filter(account=self.owner).count(), 2)
        saved = LocationDiaryPoint.objects.get(account=self.owner, point_id=first["id"])
        self.assertEqual(saved.latitude, first["lat"])
        self.assertEqual(saved.longitude, first["lon"])
        self.assertEqual(saved.accuracy, first["accuracy"])
        self.assertEqual(saved.recorded_at, datetime(2026, 1, 1, microsecond=123_000, tzinfo=UTC))
        self.assertIsNone(saved.session_id)
        self.assertFalse(saved.missed)
        self.assertEqual(LocationDiaryPoint.objects.get(account=self.other).latitude, 50)
        self.assertEqual(self._data(token).json(), {"entries": []})

    def test_diary_accepts_a_full_batch_with_session_and_missed_measurements(self):
        token = self._pair()
        session = uuid4()
        points = [
            self._diary_point(
                session=str(session), missed=index == 42,
                lat=49.75713276531689, lon=6.64223172938877, accuracy=14.515219688415527,
            )
            for index in range(100)
        ]
        response = self._post("diary", {"diary": points}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"diary_ids": [point["id"] for point in points]})
        saved = LocationDiaryPoint.objects.filter(account=self.owner, session_id=session)
        self.assertEqual(saved.count(), 100)
        self.assertEqual(saved.get(missed=True).point_id, UUID(points[42]["id"]))

    def test_diary_syncs_optional_altitude_in_mixed_batches(self):
        token = self._pair()
        legacy = self._diary_point()
        no_altitude = self._diary_point(
            altitude_wgs84_m=None, vertical_accuracy_m=None, altitude_msl_m=None,
            msl_accuracy_m=None, msl_calculated=None,
        )
        raw_only = self._diary_point(altitude_wgs84_m=-74.125, vertical_accuracy_m=3.375)
        converted = self._diary_point(
            altitude_wgs84_m=248.73546, vertical_accuracy_m=8.3125, altitude_msl_m=199.42351,
            msl_accuracy_m=8.625, msl_calculated=True,
        )
        provided = self._diary_point(altitude_msl_m=0, msl_accuracy_m=0, msl_calculated=False)
        points = [legacy, no_altitude, raw_only, converted, provided]
        payload = {"diary": points}
        expected = {"diary_ids": [point["id"] for point in points]}
        response = self._post("diary", payload, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(self._post("diary", payload, token).json(), expected)
        retry_legacy = {key: converted[key] for key in ("id", "time", "lat", "lon", "accuracy")}
        self.assertEqual(
            self._post("diary", {"diary": [retry_legacy]}, token).json(), {"diary_ids": [converted["id"]]},
        )

        fields = ("altitude_wgs84_m", "vertical_accuracy_m", "altitude_msl_m", "msl_accuracy_m", "msl_calculated")
        saved = {str(row.point_id): row for row in LocationDiaryPoint.objects.filter(account=self.owner)}
        self.assertEqual(len(saved), len(points))
        for point in points:
            for field in fields:
                self.assertEqual(getattr(saved[point["id"]], field), point.get(field))

    def test_diary_accepts_a_full_batch_with_altitude(self):
        token = self._pair()
        session = str(uuid4())
        points = [
            self._diary_point(
                time=1_767_225_600_123, session=session, missed=False,
                lat=-49.75713276531689, lon=-156.64223172938877, accuracy=0.000000000000000000015152196884155273,
                altitude_wgs84_m=-1.2345678901234567e308, vertical_accuracy_m=1.2345678901234567e308,
                altitude_msl_m=-1.2345678901234567e-308, msl_accuracy_m=1.2345678901234567e-308,
                msl_calculated=False,
            )
            for _ in range(100)
        ]
        response = self._post("diary", {"diary": points}, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"diary_ids": [point["id"] for point in points]})
        self.assertEqual(LocationDiaryPoint.objects.filter(account=self.owner).count(), 100)

    def test_diary_rejects_bad_batches_without_partial_writes(self):
        token = self._pair()
        point = self._diary_point()
        invalid = [
            {"id": None}, {"id": "invalid"}, {"time": True}, {"time": 1.5}, {"time": 10**30},
            {"lat": 91}, {"lon": -181}, {"accuracy": -1}, {"accuracy": "10"}, {"lat": True},
            {"session": "invalid"}, {"session": 123}, {"missed": 1}, {"missed": None},
            {"altitude_wgs84_m": True}, {"altitude_wgs84_m": "12.5"},
            {"altitude_msl_m": float("inf")}, {"altitude_msl_m": float("nan")},
            {"vertical_accuracy_m": -1}, {"vertical_accuracy_m": float("inf")},
            {"msl_accuracy_m": -1}, {"msl_accuracy_m": "7"},
            {"msl_calculated": False}, {"altitude_msl_m": 5, "msl_calculated": 1},
        ]
        for field in invalid:
            with self.subTest(field=field):
                payload = {"diary": [point, self._diary_point(**field)]}
                self.assertEqual(self._post("diary", payload, token).status_code, 400)
        self.assertEqual(self._post("diary", {"diary": [point] * 101}, token).status_code, 400)
        self.assertEqual(self._post(
            "diary", '{"diary":[{"id":"%s","time":0,"lat":NaN,"lon":0,"accuracy":0}]}' % point["id"], token,
        ).status_code, 400)
        self.assertFalse(LocationDiaryPoint.objects.exists())

    def test_diary_requires_a_current_paired_device(self):
        payload = {"diary": [self._diary_point()]}
        self.assertEqual(self._post("diary", payload).status_code, 401)
        session_response = self.browser.post(
            reverse("lunch:mobile_diary"), payload, content_type="application/json", secure=True,
        )
        self.assertEqual(session_response.status_code, 401)
        token = self._pair()
        device = MobileDevice.objects.get()
        self.browser.post(reverse("lunch:mobile_revoke", args=[device.pk]), secure=True)
        self.assertEqual(self._post("diary", payload, token).status_code, 401)
        token = self._pair()
        Account.objects.filter(pk=self.owner.pk).update(epoch=self.owner.epoch + 1)
        self.assertEqual(self._post("diary", payload, token).status_code, 401)
        self.assertFalse(LocationDiaryPoint.objects.exists())

    def test_pairing_expires_is_single_use_and_revoke_is_owner_scoped(self):
        expired = self._code()
        MobileDevice.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self._post("pair", {"code": expired}).status_code, 401)
        code = self._code()
        response = self._post("pair", {"code": code})
        self.assertEqual(response.status_code, 200)
        token = response.json()["token"]
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self._post("pair", {"code": code}).status_code, 401)
        device = MobileDevice.objects.get()
        self.assertIsNone(device.code_digest)
        self.assertNotEqual(device.token_digest, token)

        revoke = reverse("lunch:mobile_revoke", args=[device.pk])
        self.assertEqual(self._sign_in(self.other).post(revoke, secure=True).status_code, 404)
        self.assertEqual(self._data(token).status_code, 200)
        self.assertEqual(self.browser.post(revoke, secure=True).status_code, 302)
        self.assertEqual(self._data(token).status_code, 401)

    def test_browser_session_is_not_bearer_auth_and_bearer_is_not_browser_login(self):
        data = reverse("lunch:mobile_data")
        self.assertEqual(self.browser.get(data, secure=True).status_code, 401)
        self.assertEqual(self._sign_in(self.emergency).post(reverse("lunch:mobile_manage"), secure=True).status_code, 403)
        token = self._pair()
        response = self.api.get(
            reverse("lunch:overview"), secure=True, headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

        Account.objects.filter(pk=self.owner.pk).update(epoch=self.owner.epoch + 1)
        self.assertEqual(self._data(token).status_code, 401)
        self.assertEqual(self._post("save", self._save_payload(), token).status_code, 401)

    def test_snapshot_has_exactly_the_latest_fourteen_calendar_days_for_the_owner(self):
        for offset in range(16):
            LunchEntry.objects.create(owner=self.owner.user, date=TODAY - timedelta(days=offset), meal=f"{offset}")
        LunchEntry.objects.create(owner=self.owner.user, date=TODAY + timedelta(days=1), meal="future")
        LunchEntry.objects.create(owner=self.other.user, date=TODAY, meal="other")
        response = self._data(self._pair())
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        entries = response.json()["entries"]
        self.assertEqual([entry["meal"] for entry in entries], [str(offset) for offset in range(14)])
        self.assertEqual(set(entries[0]), {"date", "meal", "comment", "photo", "version"})

    def test_database_generates_distinct_versions_for_legacy_inserts(self):
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO lunch_lunchentry (owner_id, date, meal, comment) VALUES (%s, %s, %s, %s)",
                [(self.owner.user_id, TODAY - timedelta(days=offset), "Nudeln", "") for offset in range(2)],
            )
        self.assertEqual(len(set(LunchEntry.objects.values_list("version", flat=True))), 2)

    def test_save_replay_conflict_photo_normalization_and_delete_replay(self):
        token = self._pair()
        dish = Dish.objects.create(owner=self.owner.user, name="Suppe", photo=b"dish-photo")
        raw = base64.b64encode(image_bytes()).decode()
        create = self._save_payload(photo=raw)

        response = self._post("save", create, token)
        self.assertEqual(response.status_code, 200)
        created = response.json()
        self.assertEqual(self._post("save", create, token).json(), created)
        self.assertEqual(self._post("save", {**create, "meal": "Anders"}, token).status_code, 409)
        self.assertEqual(self._post("save", {**create, "request_id": str(uuid4())}, token).status_code, 409)

        entry = LunchEntry.objects.get()
        self.assertEqual(entry.dish, dish)
        self.assertEqual(created["version"], str(entry.version))
        synced = self._data(token).json()["entries"][0]
        self.assertNotEqual(synced["photo"], raw)
        with Image.open(BytesIO(base64.b64decode(synced["photo"]))) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.mode, "RGB")

        update = self._save_payload(photo=synced["photo"], comment="Bearbeitet", version=created["version"])
        with patch("lunch.mobile.normalize_dish_photo") as normalize:
            response = self._post("save", update, token)
            self.assertEqual(response.status_code, 200)
            normalize.assert_not_called()
        updated = response.json()
        self.assertNotEqual(updated["version"], created["version"])
        self.assertEqual(self._data(token).json()["entries"][0]["photo"], synced["photo"])
        self.assertEqual(self._post("save", create, token).json(), created)

        delete = {"date": create["date"], "version": created["version"], "request_id": str(uuid4())}
        self.assertEqual(self._post("delete", delete, token).status_code, 409)
        delete["version"] = updated["version"]
        response = self._post("delete", delete, token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._post("delete", delete, token).json(), response.json())
        self.assertFalse(LunchEntry.objects.exists())
        self.assertEqual(bytes(Dish.objects.get(pk=dish.pk).photo), b"dish-photo")
        self.assertEqual(MobileWrite.objects.count(), 3)

        recreated = self._post("save", self._save_payload(), token)
        self.assertEqual(recreated.status_code, 200)
        self.assertEqual(self._post("delete", delete, token).status_code, 200)
        self.assertEqual(LunchEntry.objects.count(), 1)

    def test_bad_image_is_rejected_and_an_old_pending_change_is_accepted(self):
        token = self._pair()
        invalid = self._save_payload(photo=base64.b64encode(b"not an image").decode())
        self.assertEqual(self._post("save", invalid, token).status_code, 400)
        self.assertFalse(LunchEntry.objects.exists())
        old = self._save_payload(date=(TODAY - timedelta(days=18)).isoformat())
        self.assertEqual(self._post("save", old, token).status_code, 200)
        self.assertEqual(self._data(token).json()["entries"], [])
        self.assertTrue(LunchEntry.objects.filter(date=old["date"]).exists())

    def test_web_photo_upload_and_confirmed_delete(self):
        response = self.browser.post(reverse("lunch:create"), {
            "date": TODAY.isoformat(), "meal": "Suppe", "comment": "Kartoffeln", "save_dish": "1",
            "upload": SimpleUploadedFile("photo.png", image_bytes(), content_type="image/png"),
        }, secure=True)
        self.assertEqual(response.status_code, 302)
        entry = LunchEntry.objects.get()
        dish = entry.dish
        photo = reverse("lunch:photo", args=[entry.pk])
        delete = reverse("lunch:delete", args=[entry.pk])
        overview = self.browser.get(reverse("lunch:overview"), secure=True)
        self.assertContains(overview, photo)
        response = self.browser.get(photo, secure=True)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self._sign_in(self.other).get(photo, secure=True).status_code, 404)
        self.assertEqual(self._sign_in(self.other).get(delete, secure=True).status_code, 404)
        self.assertContains(self.browser.get(delete, secure=True), "Eintrag endgültig löschen")
        self.assertEqual(self.browser.post(delete, {}, secure=True).status_code, 409)
        self.assertEqual(self.browser.post(delete, {"version": str(entry.version)}, secure=True).status_code, 302)
        self.assertEqual(self.browser.get(photo, secure=True).status_code, 404)
        self.assertTrue(Dish.objects.filter(pk=dish.pk).exists())

    def test_web_edit_tracks_revision_and_can_remove_only_the_entry_photo(self):
        token = self._pair()
        encode = base64.b64encode(image_bytes()).decode()
        response = self._post("save", self._save_payload(photo=encode), token)
        version = response.json()["version"]
        entry = LunchEntry.objects.get()
        edit = reverse("lunch:edit", args=[entry.pk])
        stale = {"date": TODAY.isoformat(), "meal": "Vorher", "revision": str(uuid4()), "remove_photo": "on"}
        self.assertContains(self.browser.post(edit, stale, secure=True), "inzwischen geändert")
        self.assertEqual(str(LunchEntry.objects.get().version), version)
        self.assertEqual(self.browser.post(edit, {**stale, "revision": version}, secure=True).status_code, 302)
        entry.refresh_from_db()
        self.assertIsNone(entry.photo)
        self.assertNotEqual(str(entry.version), version)
        stale_mobile = self._save_payload(version=version, photo=encode)
        self.assertEqual(self._post("save", stale_mobile, token).status_code, 409)

    def test_android_app_is_available_in_personal_settings(self):
        manage = reverse("lunch:mobile_manage")
        home = self.browser.get(reverse("home"), secure=True)
        sidebar = home.content.decode().split('id="navigation"', 1)[1].split("</nav>", 1)[0]
        self.assertNotIn(f'href="{manage}"', sidebar)
        self.assertContains(self.browser.get(reverse("app_settings"), secure=True), f'href="{manage}"')
        page = self.browser.get(manage, secure=True)
        self.assertContains(page, "<h1>Android-App</h1>", html=True)
        self.assertContains(page, f'href="{reverse("app_settings")}" aria-current="true"')
        self.assertNotContains(page, f'href="{reverse("lunch:overview")}" aria-current="true"')
        self.assertContains(page, "Kopplungscode erstellen")
        emergency = self._sign_in(self.emergency).get(reverse("accounts:emergency"), secure=True)
        self.assertNotContains(emergency, f'href="{manage}"')

    def test_apk_download_is_only_advertised_when_available_and_protected(self):
        url = reverse("lunch:mobile_download")
        manage = reverse("lunch:mobile_manage")
        with TemporaryDirectory() as directory:
            apk = Path(directory) / "rainer-lunch.apk"
            with patch("lunch.mobile.APK_PATH", apk):
                self.assertNotContains(self.browser.get(manage, secure=True), url)
                self.assertEqual(self.browser.get(url, secure=True).status_code, 404)
                apk.write_bytes(b"test package")
                self.assertContains(self.browser.get(manage, secure=True), url)
                self.assertEqual(self.api.get(url, secure=True).status_code, 302)
                response = self.browser.get(url, secure=True)
                self.assertEqual(response.headers["Content-Type"], "application/vnd.android.package-archive")
                self.assertEqual(b"".join(response.streaming_content), b"test package")
                self.assertIn("no-store", response.headers["Cache-Control"])
                self.assertTrue(response.closed)


class MobileLunchMigrationTests(TransactionTestCase):
    def test_existing_entries_receive_distinct_revisions(self):
        migrate_from = [("lunch", "0004_seed_dishes")]
        migrate_to = [("lunch", "0005_lunchentry_mobile")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("lunch")
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        executor.migrate(migrate_from)
        old_apps = executor.loader.project_state(migrate_from).apps
        owner = old_apps.get_model("auth", "User").objects.create(username="historical")
        for offset in range(2):
            old_apps.get_model("lunch", "LunchEntry").objects.create(
                owner=owner, date=TODAY - timedelta(days=offset), meal="Nudeln",
            )

        MigrationExecutor(connection).migrate(migrate_to)

        self.assertEqual(len(set(LunchEntry.objects.values_list("version", flat=True))), 2)
        self.assertEqual(LunchEntry.objects.filter(photo__isnull=True).count(), 2)
