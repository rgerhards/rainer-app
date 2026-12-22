import os
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from .models import Vaccination


class VaccinationTests(TestCase):
    def setUp(self):
        keys = patch.dict(os.environ, GOOGLE_HEALTH_FERNET_KEYS=Fernet.generate_key().decode())
        keys.start()
        self.addCleanup(keys.stop)
        self.owner = get_user_model().objects.create_user("person")
        account = Account.objects.create(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        self.add_url = reverse("health:vaccination_add")
        self.list_url = reverse("health:vaccinations")
        self.data = {"day": "2023-02-01", "target": "Tetanus"}

    def test_history_without_google(self):
        self.assertContains(self.client.get(reverse("health:overview"), secure=True), self.list_url)
        self.assertContains(self.client.get(self.list_url, secure=True), "Noch keine Impfungen")
        self.assertRedirects(self.client.post(self.add_url, self.data, secure=True), self.list_url)
        record = Vaccination.objects.get(owner=self.owner)
        self.assertNotIn(b"Tetanus", bytes(record.encrypted_payload))
        self.assertEqual(record.get_details()["day"], self.data["day"])
        self.client.post(self.add_url, {"day": "2020-01-02", "target": "Masern"}, secure=True)
        page = self.client.get(self.list_url, secure=True)
        self.assertLess(page.content.index(b"Tetanus"), page.content.index(b"Masern"))
        edit = reverse("health:vaccination_edit", args=[record.pk])
        self.assertContains(self.client.get(edit, secure=True), 'value="2023-02-01"')
        self.client.post(edit, {**self.data, "batch": "A-12", "note": "<Test>"}, secure=True)
        page = self.client.get(self.list_url, secure=True)
        self.assertContains(page, "Charge A-12")
        self.assertContains(page, "&lt;Test&gt;")
        remove = reverse("health:vaccination_delete", args=[record.pk])
        self.assertContains(self.client.get(remove, secure=True), "Tetanus")
        self.assertEqual(Vaccination.objects.count(), 2)
        self.assertRedirects(self.client.post(remove, secure=True), self.list_url)
        self.assertEqual(Vaccination.objects.get().get_details()["target"], "Masern")

    def test_other_account(self):
        other = get_user_model().objects.create_user("andere")
        record = Vaccination(owner=other)
        record.set_details(self.data)
        record.save()
        self.assertNotContains(self.client.get(self.list_url, secure=True), "Tetanus")
        for action in ("vaccination_edit", "vaccination_delete"):
            url = reverse("health:" + action, args=[record.pk])
            self.assertEqual(self.client.get(url, secure=True).status_code, 404)
            self.assertEqual(self.client.post(url, self.data, secure=True).status_code, 404)
        self.assertTrue(Vaccination.objects.filter(owner=other).exists())

    def test_unreadable_entry(self):
        record = Vaccination(owner=self.owner)
        record.set_details({**self.data, "day": "unbekannt"})
        record.save()
        page = self.client.get(self.list_url, secure=True, follow=True)
        self.assertContains(page, "Impfdaten können gerade nicht gelesen werden")

    def test_invalid_input_and_missing_key(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        for data in ({"target": " "}, {"day": ""}, {"day": tomorrow.isoformat()}):
            page = self.client.post(self.add_url, {**self.data, **data}, secure=True)
            self.assertTrue(page.context["form"].errors)
        with patch.dict(os.environ, GOOGLE_HEALTH_FERNET_KEYS=""):
            page = self.client.post(self.add_url, self.data, secure=True)
            self.assertContains(page, "nicht verschlüsselt")
        self.assertFalse(Vaccination.objects.exists())
