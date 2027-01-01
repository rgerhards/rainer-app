import os
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from core.tests.profiles import full_account
from .models import CapturedWeight


class CaptureViewTests(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()})
        env.start()
        self.addCleanup(env.stop)
        self.user = get_user_model().objects.create_user("scale")
        self.account = full_account(user=self.user)
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()
        self.data = {"kilograms": "82,4", "tare_grams": "100", "measured_at": timezone.now().isoformat(), "client_id": str(uuid4())}

    def test_confirm_without_google_and_replay(self):
        url = reverse("health:capture")
        response = self.client.get(url, secure=True)
        self.assertContains(response, "Waage fotografieren")
        self.assertContains(response, "bleibt in der App")
        self.assertFalse(CapturedWeight.objects.exists())
        for _ in range(2):
            self.assertEqual(self.client.post(url, self.data, secure=True).status_code, 302)
        self.assertEqual(CapturedWeight.objects.count(), 1)
        self.assertContains(self.client.get(url, secure=True), "82,3")
        self.assertContains(self.client.get(reverse("health:overview"), secure=True), "82,3")
        self.assertContains(self.client.get(reverse("health:measurements"), secure=True), "In der App gespeichert")
        self.assertContains(self.client.post(url, {**self.data, "kilograms": "0"}, secure=True), "Ungültiges Gewicht")
        self.assertEqual(CapturedWeight.objects.count(), 1)

    def test_tare_is_personal_and_applies_only_to_new_readings(self):
        url = reverse("health:capture")
        response = self.client.get(url, secure=True)
        self.assertEqual(response.context["tare_grams"], 100)
        fields = {"action": "tare", "tare_grams": "0", "tare_version": "0"}
        self.assertEqual(self.client.post(url, fields, secure=True).status_code, 302)
        self.assertEqual(self.client.get(url, secure=True).context["tare_grams"], 0)
        self.assertTrue(self.client.post(url, {**fields, "tare_grams": "150"}, secure=True).context["error"])
        self.assertEqual(self.client.post(url, self.data, secure=True).status_code, 302)
        self.assertContains(self.client.get(url, secure=True), "82,3")
        invalid = {**self.data, "kilograms": "0.1"}
        self.assertContains(self.client.post(url, invalid, secure=True), "Ungültiges Gewicht")

    @skipUnless("lunch" in settings.INSTALLED_APPS, "Mobile pairing requires lunch")
    def test_device_sync_and_conflict(self):
        from lunch.mobile import _digest
        from lunch.models import MobileDevice

        token = "x" * 43
        device = MobileDevice.objects.create(
            account=self.account, account_epoch=self.account.epoch, token_digest=_digest("token", token),
            expires_at=timezone.now(), paired_at=timezone.now(),
        )
        api = Client(enforce_csrf_checks=True, HTTP_AUTHORIZATION="Bearer " + token)
        url = reverse("health:mobile_weight")
        self.assertEqual(self.client.get(url, secure=True).status_code, 401)
        self.assertIsNone(api.get(url, secure=True).json()["kilograms"])
        for _ in range(2):
            response = api.post(url, self.data, content_type="application/json", secure=True)
            self.assertFalse(response.json()["exported"])
        self.assertEqual(CapturedWeight.objects.count(), 1)
        self.assertEqual(api.get(url, secure=True).json()["kilograms"], "82.300")
        for value, status in (("84", 409), ("NaN", 400), ("0", 400), ("-1", 400)):
            response = api.post(url, {**self.data, "kilograms": value}, content_type="application/json", secure=True)
            self.assertEqual(response.status_code, status)
        settings = {"tare_grams": 250, "tare_version": 0}
        changed = api.post(url, settings, content_type="application/json", secure=True)
        self.assertEqual(changed.json(), {"tare_grams": 250, "tare_version": 1})
        self.assertEqual(api.get(url, secure=True).json()["tare_grams"], 250)
        stale = api.post(url, {**settings, "tare_grams": 500}, content_type="application/json", secure=True)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(api.post(url, self.data, content_type="application/json", secure=True).status_code, 200)
        device.delete()
        self.assertEqual(api.post(url, self.data, content_type="application/json", secure=True).status_code, 401)
