from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .models import Reading, WaterMeter, WaterPhoto
from .retention import cleanup, plan


class RetentionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="photos")
        self.meter = WaterMeter.objects.create(owner=self.user, number="42", photo=b"meter")
        self.now = timezone.localtime().replace(hour=12)
        self.today = self.now.date()

    def photo(self, age, value=None, **data):
        at = self.now - timedelta(days=age)
        fields = dict(owner=self.user, meter=self.meter, measured_at=at)
        reading = Reading.objects.create(**fields, value=value) if value is not None else None
        return WaterPhoto.objects.create(**fields, image=b"sample", capture_id=uuid4(), reading=reading, **data)

    def test_preview_expiry_and_evidence(self):
        old = self.photo(2000, 1)
        pinned = self.photo(2001, pinned=True)
        changed = self.photo(2002, 0)
        self.meter.installed_at = changed.measured_at
        self.meter.save()
        self.assertEqual(cleanup(self.today)["Abgelaufen"], 1)
        self.assertEqual(WaterPhoto.objects.count(), 3)
        cleanup(self.today, apply=True)
        self.assertSetEqual(set(WaterPhoto.objects.values_list("pk", flat=True)), {pinned.pk, changed.pk})
        self.assertTrue(Reading.objects.filter(pk=old.reading_id).exists())
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.photo, b"meter")
        self.assertEqual(cleanup(self.today, apply=True)["Abgelaufen"], 0)

    def test_month_and_high_use_even_when_explained(self):
        start = self.today.replace(day=1) - timedelta(days=800)
        age = (self.today - start.replace(day=1)).days
        for offset in range(10):
            self.photo(age-offset, Decimal(offset)/10)
        high = self.photo(age-10, 2)
        Reading.objects.filter(pk=high.reading_id).update(pool=True)
        last = self.photo(age-11, Decimal("2.1"))
        reasons = plan(self.user.pk, self.today)
        self.assertEqual(reasons[high.pk], "Mehrverbrauch")
        self.assertEqual(reasons[last.pk], "Monatsbeleg")
        cleanup(self.today, apply=True)
        self.assertEqual(WaterPhoto.objects.count(), 2)
        self.assertEqual(Reading.objects.count(), 12)

    def test_cache_bound_and_age(self):
        for _ in range(102):
            self.photo(31)
        fresh = self.photo(1)
        expired = self.photo(800)
        counts = cleanup(self.today, apply=True)
        self.assertEqual(counts["Trainingscache"], 100)
        self.assertTrue(WaterPhoto.objects.filter(pk=fresh.pk).exists())
        self.assertFalse(WaterPhoto.objects.filter(pk=expired.pk).exists())
        self.assertEqual(WaterPhoto.objects.count(), 100)

    def test_worker_only_once_per_day(self):
        with patch("core.management.commands.refresh_energy.refresh_gas_storage"), \
             patch("core.management.commands.refresh_energy.close_old_connections"), \
             patch("core.management.commands.refresh_energy.refresh_electricity"), \
             patch("core.management.commands.refresh_energy.time.sleep", side_effect=[None, KeyboardInterrupt]), \
             patch("water.retention.cleanup", return_value={}) as run:
            with self.assertRaises(KeyboardInterrupt):
                call_command("refresh_energy", watch=True)
            run.assert_called_once_with(self.today, apply=True)
