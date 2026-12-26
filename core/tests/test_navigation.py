from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from core.modules import enabled_modules


class NavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="person"))
        cls.emergency = Account.objects.create(user=create(username="emergency"), emergency=True)

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_mobile_navigation_only_lists_installed_primary_destinations(self):
        self.sign_in(self.owner)
        response = self.client.get(reverse("app_settings"))
        enabled = {module.key for module in enabled_modules()}
        self.assertEqual(
            [link.key for link in response.context["mobile_navigation"]],
            ["home", *(key for key in ("tasks", "vacations", "timeline") if key in enabled)],
        )
        self.assertContains(response, 'aria-label="Schnellnavigation"')
        self.assertContains(response, 'class="mobile-menu-toggle" aria-controls="navigation"')

    @skipUnless("tasks" in settings.APP_MODULES, "Aufgaben sind in diesem Lauf deaktiviert.")
    def test_inbox_is_a_distinct_destination_from_tasks(self):
        self.sign_in(self.owner)
        response = self.client.get(reverse("tasks:inbox"))
        self.assertContains(response, f'href="{reverse("tasks:inbox")}" aria-current="page"')
        self.assertNotContains(response, f'href="{reverse("tasks:index")}" aria-current=')

    def test_emergency_account_has_no_personal_navigation(self):
        self.sign_in(self.emergency)
        response = self.client.get(reverse("accounts:security"), secure=True)
        self.assertContains(response, 'aria-label="Hauptnavigation"')
        self.assertNotContains(response, 'aria-label="Schnellnavigation"')
        for module in enabled_modules():
            with self.subTest(module=module.key):
                self.assertNotContains(response, f'href="{reverse(module.url_name)}"')
