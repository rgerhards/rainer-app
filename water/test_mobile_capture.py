from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Account

from .models import Reading, WaterMeter, WaterPhoto

if "lunch" in settings.INSTALLED_APPS:
    from lunch.mobile import _digest
    from lunch.models import MobileDevice


def _jpeg(colour):
    output = BytesIO()
    Image.new("RGB", (120, 80), colour).save(output, "JPEG")
    return output.getvalue()


@skipUnless("lunch" in settings.INSTALLED_APPS, "paired mobile support requires the optional lunch app")
class WaterMobileCaptureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.owner = user.objects.create_user(username="photo-capture-owner")
        cls.other = user.objects.create_user(username="photo-capture-other")
        cls.meter = WaterMeter.objects.create(owner=cls.owner, number="WM-1", initial_value="31.000")
        cls.token = "M" * 43
        cls.other_token = "N" * 43
        for owner, token in ((cls.owner, cls.token), (cls.other, cls.other_token)):
            account = Account.objects.create(user=owner)
            MobileDevice.objects.create(
                account=account, account_epoch=account.epoch, token_digest=_digest("token", token),
                expires_at=timezone.now(), paired_at=timezone.now(),
            )

    def setUp(self):
        self.api = Client(enforce_csrf_checks=True)
        self.capture_id = str(uuid4())
        self.jpeg = _jpeg("white")

    def upload(self, *, token=None, jpeg=None, legacy=False):
        headers = {"Authorization": f"Bearer {token or self.token}"}
        if not legacy:
            headers["X-Water-Capture"] = self.capture_id
        return self.api.post(reverse("water:mobile_photo"), self.jpeg if jpeg is None else jpeg,
                             content_type="image/jpeg", secure=True, headers=headers)

    def save(self, ticket, value, *, token=None, **extras):
        return self.api.post(
            reverse("water:mobile_save_photo"), {"ticket": ticket, "value": value, **extras},
            content_type="application/json", secure=True, headers={"Authorization": f"Bearer {token or self.token}"},
        )

    @patch("water.ocr.read_meter", return_value=None)
    def test_unreadable_capture_is_archived_and_can_be_completed_manually(self, read_meter):
        response = self.upload()
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertIsNone(result["value"])
        self.assertTrue(result["has_meter"])
        first = WaterPhoto.objects.get(owner=self.owner)
        self.assertEqual(bytes(first.image), self.jpeg)
        self.assertIsNone(first.reading_id)
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload(jpeg=_jpeg("black")).status_code, 409)
        self.assertEqual(WaterPhoto.objects.count(), 1)
        read_meter.assert_called_once_with(self.jpeg)
        self.assertEqual(self.save(result["ticket"], "31.010", token=self.other_token).status_code, 401)

        saved = self.save(result["ticket"], "31,010")
        retry = self.save(result["ticket"], "31.010")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(retry.json()["reading_id"], saved.json()["reading_id"])
        self.assertEqual(self.save(result["ticket"], "31.020").status_code, 409)
        first.refresh_from_db()
        self.assertEqual(first.reading.value, Decimal("31.010"))
        self.assertIsNone(first.detected_value)
        self.assertEqual(first.reading.measured_at, first.measured_at)
        self.assertEqual(Reading.objects.count(), 1)
        self.assertEqual(first.reading.extras, [])
        self.assertEqual(first.reading.note, "")

    @patch("water.ocr.read_meter", return_value=Decimal("31.010"))
    def test_consumers_note_and_retries_preserve_confirmed_details(self, read_meter):
        ticket = self.upload().json()["ticket"]
        details = dict(pool=True, cistern=False, watering=True, note="  Büro & Garten\nPool  ")
        saved = self.save(ticket, "31,011", **details)
        self.assertEqual(saved.status_code, 200)
        for retry in (details, {}, {"watering": True}):
            self.assertEqual(self.save(ticket, "31.011", **retry).json(), saved.json())
        for conflict in ({"pool": False}, {"cistern": True}, {"watering": False}, {"note": "Geändert"}):
            with self.subTest(conflict=conflict):
                result = self.save(ticket, "31.011", **conflict)
                self.assertEqual(result.status_code, 409)
                self.assertEqual(result.json(), {"error": "reading_conflict"})
        reading = Reading.objects.get()
        self.assertEqual(reading.extras, ["Pool", "Gießen"])
        self.assertEqual(reading.note, "Büro & Garten\nPool")

    @patch("water.ocr.read_meter", return_value=None)
    def test_details_are_strict_and_invalid_confirmation_can_be_retried(self, read_meter):
        ticket = self.upload().json()["ticket"]
        for invalid in ({"pool": 1}, {"watering": "false"}, {"cistern": None},
                        {"note": False}, {"note": "a\x00b"}, {"note": "x" * 2001}):
            with self.subTest(invalid=invalid):
                result = self.save(ticket, "31.010", **invalid)
                self.assertEqual(result.status_code, 400)
                self.assertEqual(result.json(), {"error": "invalid_extras"})
        self.assertEqual(self.save(ticket, "31.010", owner_id=self.other.pk).status_code, 400)
        self.assertFalse(Reading.objects.exists())
        self.assertIsNone(WaterPhoto.objects.get().reading_id)
        note = "💧" * 2000
        self.assertEqual(self.save(ticket, "31.010", cistern=True, note=note).status_code, 200)
        reading = Reading.objects.get()
        self.assertEqual(reading.extras, ["Zisterne"])
        self.assertEqual(reading.note, note)

    @patch("water.ocr.read_meter", return_value=Decimal("31.010"))
    def test_correction_respects_decimal_and_neighbor_bounds(self, read_meter):
        result = self.upload().json()
        self.assertEqual(result["value"], "31.010")
        ticket = result["ticket"]
        for invalid in ("31.0123", None, 31.52, "-99", "1e2"):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.save(ticket, invalid).json(), {"error": "invalid_value"})
        self.assertEqual(self.save(ticket, "30.990").json(), {"error": "value_conflict"})
        capture = WaterPhoto.objects.get(owner=self.owner)
        following = Reading.objects.create(
            owner=self.owner, meter=self.meter, measured_at=capture.measured_at + timedelta(minutes=1), value="31.060",
        )
        self.assertEqual(self.save(ticket, "31.100").status_code, 409)
        self.assertEqual(self.save(ticket, "31.055").status_code, 200)
        capture.refresh_from_db()
        self.assertEqual(capture.reading.value, Decimal("31.055"))
        self.assertEqual(capture.detected_value, Decimal("31.010"))
        following.refresh_from_db()
        self.assertEqual(following.value, Decimal("31.060"))

    @patch("water.ocr.read_meter", return_value=None)
    def test_legacy_unreadable_and_upload_without_meter_are_archived(self, read_meter):
        self.assertEqual(self.upload(legacy=True).status_code, 422)
        self.assertIsNone(WaterPhoto.objects.get(owner=self.owner).detected_value)
        response = self.upload(token=self.other_token)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertFalse(result["has_meter"])
        self.assertIsNone(WaterPhoto.objects.get(owner=self.other).meter_id)
        self.assertEqual(self.save(result["ticket"], "1.000", token=self.other_token).status_code, 409)

        new_meter = WaterMeter.objects.create(owner=self.other, number="WM-2")
        self.assertTrue(self.upload(token=self.other_token).json()["has_meter"])
        self.assertEqual(self.save(result["ticket"], "1.000", token=self.other_token).status_code, 200)
        self.assertEqual(WaterPhoto.objects.get(owner=self.other).meter_id, new_meter.pk)

    @patch("water.ocr.read_meter", side_effect=ValueError("not recognized"))
    def test_large_camera_picture_survives_decoder_failure(self, read_meter):
        image = Image.effect_noise((1800, 1800), 95)
        raw = BytesIO()
        image.save(raw, "JPEG", quality=96)
        jpeg = raw.getvalue()
        self.assertGreater(len(jpeg), 2 * 1024 * 1024)
        result = self.upload(jpeg=jpeg)
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(result.json()["value"])
        self.assertEqual(bytes(WaterPhoto.objects.get().image), jpeg)
        self.assertEqual(self.save(result.json()["ticket"], "32,000").status_code, 200)
