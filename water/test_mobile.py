import json
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from water.models import Reading, WaterMeter
from water.mobile import TICKET_SALT, _ticket

if "lunch" in settings.INSTALLED_APPS:
    from lunch.mobile import _digest
    from lunch.models import MobileDevice


JPEG = b"\xff\xd8\xffmock-image\xff\xd9"


@skipUnless("lunch" in settings.INSTALLED_APPS, "paired mobile support requires the optional lunch app")
class WaterMobileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="water-mobile")
        cls.account = Account.objects.create(user=cls.user)

    def setUp(self):
        self.api = Client(enforce_csrf_checks=True)
        self.token = "A" * 43
        self.device = self.pair(self.token)
        self.meter = WaterMeter.objects.create(owner=self.user, number="WM-1", installed_at=None,
                                               initial_value=Decimal("7.100"))

    def pair(self, token):
        return MobileDevice.objects.create(
            account=self.account, account_epoch=self.account.epoch,
            token_digest=_digest("token", token), expires_at=timezone.now(), paired_at=timezone.now(),
        )

    def test_previous_local_day_and_latest_offline_value(self):
        url = reverse("water:mobile_previous")
        self.assertEqual(self.api.post(url, secure=True).status_code, 401)
        headers = {"Authorization": f"Bearer {self.token}"}
        midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        for minutes, value in [(1500, "4"), (1400, "8"), (1, "9.010"), (0, "10.000")]:
            Reading.objects.create(owner=self.user, meter=self.meter,
                                   measured_at=midnight - timedelta(minutes=minutes), value=value)
        response = self.api.post(url, secure=True, headers=headers)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("23:59): 9,010 m³", response.json()["label"])
        self.assertEqual(response.json()["latest"]["value"], "10.000")
        self.meter.removed_at = midnight
        self.meter.save()
        WaterMeter.objects.create(owner=self.user, number="WM-2", installed_at=midnight)
        changed = self.api.post(url, secure=True, headers=headers).json()
        self.assertIn("keine Ablesung", changed["label"])
        self.assertIsNone(changed["latest"])

    def post_photo(self, image=JPEG, token=None):
        return self.api.post(
            reverse("water:mobile_photo"), image, content_type="image/jpeg", secure=True,
            headers={"Authorization": f"Bearer {token or self.token}"},
        )

    def confirm(self, ticket, token=None):
        return self.api.post(
            reverse("water:mobile_save_photo"), json.dumps({"ticket": ticket}), content_type="application/json",
            secure=True, headers={"Authorization": f"Bearer {token or self.token}"},
        )

    @patch("water.ocr.read_meter", return_value=Decimal("31.234"))
    def test_photo_confirmation_retries_idempotently(self, read_meter):
        response = self.post_photo()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["value"], "31.234")
        read_meter.assert_called_once_with(JPEG)
        saved = self.confirm(response.json()["ticket"])
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["value"], "31.234")
        repeated = self.confirm(response.json()["ticket"])
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["reading_id"], saved.json()["reading_id"])
        self.assertEqual(Reading.objects.count(), 1)
        self.assertEqual(Reading.objects.get().meter_id, self.meter.pk)

    @patch("water.ocr.read_meter", return_value=None)
    def test_auth_photo_limits_and_unreadable_result(self, read_meter):
        self.assertEqual(self.post_photo(token="B" * 43).status_code, 401)
        self.assertEqual(self.post_photo(image=b"not-jpeg").status_code, 400)
        self.assertEqual(self.post_photo(image=JPEG + b"x" * (2 * 1024 * 1024)).status_code, 400)
        response = self.post_photo()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"error": "unreadable"})

    @patch("water.ocr.read_meter", return_value=Decimal("31.234"))
    def test_lower_values_stale_ticket_and_other_device_are_rejected(self, read_meter):
        prior = Reading.objects.create(owner=self.user, meter=self.meter,
                                       measured_at=timezone.now() - timedelta(minutes=1), value="32.900")
        response = self.post_photo()
        self.assertEqual(self.confirm(response.json()["ticket"]).status_code, 409)
        prior.delete()

        response = self.post_photo()
        ticket = response.json()["ticket"]
        other_token = "C" * 43
        self.pair(other_token)
        self.assertEqual(self.confirm(ticket, token=other_token).status_code, 401)

        with patch("water.mobile.signing.loads", side_effect=signing.SignatureExpired("expired")):
            self.assertEqual(self.confirm(ticket).status_code, 400)

    def test_stale_meter_binding_is_rejected(self):
        now = timezone.now()
        ticket = _ticket(self.device, self.account, self.meter, now, "31.234")
        self.meter.removed_at = now - timedelta(seconds=1)
        self.meter.save(update_fields=["removed_at"])
        self.assertEqual(self.confirm(ticket).status_code, 409)
