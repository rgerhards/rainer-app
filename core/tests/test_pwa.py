import json
from dataclasses import replace
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from core import modules, pwa


class PwaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create(user=get_user_model().objects.create_user(username="person"))

    def sign_in(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def test_manifest_is_public_and_lists_every_module(self):
        response = self.client.get(reverse("pwa_manifest"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/manifest+json")
        data = json.loads(response.content)
        self.assertEqual((data["start_url"], data["scope"], data["display"]), ("/", "/", "standalone"))
        self.assertEqual({icon["sizes"] for icon in data["icons"]}, {"192x192", "512x512"})
        self.assertIn("maskable", {icon["purpose"] for icon in data["icons"]})
        shortcuts = {item["url"]: item["name"] for item in data["shortcuts"]}
        for module in modules.enabled_modules():
            with self.subTest(module=module.key):
                self.assertEqual(shortcuts[reverse(module.url_name)], module.title)
        for icon in data["icons"]:
            self.assertTrue(finders.find(icon["src"].removeprefix(settings.STATIC_URL)), icon["src"])

    def test_shell_assets_exist(self):
        for path in pwa.SHELL_ASSETS:
            with self.subTest(path=path):
                self.assertTrue(finders.find(path))

    def test_service_worker_covers_module_prefixes(self):
        response = self.client.get(reverse("pwa_worker"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/javascript"))
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        script = response.content.decode()
        self.assertNotIn("__VERSION__", script)
        config = json.loads(script.split("const CONFIG = ", 1)[1].split(";\n", 1)[0])
        self.assertEqual(config["loginPath"], reverse("accounts:login"))
        self.assertEqual(config["prefixes"], [f"/{module.url_prefix}" for module in modules.enabled_modules() if module.offline])
        self.assertNotIn("/anmeldung/", config["prefixes"])
        self.assertIn(reverse("pwa_offline"), config["shell"])

    def test_module_can_opt_out_of_offline_pages(self):
        original = modules.enabled_modules()
        first = replace(original[0], offline=False)
        with mock.patch("core.modules.enabled_modules", return_value=(first, *original[1:])):
            self.assertNotIn(f"/{first.url_prefix}", modules.offline_prefixes())
            script = self.client.get(reverse("pwa_worker")).content.decode()
        self.assertNotIn(f'"/{first.url_prefix}"', script)

    def test_worker_version_changes_with_modules(self):
        before = self.client.get(reverse("pwa_worker")).content
        with mock.patch("core.modules.enabled_modules", return_value=modules.enabled_modules()[1:]):
            after = self.client.get(reverse("pwa_worker")).content
        self.assertNotEqual(before, after)

    def test_offline_page_is_public_and_carries_no_account_data(self):
        self.sign_in()
        response = self.client.get(reverse("pwa_offline"))
        self.assertContains(response, "Keine Verbindung")
        self.assertNotContains(response, "person")
        self.assertNotIn("no-store", response["Cache-Control"])
        self.client.logout()
        self.assertEqual(self.client.get(reverse("pwa_offline")).status_code, 200)

    def test_pages_link_manifest_and_register_worker_only_when_signed_in(self):
        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, 'rel="manifest"')
        self.assertNotContains(login, "js/pwa.js")
        self.sign_in()
        home = self.client.get(reverse("home"))
        self.assertContains(home, 'rel="manifest"')
        self.assertContains(home, "js/pwa.js")
        self.assertContains(home, f'data-worker="{reverse("pwa_worker")}"')

    def test_logout_clears_offline_data(self):
        self.sign_in()
        response = self.client.post(reverse("accounts:logout"))
        self.assertEqual(response["Clear-Site-Data"], '"cache", "storage"')

    def test_public_views_reject_writes(self):
        for name in ("pwa_manifest", "pwa_worker", "pwa_offline"):
            with self.subTest(name=name):
                self.assertEqual(self.client.post(reverse(name)).status_code, 405)
