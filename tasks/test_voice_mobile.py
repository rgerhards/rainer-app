"""Paired-device tests for voice capture and idempotent task creation."""
import json
from datetime import UTC, datetime, timedelta
import unittest
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from tasks.models import Task


@unittest.skipUnless(apps.is_installed("lunch"), "Mittagessen-Modul nicht installiert")
class VoiceMobileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from lunch.mobile import _digest
        from lunch.models import MobileDevice

        user = get_user_model().objects.create_user(username="voice-mobile")
        cls.account = Account.objects.create(user=user, module_keys=["tasks"])
        cls.token = "V" * 43
        cls.device = MobileDevice.objects.create(
            account=cls.account, account_epoch=cls.account.epoch, paired_at=timezone.now(),
            expires_at=timezone.now() + timedelta(days=1), token_digest=_digest("token", cls.token),
        )

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.voice_url = reverse("tasks:voice_mobile")
        self.save_url = reverse("tasks:voice_mobile_save")

    def _save(self, **overrides):
        payload = {
            "id": str(uuid4()), "title": "Milch kaufen", "due": "", "due_time": "",
            "remind_at": "", "reminder_mode": "off",
        }
        payload.update(overrides)
        return self.client.post(
            self.save_url, data=json.dumps(payload), content_type="application/json",
            headers=self.headers, secure=True,
        )

    @patch.dict("os.environ", VOICE_DIAGNOSTIC_TOKEN="x" * 40)
    @patch("tasks.voice.HTTPSConnection")
    def test_mobile_diagnostics_follow_paired_owner(self, connect):
        from .voice_debug import set_enabled, VoiceDebugRecord
        set_enabled(self.account.user, True)
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"text":"Test","task":{"titel":"Test"},"_trace":{"request":{},"response":{}}}'
        headers = {**self.headers, "X-Recorded-At": str(int(timezone.now().timestamp() * 1000))}
        result = self.client.post(self.voice_url, data=b"Test", content_type="text/plain", headers=headers, secure=True)
        self.assertNotContains(result, "_trace")
        self.assertEqual(VoiceDebugRecord.objects.get().consent.owner, self.account.user)
        result = self.client.post(self.voice_url, data=b"audio", content_type="audio/mp4",
                                  headers={**headers, "X-Voice-Mode": "transcribe"}, secure=True)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(VoiceDebugRecord.objects.count(), 1)

    def test_audio_uses_recorded_berlin_day_and_is_csrf_exempt(self):
        recorded_at = int(datetime(2026, 12, 30, 23, 30, tzinfo=UTC).timestamp() * 1000)
        from zoneinfo import ZoneInfo
        expected_day = datetime(2026, 12, 31, 0, 30, tzinfo=ZoneInfo("Europe/Berlin")).date()
        with patch("tasks.voice.interpret", return_value=JsonResponse({"text": "Milch"})) as interpret:
            response = self.client.post(
                self.voice_url, data=b"audio fixture", content_type="audio/mp4",
                headers={**self.headers, "X-Recorded-At": str(recorded_at)}, secure=True,
            )
        self.assertEqual(response.status_code, 200)
        interpret.assert_called_once_with(b"audio fixture", "application/octet-stream", recorded_on=expected_day)

    def test_audio_transcribe_mode_returns_text_without_proposal(self):
        recorded_at = int(datetime(2026, 12, 30, 23, 30, tzinfo=UTC).timestamp() * 1000)
        from zoneinfo import ZoneInfo
        expected_day = datetime(2026, 12, 31, 0, 30, tzinfo=ZoneInfo("Europe/Berlin")).date()
        with patch("tasks.voice.interpret", return_value=JsonResponse({"text": "Milch kaufen"})) as interpret:
            response = self.client.post(
                self.voice_url, data=b"audio fixture", content_type="audio/mp4",
                headers={**self.headers, "X-Recorded-At": str(recorded_at), "X-Voice-Mode": "transcribe"},
                secure=True,
            )
        self.assertEqual(response.status_code, 200)
        interpret.assert_called_once_with(
            b"audio fixture", "application/octet-stream", recorded_on=expected_day, transcribe_only=True,
        )

    def test_text_proposal_is_utf8_and_limited_by_characters(self):
        recorded_at = int(datetime(2026, 12, 30, 23, 30, tzinfo=UTC).timestamp() * 1000)
        from zoneinfo import ZoneInfo
        expected_day = datetime(2026, 12, 31, 0, 30, tzinfo=ZoneInfo("Europe/Berlin")).date()
        text = "ä" * 500
        with patch("tasks.voice.interpret", return_value=JsonResponse({"text": text})) as interpret:
            response = self.client.post(
                self.voice_url, data=text.encode("utf-8"), content_type="text/plain; charset=utf-8",
                headers={**self.headers, "X-Recorded-At": str(recorded_at)}, secure=True,
            )
        self.assertEqual(response.status_code, 200)
        interpret.assert_called_once_with(text.encode("utf-8"), "text/plain", recorded_on=expected_day)

        too_long = self.client.post(
            self.voice_url, data=("ä" * 501).encode("utf-8"), content_type="text/plain; charset=utf-8",
            headers={**self.headers, "X-Recorded-At": str(recorded_at)}, secure=True,
        )
        self.assertEqual(too_long.status_code, 400)

    def test_duplicate_save_creates_one_task(self):
        request_id = str(uuid4())
        first = self._save(id=request_id)
        second = self._save(id=request_id)
        self.assertEqual(first.json(), {"ok": True})
        self.assertEqual(second.json(), {"ok": True})
        self.assertEqual(Task.objects.filter(owner=self.account.user, title="Milch kaufen").count(), 1)

    def test_reviewed_repeat_interval(self):
        for invalid in ("-1", "36501", None, True, "2.5"):
            self.assertEqual(self._save(repeat_days=invalid).status_code, 400)
        self.assertEqual(self._save(repeat_days="1").status_code, 200)
        self.assertEqual(Task.objects.get(owner=self.account.user).repeat_days, 1)

    def test_invalid_form_is_rejected_without_receipt_or_task(self):
        response = self._save(title="")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())
        self.assertFalse(Task.objects.filter(owner=self.account.user).exists())

    def test_revoked_device_is_rejected(self):
        self.device.delete()
        self.assertEqual(self._save().status_code, 401)
        response = self.client.post(
            self.voice_url, data=b"audio", content_type="application/octet-stream",
            headers={**self.headers, "X-Recorded-At": "1798673400000"}, secure=True,
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
