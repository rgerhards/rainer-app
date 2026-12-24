import os
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .models import GoogleHealthConnection, JournalEntry


class JournalTests(TestCase):
    def setUp(self):
        self.key = Fernet.generate_key()
        keys = patch.dict(os.environ, GOOGLE_HEALTH_FERNET_KEYS=self.key.decode())
        keys.start()
        self.addCleanup(keys.stop)
        self.owner = self.sign_in("person")
        self.url = reverse("health:journal")
        self.data = {"at": "2025-02-11T13:42", "note": "Erste Beschwerden seit Mittag"}

    def sign_in(self, name):
        user = get_user_model().objects.create_user(name)
        account = Account.objects.create(user=user)
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        return user

    def test_journal_without_google_connection(self):
        self.assertFalse(GoogleHealthConnection.objects.exists())
        self.assertContains(self.client.get(reverse("health:overview"), secure=True), self.url)
        page = self.client.get(self.url, secure=True)
        self.assertContains(page, 'type="datetime-local"')
        self.assertFalse(JournalEntry.objects.exists())

        # Backdate the second saved entry to distinguish observation time from insertion order.
        later = {**self.data, "at": "2025-02-11T19:23", "note": "Abends mehr Beschwerden"}
        self.assertRedirects(self.client.post(self.url, later, secure=True), self.url)
        self.assertRedirects(self.client.post(self.url, self.data, secure=True), self.url)
        self.assertEqual(JournalEntry.objects.filter(owner=self.owner).count(), 2)
        page = self.client.get(self.url, secure=True)
        self.assertLess(page.content.index(b"Abends mehr Beschwerden"), page.content.index(b"Erste Beschwerden"))
        self.assertContains(page, "19:23")
        self.assertContains(page, "13:42")

    def test_encrypted_entry_can_be_edited_and_deleted(self):
        self.assertRedirects(self.client.post(self.url, self.data, secure=True), self.url)
        record = JournalEntry.objects.get(owner=self.owner)
        ciphertext = bytes(record.encrypted_payload)
        self.assertNotIn(self.data["note"].encode(), ciphertext)
        self.assertNotIn(b"2025-02-11", ciphertext)
        self.assertIn(self.data["note"].encode(), Fernet(self.key).decrypt(ciphertext))

        edit_url = reverse("health:journal_edit", args=[record.pk])
        remove_url = reverse("health:journal_delete", args=[record.pk])
        page = self.client.get(edit_url, secure=True)
        self.assertContains(page, self.data["note"])
        self.assertContains(page, 'value="2025-02-11T13:42"')
        data = {"at": "2025-02-11T13:37", "note": "Korrigierter Beginn <Test>"}
        self.assertRedirects(self.client.post(edit_url, data, secure=True), self.url)
        self.assertEqual(JournalEntry.objects.count(), 1)
        page = self.client.get(self.url, secure=True)
        self.assertContains(page, "Korrigierter Beginn &lt;Test&gt;")
        self.assertContains(page, "13:37")
        self.assertNotContains(page, self.data["note"])
        self.assertEqual(self.client.get(remove_url, secure=True).status_code, 200)
        self.assertTrue(JournalEntry.objects.filter(pk=record.pk).exists())
        self.assertRedirects(self.client.post(remove_url, secure=True), self.url)
        self.assertFalse(JournalEntry.objects.exists())

    def test_entry_is_accessible_only_to_its_owner(self):
        self.client.post(self.url, self.data, secure=True)
        record = JournalEntry.objects.get(owner=self.owner)
        self.sign_in("andere")
        self.assertNotContains(self.client.get(self.url, secure=True), self.data["note"])
        for action in ("journal_edit", "journal_delete"):
            with self.subTest(action=action):
                url = reverse(f"health:{action}", args=[record.pk])
                self.assertEqual(self.client.get(url, secure=True).status_code, 404)
                self.assertEqual(self.client.post(url, self.data, secure=True).status_code, 404)
        self.assertTrue(JournalEntry.objects.filter(owner=self.owner, pk=record.pk).exists())

    def test_invalid_entries_are_not_saved(self):
        future = timezone.localtime() + timedelta(days=1)
        for invalid in (
            {"note": " "},
            {"note": "a" * 4001},
            {"at": ""},
            {"at": "unbekannt"},
            {"at": future.strftime("%Y-%m-%dT%H:%M")},
        ):
            with self.subTest(field=next(iter(invalid))):
                page = self.client.post(self.url, {**self.data, **invalid}, secure=True)
                self.assertEqual(page.status_code, 200)
                self.assertTrue(page.context["form"].errors)
        self.assertFalse(JournalEntry.objects.exists())

    def test_login_is_required(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.data, secure=True).status_code, 302)
        self.assertFalse(JournalEntry.objects.exists())
