from datetime import date

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from core.tests.profiles import full_account
from core.models import AppConfiguration

KEY = "AAPTxy1-abc_DEF.123"


class AppSettingsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = full_account(manages_installation=True, user=get_user_model().objects.create_user(username="person"))

    def sign_in(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def test_requires_login(self):
        response = self.client.get(reverse("app_settings"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AppConfiguration.objects.exists())

    def test_key_is_stored_in_plain_text_and_can_be_removed(self):
        self.sign_in()
        page = self.client.get(reverse("app_settings"))
        self.assertContains(page, "Ohne Esri-Schlüssel")
        self.assertContains(page, f'href="{reverse("app_settings")}" aria-current="page"')
        response = self.client.post(reverse("app_settings"), {"esri_api_key": f"  {KEY} "})
        self.assertRedirects(response, reverse("app_settings"))
        self.assertEqual(AppConfiguration.objects.get(pk=1).esri_api_key, KEY)
        self.assertContains(self.client.get(reverse("app_settings")), "hochauflösende Luftbilder von Esri")
        self.client.post(reverse("app_settings"), {"esri_api_key": ""})
        self.assertEqual(AppConfiguration.objects.get(pk=1).esri_api_key, "")
        self.assertEqual(AppConfiguration.objects.count(), 1)

    def test_rejects_keys_that_could_break_tile_urls(self):
        self.sign_in()
        response = self.client.post(reverse("app_settings"), {"esri_api_key": 'abc"><script>'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "darf nur Buchstaben")
        self.assertFalse(AppConfiguration.objects.exists())

    def test_expiry_can_be_edited_and_does_not_follow_the_old_key(self):
        self.sign_in()
        settings_url = reverse("app_settings")
        existing_expiry = date(2027, 12, 23)
        AppConfiguration.objects.create(pk=1, esri_api_key=KEY, esri_expires_on=existing_expiry)

        updated_expiry = date(2027, 12, 24)
        self.client.post(settings_url, {"esri_api_key": KEY, "esri_expires_on": updated_expiry.isoformat()})
        self.assertEqual(AppConfiguration.current().esri_expires_on, updated_expiry)

        self.client.post(settings_url, {"esri_api_key": "replacement", "esri_expires_on": updated_expiry.isoformat()})
        self.assertEqual(AppConfiguration.current().esri_api_key, "replacement")
        self.assertIsNone(AppConfiguration.current().esri_expires_on)

        self.client.post(settings_url, {"esri_api_key": "third-key", "esri_expires_on": existing_expiry.isoformat()})
        self.assertEqual(AppConfiguration.current().esri_expires_on, existing_expiry)
        self.client.post(settings_url, {"esri_api_key": "", "esri_expires_on": existing_expiry.isoformat()})
        self.assertIsNone(AppConfiguration.current().esri_expires_on)

    def test_map_control_carries_the_key_only_when_configured(self):
        context = {"control_id": "c", "name": "n", "describedby": "p"}
        self.assertNotIn("data-esri-key", render_to_string("map_background.html", context))
        AppConfiguration.objects.create(pk=1, esri_api_key=KEY)
        self.assertIn(f'data-esri-key="{KEY}"', render_to_string("map_background.html", context))
