from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .models import Reading, WaterMeter, WaterPhoto


class PhotoArchiveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.user = create(username="photo-owner")
        cls.account = Account.objects.create(user=cls.user)
        cls.other = create(username="other-photo-owner")
        Account.objects.create(user=cls.other)
        cls.meter = WaterMeter.objects.create(owner=cls.user, number="42")
        cls.photo = WaterPhoto.objects.create(
            owner=cls.user, meter=cls.meter, measured_at=timezone.now(), image=b"sample-jpeg",
            capture_id=uuid4(), detected_value=None,
        )
        cls.private_photo = WaterPhoto.objects.create(
            owner=cls.other, measured_at=timezone.now(), image=b"private",
            capture_id=uuid4(), detected_value="999.500",
        )

    def setUp(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def photo_url(self, name="reading_photo", pk=None):
        return reverse(f"water:{name}", args=[pk or self.photo.pk])

    def test_reference_in_form_and_photo(self):
        yesterday = timezone.localtime(self.photo.measured_at).replace(hour=12) - timedelta(days=1)
        Reading.objects.create(owner=self.user, meter=self.meter, measured_at=yesterday, value="8.005")
        for url in (reverse("water:create"), self.photo_url()):
            self.assertContains(self.client.get(url), "8,005 m³")

    def test_owner_can_find_unreadable_photo_and_open_original(self):
        self.assertContains(self.client.get(reverse("water:overview")), "Ablesefotos")
        archive = self.client.get(reverse("water:photo_archive"))
        self.assertContains(archive, "Zählerstand offen")
        self.assertContains(archive, self.photo_url())
        self.assertNotContains(archive, self.photo_url(pk=self.private_photo.pk))
        self.assertContains(self.client.get(self.photo_url()), "Zählerstand speichern")
        original = self.client.get(self.photo_url("reading_photo_image"))
        self.assertEqual(original.headers["Content-Type"], "image/jpeg")
        self.assertIn("no-store", original.headers["Cache-Control"])
        self.assertEqual(original.content, self.photo.image)

    def test_other_accounts_cannot_view_complete_or_delete_photo(self):
        for name in ("reading_photo", "reading_photo_image", "delete_reading_photo"):
            self.assertEqual(self.client.get(self.photo_url(name, self.private_photo.pk)).status_code, 404)
        for name in ("reading_photo", "delete_reading_photo"):
            self.assertEqual(self.client.post(self.photo_url(name, self.private_photo.pk), {"value": "1"}).status_code, 404)
        self.assertTrue(WaterPhoto.objects.filter(pk=self.private_photo.pk).exists())

    def test_manual_value_can_be_entered_or_corrected_without_losing_photo(self):
        WaterPhoto.objects.filter(pk=self.photo.pk).update(detected_value="12.344")
        self.assertContains(self.client.get(self.photo_url()), "12,344")
        self.assertContains(self.client.post(self.photo_url(), {"value": "-1"}), "Zählerstand speichern")
        self.assertFalse(Reading.objects.exists())
        self.assertRedirects(self.client.post(self.photo_url(), {"value": "12,345"}), self.photo_url())
        self.photo.refresh_from_db()
        reading = self.photo.reading
        self.assertEqual(reading.value, Decimal("12.345"))
        self.assertEqual(reading.measured_at, self.photo.measured_at)
        self.assertEqual(reading.meter_id, self.meter.pk)
        edit = reverse("water:edit", args=[reading.pk])
        self.assertContains(self.client.get(self.photo_url()), edit)
        self.assertContains(self.client.get(edit), self.photo_url())

    def test_deleting_photo_preserves_saved_reading(self):
        reading = Reading.objects.create(
            owner=self.user, meter=self.meter, measured_at=self.photo.measured_at, value="42.001",
        )
        WaterPhoto.objects.filter(pk=self.photo.pk).update(reading=reading)
        url = self.photo_url("delete_reading_photo")
        self.assertContains(self.client.get(url), "Die zugehörige Ablesung bleibt erhalten.")
        self.assertTrue(WaterPhoto.objects.filter(pk=self.photo.pk).exists())
        self.assertRedirects(self.client.post(url), reverse("water:photo_archive"))
        self.assertFalse(WaterPhoto.objects.filter(pk=self.photo.pk).exists())
        self.assertTrue(Reading.objects.filter(pk=reading.pk).exists())
