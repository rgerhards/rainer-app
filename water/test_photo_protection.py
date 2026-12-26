from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .models import Reading, WaterMeter, WaterPhoto


class PhotoProtectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="photo-protection")
        cls.account = Account.objects.create(user=cls.user)
        meter = WaterMeter.objects.create(owner=cls.user, number="100")
        cls.photo = WaterPhoto.objects.create(
            owner=cls.user, meter=meter, measured_at=timezone.now(), image=b"sample-jpeg", capture_id=uuid4(),
        )
        cls.archive = reverse("water:photo_archive")
        cls.detail = reverse("water:reading_photo", args=[cls.photo.pk])
        cls.protect = reverse("water:pin_reading_photo", args=[cls.photo.pk])
        cls.delete = reverse("water:delete_reading_photo", args=[cls.photo.pk])

    def setUp(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_protect_an_open_photo_and_release_it_without_recording_a_value(self):
        self.assertNotContains(self.client.get(self.archive, {"belege": "1"}), self.detail)
        for _ in range(2):
            self.assertRedirects(self.client.post(self.protect, {"pinned": "1"}), self.detail)
        filtered = self.client.get(self.archive, {"belege": "1"})
        self.assertContains(filtered, self.detail)
        self.assertContains(filtered, "Beweisfoto · dauerhaft geschützt")
        self.assertNotContains(self.client.get(self.detail), self.delete)
        self.assertRedirects(self.client.post(self.delete), self.detail)
        self.photo.refresh_from_db()
        self.assertTrue(self.photo.pinned)
        self.assertEqual(self.photo.image, b"sample-jpeg")
        self.assertRedirects(self.client.post(self.protect, {"pinned": "0"}), self.detail)
        self.assertContains(self.client.get(self.detail), self.delete)
        self.assertNotContains(self.client.get(self.archive, {"belege": "1"}), self.detail)
        self.assertFalse(Reading.objects.exists())

    def test_protection_is_owner_only_and_requires_explicit_post(self):
        self.assertEqual(self.client.get(self.protect).status_code, 405)
        self.assertEqual(self.client.post(self.protect, {"pinned": "invalid"}).status_code, 400)
        other = get_user_model().objects.create_user(username="other-photo-protection")
        private = WaterPhoto.objects.create(
            owner=other, measured_at=timezone.now(), image=b"private", capture_id=uuid4(), pinned=True,
        )
        url = reverse("water:pin_reading_photo", args=[private.pk])
        self.assertEqual(self.client.post(url, {"pinned": "0"}).status_code, 404)
        self.assertNotContains(self.client.get(self.archive, {"belege": "1"}),
                               reverse("water:reading_photo", args=[private.pk]))
        private.refresh_from_db()
        self.assertTrue(private.pinned)

    def test_confirm_with_extras_and_show_explained_consumption(self):
        self.assertContains(self.client.get(self.detail), "Zusatzverbraucher")
        data = {"value": "32,178", "pool": "on", "watering": "on", "note": "x" * 2001}
        self.assertEqual(self.client.post(self.detail, data).status_code, 200)
        self.assertFalse(Reading.objects.exists())
        data["note"] = "Garten & Terrasse"
        self.assertRedirects(self.client.post(self.detail, data), self.detail)
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.reading.extras, ["Pool", "Gießen"])
        self.assertEqual(self.photo.reading.note, data["note"])
        self.assertContains(self.client.get(self.detail), "Zusatzverbrauch durch Pool, Gießen vermerkt.")
        with patch("water.views.plan", return_value={self.photo.pk: "Mehrverbrauch"}):
            archive = self.client.get(self.archive)
        self.assertContains(archive, "Mehrverbrauch erklärt")
        self.assertContains(archive, "Garten &amp; Terrasse")
        self.assertContains(archive, "Pool, Gießen")
