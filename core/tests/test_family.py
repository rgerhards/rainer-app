from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest import skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account
from accounts.services import console_bootstrap
from core.agents import digest, new_token
from core.models import AgentToken, AppConfiguration
from core.modules import enabled_modules


def signed_in(account):
    browser = Client()
    browser.force_login(account.user)
    session = browser.session
    session["account_epoch"] = account.epoch
    session.save()
    return browser


@skipUnless(all(apps.is_installed(key) for key in ("tasks", "lunch", "vacations", "water", "investments")),
            "Familienprofil benötigt die betroffenen Module")
class FamilyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="rainer"))
        cls.partner = Account.objects.create(user=create(username="ulrike"))
        cls.other = Account.objects.create(user=create(username="jan"))
        migration = import_module("accounts.migrations.0004_personal_modules")
        migration.existing_accounts(apps, SimpleNamespace(connection=connection))
        cls.owner.refresh_from_db()
        cls.partner.refresh_from_db()

    def test_existing_profiles_and_new_accounts(self):
        all_keys = {m.key for m in enabled_modules()}
        for account, keys in [(self.owner, all_keys), (self.partner, {"tasks", "vacations"}),
                              (self.other, {"tasks"})]:
            browser = signed_in(account)
            page = browser.get("/")
            self.assertEqual(page.context["module_keys"], keys)
            self.assertEqual(set(page.context["active"]), keys)
            self.assertEqual(account.manages_installation, account == self.owner)
            if account != self.owner:
                self.assertNotContains(page, "Bewegung")
                self.assertNotContains(page, 'href="/wasser/"')
                self.assertEqual(browser.get(reverse("energy:overview")).status_code, 404)
                self.assertEqual(browser.get(reverse("water:overview")).status_code, 404)
                self.assertEqual(browser.get(reverse("investments:overview")).status_code, 404)
                self.assertNotContains(browser.get(reverse("app_settings")), "Esri-Schlüssel")
                self.assertEqual(browser.post(reverse("app_settings"), {"esri_api_key": "test"}).status_code, 403)
                self.assertFalse(AppConfiguration.objects.exists())
            self.assertEqual(browser.get(reverse("lunch:mobile_manage")).status_code, 200)

    def test_enrollment_defaults_and_reset_do_not_override_choices(self):
        self.partner.user.delete()
        for username, keys in [("ulrike", ["tasks", "vacations"]), ("weiteres-konto", ["tasks"])]:
            console_bootstrap(username)
            account = Account.objects.get(user__username=username)
            self.assertEqual(account.module_keys, keys)
            account.module_keys = ["water"]
            account.save(update_fields=["module_keys"])
            console_bootstrap(username)
            account.refresh_from_db()
            self.assertEqual(account.module_keys, ["water"])

    def test_selection_is_independent_of_dashboard_and_concurrent_changes(self):
        browser = signed_in(self.other)
        url = reverse("save_modules")
        browser.post(reverse("dashboard_settings"), {"modules": ["water"], "layout": "compact"})
        self.assertEqual(browser.get(reverse("water:overview")).status_code, 404)
        self.assertEqual(browser.post(url, {"revision": 0, "modules": ["bogus"]}).status_code, 400)
        initial = browser.get("/")["X-Rainer-Profile"]
        response = browser.post(url, {"revision": 0, "modules": ["tasks", "water"]}, follow=True)
        self.assertNotEqual(initial, response["X-Rainer-Profile"])
        self.assertEqual(browser.get(reverse("water:overview")).status_code, 200)
        self.assertContains(browser.post(url, {"revision": 0}, follow=True), "inzwischen geändert")
        self.assertEqual(browser.get(reverse("water:overview")).status_code, 200)
        browser.post(url, {"revision": 1, "modules": ["tasks"]})
        self.assertEqual(browser.get(reverse("water:overview")).status_code, 404)
        self.assertEqual(signed_in(self.partner).get("/").context["module_keys"], {"tasks", "vacations"})

    def test_finance_grant_separate_from_joint_ownership_and_module(self):
        from investments.models import Depot, Institution
        owner, partner = signed_in(self.owner), signed_in(self.partner)
        bank = Institution.objects.create(owner=self.owner.user, name="Testbank")
        depot = Depot.objects.create(owner=self.owner.user, institution=bank, joint=True, name="Gemeinsam")
        self.assertFalse(depot.shares.exists())
        grant = reverse("investments:account_shares", args=[depot.pk])
        shared = reverse("investments:shared_depot", args=[depot.pk])
        owner.post(grant, {"username": "ulrike"})
        self.assertContains(owner.get(reverse("investments:overview")), "Geteilt mit ulrike")
        self.assertNotContains(partner.get(reverse("sharing_settings")), "Gemeinsam")
        self.assertEqual(partner.get(shared).status_code, 404)
        partner.post(reverse("save_modules"), {"revision": 0, "modules": ["investments"]})
        self.assertContains(partner.get(shared), "Gemeinsames Eigentum")
        owner.post(reverse("save_modules"), {"revision": 0, "modules": ["tasks"]})
        self.assertContains(owner.get(reverse("sharing_settings")), "Gemeinsam")
        revoke = reverse("investments:account_share_revoke", args=[depot.pk, depot.shares.get().pk])
        self.assertEqual(partner.post(revoke).status_code, 404)
        self.assertRedirects(owner.post(revoke), reverse("sharing_settings"))
        self.assertEqual(partner.get(shared).status_code, 404)

    def test_paired_devices_and_agent_follow_module_changes(self):
        from lunch.mobile import _digest
        from lunch.models import MobileDevice
        device_token = "a" * 43
        MobileDevice.objects.create(account=self.other, account_epoch=self.other.epoch, paired_at=timezone.now(),
                                    token_digest=_digest("token", device_token), expires_at=timezone.now())
        api = Client(headers={"Authorization": f"Bearer {device_token}"})
        self.assertEqual(api.get(reverse("lunch:mobile_modules")).json(),
                         {"modules": ["tasks"], "account": str(self.other.handle)})
        self.assertEqual(api.get(reverse("tasks:mobile")).status_code, 200)
        for name in ("lunch:mobile_data", "lunch:mobile_today", "lunch:mobile_trips", "water:mobile_previous"):
            self.assertEqual(api.get(reverse(name)).status_code, 403)
        token = new_token()
        AgentToken.objects.create(name="Test", account=self.other, account_epoch=self.other.epoch,
                                  token_digest=digest(token), scopes=["investments.read"],
                                  expires_at=timezone.now() + timedelta(days=1))
        agent = Client(headers={"Authorization": f"Bearer {token}"})
        positions = reverse("investments:agent_positions")
        self.assertEqual(agent.get(positions).status_code, 403)
        browser = signed_in(self.other)
        browser.post(reverse("save_modules"), {"revision": 0, "modules": ["investments", "vacations"]})
        self.assertEqual(agent.get(positions).status_code, 200)
        self.assertEqual(api.get(reverse("tasks:mobile")).status_code, 403)
        self.assertEqual(api.get(reverse("lunch:mobile_trips")).status_code, 200)
