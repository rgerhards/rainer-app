import base64
import json
import os
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from unittest import skipUnless
from uuid import uuid4

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.tests.profiles import full_account

from .google import data_cipher
from .models import ScalePhoto
from .photos import MAX_BYTES, cleanup


class ScalePhotoTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()})
        environment.start()
        self.addCleanup(environment.stop)
        self.owner = get_user_model().objects.create_user("photo-owner")
        self.other = get_user_model().objects.create_user("photo-other")
        self.account = self.login(self.owner)
        self.at = timezone.now() - timedelta(minutes=1)
        image = Image.new("RGB", (80, 60), "gray")
        exif = Image.Exif()
        exif[270] = "Private test description"
        stream = BytesIO()
        image.save(stream, format="JPEG", exif=exif)
        self.capture = {
            "client_id": str(uuid4()), "measured_at": self.at.isoformat(),
            "photo": base64.b64encode(stream.getvalue()).decode(),
            "detected": "82.250", "confirmed": "82,25",
            "crop": [8, 10, 25, 30], "version": "2", "reason": "",
        }

    def login(self, user):
        account = full_account(user=user)
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        return account

    def upload(self, **overrides):
        return self.client.post(
            reverse("health:photo_upload"), json.dumps(self.capture | overrides),
            content_type="application/json", secure=True,
        )

    def test_keeps_separately_encrypted_frame_and_crop_without_exif(self):
        self.assertEqual(self.upload().json(), {"saved": True})
        self.assertEqual(self.upload().json(), {"saved": True})
        record = ScalePhoto.objects.get()
        self.assertEqual(record.expires_at, self.at + timedelta(days=3))
        self.assertNotIn(b"82.25", bytes(record.encrypted_payload))
        url = reverse("health:photo_image", args=[record.pk])
        for suffix, size in (("", (80, 60)), ("?ausschnitt=1", (25, 30))):
            response = self.client.get(url + suffix, secure=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["Cache-Control"])
            with Image.open(BytesIO(response.content)) as image:
                self.assertEqual(image.size, size)
                self.assertFalse(image.getexif())
        self.assertEqual(self.upload(confirmed="82.251").status_code, 409)

    def test_failure_then_zoom_and_confirmation_retains_diagnostic_photo(self):
        self.assertEqual(self.upload(detected="", confirmed="", crop=None, reason="Keine Anzeige").status_code, 200)
        self.assertEqual(self.upload(confirmed="", crop=[2, 4, 20, 20]).status_code, 200)
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload(confirmed="", crop=[2, 4, 20, 20]).status_code, 200)
        record = ScalePhoto.objects.get()
        self.assertEqual(record.expires_at, self.at + timedelta(days=30))
        self.assertEqual(record.get_details()["initial_reason"], "Keine Anzeige")
        self.assertEqual(record.get_details()["confirmed"], "82.25")
        with Image.open(BytesIO(data_cipher().decrypt(bytes(record.encrypted_crop)))) as image:
            self.assertEqual(image.size, (25, 30))

    def test_incomplete_placeholder_followed_by_success_uses_short_retention(self):
        response = self.upload(detected="", confirmed="", crop=None, reason="Erkennung nicht abgeschlossen.")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.upload().status_code, 200)
        record = ScalePhoto.objects.get()
        self.assertEqual(record.expires_at, self.at + timedelta(days=3))
        self.assertEqual(record.get_details()["initial_reason"], "")

    @skipUnless("lunch" in settings.INSTALLED_APPS, "Mobile pairing requires lunch")
    def test_mobile_upload_accepts_full_size_and_requires_a_paired_device(self):
        from lunch.mobile import _digest
        from lunch.models import MobileDevice

        token = "z" * 43
        device = MobileDevice.objects.create(
            account=self.account, account_epoch=self.account.epoch, token_digest=_digest("token", token),
            expires_at=timezone.now(), paired_at=timezone.now(),
        )
        raw = base64.b64decode(self.capture["photo"]).ljust(MAX_BYTES, b"\0")
        payload = self.capture | {"photo": base64.b64encode(raw).decode()}
        client = Client(enforce_csrf_checks=True, HTTP_AUTHORIZATION=f"Bearer {token}")
        url = reverse("health:mobile_photo")
        self.assertEqual(client.post(url, payload, secure=True, content_type="application/json").status_code, 200)
        device.delete()
        self.assertEqual(client.post(url, payload, secure=True, content_type="application/json").status_code, 401)

    def test_owner_can_protect_release_or_delete_and_other_users_cannot_access(self):
        self.assertEqual(self.upload().status_code, 200)
        record = ScalePhoto.objects.get()
        manage = reverse("health:photo_manage", args=[record.pk])
        self.assertRedirects(
            self.client.post(manage, {"action": "pin"}, secure=True),
            reverse("health:photo_archive"), fetch_redirect_response=False,
        )
        self.assertEqual(cleanup(self.at + timedelta(days=4), apply=True), 0)
        self.assertEqual(self.client.post(manage, {"action": "unpin"}, secure=True).status_code, 302)
        self.assertEqual(cleanup(self.at + timedelta(days=4)), 1)
        self.assertEqual(self.client.get(manage, secure=True).status_code, 200)
        self.assertEqual(self.client.post(manage, {"action": "delete"}, secure=True).status_code, 302)
        record.refresh_from_db()
        self.assertIsNone(record.encrypted_photo)
        self.assertIsNone(record.encrypted_crop)
        self.assertEqual(self.upload().status_code, 409)

        self.assertEqual(self.upload(client_id=str(uuid4())).status_code, 200)
        active = ScalePhoto.objects.get(expires_at__isnull=False)
        self.login(self.other)
        self.assertEqual(self.client.get(reverse("health:photo_image", args=[active.pk]), secure=True).status_code, 404)
        self.assertEqual(self.client.post(
            reverse("health:photo_manage", args=[active.pk]), {"action": "pin"}, secure=True,
        ).status_code, 404)

    def test_cleanup_and_malformed_payload(self):
        self.assertEqual(self.upload(crop=[8, 10, 100, 30]).status_code, 400)
        self.assertEqual(self.upload(photo="invalid JPEG").status_code, 400)
        self.assertEqual(self.upload(confirmed="82.3").status_code, 200)
        self.assertEqual(ScalePhoto.objects.get().expires_at, self.at + timedelta(days=30))
        self.assertEqual(cleanup(self.at + timedelta(days=31), apply=True), 1)
        record = ScalePhoto.objects.get()
        self.assertEqual(bytes(record.encrypted_payload), b"")
        self.assertIsNone(record.encrypted_photo)
        self.assertIsNone(record.encrypted_crop)
