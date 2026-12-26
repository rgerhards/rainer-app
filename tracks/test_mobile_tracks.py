from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from unittest import SkipTest, skipUnless
from uuid import uuid4
from xml.etree import ElementTree

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Account

if not apps.is_installed("tracks") or not apps.is_installed("lunch"):
    raise SkipTest("Android-Uploads benötigen Tracks und Mittagessen.")

from lunch.mobile import _digest
from lunch.models import LocationDiaryPoint, MobileDevice

from .android_recordings import GPX_NAMESPACE, RECORDING_NAMESPACE
from .models import Track


START_AT = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
TOKEN = "a" * 43


def _milliseconds(instant):
    return int(instant.timestamp() * 1000)


class MobileTrackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = Account.objects.create(user=users.create_user(username="track-owner"))
        cls.other = Account.objects.create(user=users.create_user(username="track-other"))
        cls.device = MobileDevice.objects.create(
            account=cls.owner,
            account_epoch=cls.owner.epoch,
            token_digest=_digest("token", TOKEN),
            expires_at=START_AT,
        )

    def setUp(self):
        self.api = Client(enforce_csrf_checks=True)
        self.client_id = str(uuid4())
        self.started_at = _milliseconds(START_AT)

    def _point(self, second, **overrides):
        return {
            "recorded_at": self.started_at + 1000 * second,
            "latitude": 49.012345678901234,
            "longitude": 9.012345678901234,
            "accuracy_m": 3.125000238418579,
            "altitude_m": -1.234567890123456e-5,
            "altitude_wgs84_m": 49.123456789012345,
            "vertical_accuracy_m": 7.250000476837158,
            "battery_percent": 85,
            **overrides,
        }

    def _payload(self, **overrides):
        return {
            "client_id": self.client_id,
            "started_at": self.started_at,
            "ended_at": self.started_at + 3000,
            "end_reason": "car",
            "points": [self._point(1), self._point(2)],
            **overrides,
        }

    def _post(self, payload, token=TOKEN):
        return self.api.post(
            reverse("lunch:mobile-tracks"), json.dumps(payload, separators=(",", ":")),
            content_type="application/json", headers={"Authorization": f"Bearer {token}"}, secure=True,
        )

    def _sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_completed_five_hour_recording_retains_all_fixes_and_metadata(self):
        end = self.started_at + 5 * 60 * 60 * 1000
        points = [self._point(second) for second in range(0, 5 * 60 * 60 + 1, 2)]
        response = self._post(self._payload(ended_at=end, points=points, end_reason="timeout"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        track = Track.objects.get(pk=response.json()["track_id"], owner=self.owner.user)
        self.assertTrue(response.json()["created"])
        self.assertEqual(track.point_count, 9001)
        self.assertEqual(track.duration_s, 18000)
        raw = bytes(track.original_gpx)
        self.assertEqual(sha256(raw).hexdigest(), track.source_sha256)
        root = ElementTree.fromstring(raw)
        namespaces = {"g": GPX_NAMESPACE, "r": RECORDING_NAMESPACE}
        fixes = root.findall("g:trk/g:trkseg/g:trkpt", namespaces)
        self.assertEqual(len(fixes), len(points))
        self.assertEqual(float(fixes[0].get("lat")), points[0]["latitude"])
        self.assertEqual(float(fixes[0].findtext("g:ele", namespaces=namespaces)), points[0]["altitude_m"])
        for name in ("accuracy_m", "altitude_wgs84_m", "vertical_accuracy_m", "battery_percent"):
            self.assertEqual(float(fixes[-1].findtext(f"g:extensions/r:{name}", namespaces=namespaces)), points[-1][name])
        self.assertEqual(
            root.findtext("g:metadata/g:extensions/r:recording/r:end_reason", namespaces=namespaces), "timeout",
        )

    def test_replay_conflict_and_single_fix_track(self):
        payload = self._payload(points=[self._point(1)], end_reason="manual")
        response = self._post(payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._post(payload).json(), {"track_id": response.json()["track_id"], "created": False})
        conflict = self._post({**payload, "end_reason": "car"})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json(), {"error": "track_conflict"})
        self.assertEqual(Track.objects.get().point_count, 1)

    def test_incomplete_or_invalid_requests_and_revoked_token(self):
        payload = self._payload()
        self.assertEqual(self._post(payload, "invalid").status_code, 401)
        invalid_payloads = [
            {key: value for key, value in payload.items() if key != "ended_at"},
            {**payload, "end_reason": "open"},
            {**payload, "ended_at": self.started_at - 1},
            {**payload, "points": []},
            {**payload, "points": [self._point(2), self._point(1)]},
            {**payload, "points": [self._point(4)]},
            {**payload, "points": [self._point(1, latitude=91)]},
            {**payload, "points": [self._point(1, vertical_accuracy_m=-3)]},
            {**payload, "points": [self._point(1, battery_percent=True)]},
        ]
        for invalid in invalid_payloads:
            self.assertEqual(self._post(invalid).status_code, 400)
        self.device.delete()
        self.assertEqual(self._post(payload).status_code, 401)
        self.assertFalse(Track.objects.exists())

    def test_inferred_drive_never_claims_an_own_vehicle(self):
        response = self._post(self._payload(end_reason="suspected_car"))
        self.assertEqual(response.status_code, 200)
        self._sign_in(self.owner)
        response = self.client.get(reverse("tracks:detail", args=[response.json()["track_id"]]))
        self.assertContains(response, "Vermutete Autofahrt ohne Bluetooth")
        self.assertNotContains(response, "Fahrt im eigenen Fahrzeug erkannt")

    def test_track_detail_and_download_are_owner_scoped(self):
        response = self._post(self._payload())
        self.assertEqual(response.status_code, 200)
        track_id = response.json()["track_id"]
        detail = reverse("tracks:detail", args=[track_id])
        original = reverse("tracks:original", args=[track_id])
        self._sign_in(self.other)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(original).status_code, 404)

        self._sign_in(self.owner)
        response = self.client.get(detail)
        self.assertContains(response, "Android-Aufzeichnung")
        self.assertContains(response, "Fahrt im eigenen Fahrzeug erkannt")
        response = self.client.get(original)
        self.assertEqual(response.headers["Content-Type"], "application/gpx+xml")
        self.assertIn("android-", response.headers["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), bytes(Track.objects.get(pk=track_id).original_gpx))

    @skipUnless(apps.is_installed("timeline"), "Timeline ist in diesem Lauf deaktiviert.")
    def test_timeline_preserves_tracks_alongside_diary_and_splits_time_gaps(self):
        response = self._post(self._payload(
            ended_at=self.started_at + 1000 * 1201,
            points=[self._point(1, latitude=49), self._point(1200, latitude=49.01)],
        ))
        self.assertEqual(response.status_code, 200)
        LocationDiaryPoint.objects.create(
            account=self.owner, point_id=uuid4(), recorded_at=START_AT + timedelta(minutes=5),
            latitude=49.1, longitude=9, accuracy=5,
        )
        self._sign_in(self.owner)
        response = self.client.get(reverse("timeline:overview"), {"tag": START_AT.date().isoformat()})
        self.assertContains(response, "timeline-source-tracks")
        self.assertContains(response, "timeline-source-diary")
        self.assertEqual(response.context["map_segments"], [
            [[49, 9.012346]], [[49.01, 9.012346]], [[49.1, 9]],
        ])
