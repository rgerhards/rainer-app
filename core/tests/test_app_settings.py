from datetime import date
from unittest import mock, skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Account
from core.modules import enabled_modules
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


@skipUnless(
    apps.is_installed("lunch") and any(module.key == "timeline" for module in enabled_modules()),
    "Abfahrtsphase benötigt die Standorttagebuch-Module.",
)
class DepartureSettingsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.account = Account.objects.create(user=create(username="diary"), module_keys=["timeline"])
        cls.other = Account.objects.create(user=create(username="other"), module_keys=["timeline"])

    def setUp(self):
        self.settings_url = reverse("app_settings")
        self.save_url = reverse("save_departure_preferences")

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_existing_users_see_defaults_without_creating_preferences(self):
        from lunch.models import DeparturePreferences

        self.sign_in(self.account)
        page = self.client.get(self.settings_url)
        self.assertContains(page, "Abfahrtsphase im Standorttagebuch")
        form = page.context["departure_form"]
        self.assertIs(form["enabled"].value(), True)
        self.assertEqual(form["duration_minutes"].value(), 5)
        self.assertEqual(form["interval_seconds"].value(), 60)
        self.assertFalse(DeparturePreferences.objects.exists())

    def test_normal_user_can_save_and_disable_without_losing_values(self):
        from lunch.models import DeparturePreferences

        self.sign_in(self.account)
        values = {"duration_minutes": 8, "interval_seconds": 45}
        self.assertRedirects(self.client.post(self.save_url, {**values, "enabled": "on"}), self.settings_url)
        self.assertTrue(DeparturePreferences.objects.get(user=self.account.user).enabled)
        self.assertRedirects(self.client.post(self.save_url, values), self.settings_url)
        preferences = DeparturePreferences.objects.get(user=self.account.user)
        self.assertFalse(preferences.enabled)
        self.assertEqual(preferences.duration_minutes, 8)
        self.assertEqual(preferences.interval_seconds, 45)
        form = self.client.get(self.settings_url).context["departure_form"]
        self.assertEqual(form["duration_minutes"].value(), 8)
        self.assertEqual(form["interval_seconds"].value(), 45)

    def test_validation_and_account_isolation(self):
        from lunch.models import DeparturePreferences

        DeparturePreferences.objects.create(user=self.other.user, duration_minutes=12, interval_seconds=120)
        self.sign_in(self.account)
        page = self.client.post(self.save_url, {"duration_minutes": 16, "interval_seconds": 42})
        self.assertEqual(page.status_code, 400)
        self.assertEqual(set(page.context["departure_form"].errors), {"duration_minutes", "interval_seconds"})
        self.assertFalse(DeparturePreferences.objects.filter(user=self.account.user).exists())
        self.assertRedirects(self.client.post(self.save_url, {
            "user": self.other.user_id, "enabled": "on", "duration_minutes": 15, "interval_seconds": 30,
        }), self.settings_url)
        self.assertEqual(DeparturePreferences.objects.get(user=self.other.user).duration_minutes, 12)
        self.assertEqual(DeparturePreferences.objects.get(user=self.account.user).duration_minutes, 15)

    def test_requires_an_active_timeline_module(self):
        self.account.module_keys = []
        self.account.save(update_fields=["module_keys"])
        self.sign_in(self.account)
        self.assertNotContains(self.client.get(self.settings_url), "Abfahrtsphase im Standorttagebuch")
        self.assertEqual(self.client.post(self.save_url, {"duration_minutes": 5, "interval_seconds": 60}).status_code, 404)


@skipUnless("tasks" in {module.key for module in enabled_modules()}, "Benötigt das Aufgabenmodul.")
class VoiceDebugSettingsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.account = Account.objects.create(user=create(username="voice-person"), module_keys=["tasks"])
        cls.other = Account.objects.create(user=create(username="voice-other"), module_keys=["tasks"])

    def setUp(self):
        self.settings_url = reverse("app_settings")
        self.save_url = reverse("save_voice_debug")
        self.return_url = f"{self.settings_url}#aufgaben-ki-diagnose"

    def sign_in(self, client):
        client.force_login(self.account.user)
        session = client.session
        session["account_epoch"] = self.account.epoch
        session.save()

    def test_defaults_to_off_and_discloses_the_scope(self):
        from tasks.models import VoiceDebugConsent

        self.sign_in(self.client)
        with mock.patch.dict("os.environ", VOICE_DIAGNOSTIC_TOKEN=""):
            page = self.client.get(self.settings_url)
        self.assertContains(page, "Die Diagnose ist deaktiviert.")
        self.assertContains(page, "einschließlich")
        self.assertContains(page, "keine Audioaufnahmen")
        self.assertContains(page, "nach 30 Tagen")
        self.assertContains(page, "Der Diagnosedienst ist derzeit nicht eingerichtet.")
        self.assertFalse(VoiceDebugConsent.objects.exists())

    def test_enabling_and_disabling_only_affects_the_signed_in_account(self):
        from tasks.models import VoiceDebugConsent, VoiceDebugRecord

        other_consent = VoiceDebugConsent.objects.create(owner=self.other.user)
        other_record = VoiceDebugRecord.objects.create(consent=other_consent, encrypted_data=b"other")
        self.sign_in(self.client)
        response = self.client.post(self.save_url, {"action": "enable", "owner": self.other.user_id})
        self.assertRedirects(response, self.return_url)
        consent = VoiceDebugConsent.objects.get(owner=self.account.user)
        record = VoiceDebugRecord.objects.create(consent=consent, encrypted_data=b"own")
        with mock.patch.dict("os.environ", VOICE_DIAGNOSTIC_TOKEN="x" * 32):
            page = self.client.get(self.settings_url)
        self.assertContains(page, "Die Diagnose ist aktiviert.")
        self.assertNotContains(page, "Der Diagnosedienst ist derzeit nicht eingerichtet.")

        response = self.client.post(self.save_url, {"action": "disable", "owner": self.other.user_id})
        self.assertRedirects(response, self.return_url)
        self.assertFalse(VoiceDebugConsent.objects.filter(pk=consent.pk).exists())
        self.assertFalse(VoiceDebugRecord.objects.filter(pk=record.pk).exists())
        self.assertTrue(VoiceDebugConsent.objects.filter(pk=other_consent.pk).exists())
        self.assertTrue(VoiceDebugRecord.objects.filter(pk=other_record.pk).exists())

    def test_rejects_anonymous_get_invalid_action_and_missing_csrf(self):
        from tasks.models import VoiceDebugConsent

        self.assertEqual(self.client.post(self.save_url, {"action": "enable"}).status_code, 302)
        self.sign_in(self.client)
        self.assertEqual(self.client.get(self.save_url).status_code, 405)
        self.assertEqual(self.client.post(self.save_url, {"action": "unknown"}).status_code, 400)
        csrf_client = Client(enforce_csrf_checks=True)
        self.sign_in(csrf_client)
        self.assertEqual(csrf_client.post(self.save_url, {"action": "enable"}).status_code, 403)
        self.assertFalse(VoiceDebugConsent.objects.exists())

    def test_requires_an_active_tasks_module(self):
        self.account.module_keys = []
        self.account.save(update_fields=["module_keys"])
        self.sign_in(self.client)
        self.assertNotContains(self.client.get(self.settings_url), "KI-Diagnose für Aufgaben")
        self.assertEqual(self.client.post(self.save_url, {"action": "enable"}).status_code, 404)
