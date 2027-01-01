from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.conf import settings

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from core.tests.profiles import full_account

from .models import WeightTareSettings
from .weight_capture import get_tare, set_tare


class WeightTareTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("tare-owner")
        self.account = full_account(user=self.owner)

    def test_default_and_setting_are_account_specific(self):
        other = get_user_model().objects.create_user("tare-other")
        default = {"tare_grams": 100, "tare_version": 0}
        self.assertEqual(get_tare(self.owner), default)
        self.assertFalse(WeightTareSettings.objects.exists())
        self.assertEqual(set_tare(self.owner, tare_grams=0, tare_version=0), {
            "tare_grams": 0, "tare_version": 1,
        })
        self.assertEqual(get_tare(other), default)
        self.assertEqual(set_tare(self.owner, tare_grams=9999, tare_version=1), {
            "tare_grams": 9999, "tare_version": 2,
        })
        self.assertEqual(get_tare(self.owner), {"tare_grams": 9999, "tare_version": 2})

    def test_invalid_values_do_not_create_settings(self):
        for grams, version in ((-1, 0), (10000, 0), (True, 0), (100, -1), (100, False), (100, "0")):
            with self.subTest(grams=grams, version=version), self.assertRaises(ValidationError) as failure:
                set_tare(self.owner, tare_grams=grams, tare_version=version)
            self.assertEqual(failure.exception.code, "invalid_tare")
        self.assertFalse(WeightTareSettings.objects.exists())

    def test_stale_version_keeps_the_saved_value(self):
        current = set_tare(self.owner, tare_grams=350, tare_version=0)
        with self.assertRaises(ValidationError) as failure:
            set_tare(self.owner, tare_grams=500, tare_version=0)
        self.assertEqual(failure.exception.code, "conflict")
        self.assertEqual(get_tare(self.owner), current)

    @skipUnless("lunch" in settings.INSTALLED_APPS, "Mobile pairing requires lunch")
    def test_device_is_rechecked_before_writing(self):
        from lunch.models import MobileDevice

        now = timezone.now()
        device = MobileDevice.objects.create(
            account=self.account, account_epoch=self.account.epoch,
            token_digest="paired-token", paired_at=now, expires_at=now,
        )
        current = set_tare(self.owner, tare_grams=250, tare_version=0, device=device)
        self.account.epoch += 1
        self.account.save(update_fields=["epoch"])
        with self.assertRaises(ValidationError) as failure:
            set_tare(self.owner, tare_grams=500, tare_version=1, device=device)
        self.assertEqual(failure.exception.code, "unauthorized")
        self.assertEqual(get_tare(self.owner), current)


class ConcurrentWeightTareTests(TransactionTestCase):
    def test_simultaneous_first_updates_only_accept_one_version_zero(self):
        owner = get_user_model().objects.create_user("concurrent-tare-owner")
        full_account(user=owner)
        ready = Barrier(2, timeout=5)

        def update(grams):
            try:
                ready.wait()
                set_tare(owner, tare_grams=grams, tare_version=0)
            except ValidationError as error:
                return error.code
            finally:
                connections.close_all()
            return "saved"

        with ThreadPoolExecutor(max_workers=2) as workers:
            outcome = list(workers.map(update, (200, 300)))
        self.assertCountEqual(outcome, ["saved", "conflict"])
        settings = get_tare(owner)
        self.assertEqual(settings["tare_version"], 1)
        self.assertEqual(settings["tare_grams"], 200 if outcome[0] == "saved" else 300)
