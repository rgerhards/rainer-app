from unittest import skipUnless

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.tests.profiles import full_account
from core.models import DashboardPreferences


MODULES = (
    ("lunch", "Mittagessen", "/mittagessen/"),
    ("vacations", "Reisen &amp; Ausflüge", "/urlaubshistorie/"),
)


@skipUnless(all(apps.is_installed(key) for key, _, _ in MODULES), "Beide Module sind für diesen Lauf erforderlich.")
class LandingModulesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = full_account(user=create(username="person"))
        cls.emergency = full_account(user=create(username="not-admin"), emergency=True)

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_module_links_and_authenticated_landing_pages(self):
        self.sign_in(self.owner)
        home = self.client.get(reverse("home"))
        pinned = {module.key for module in home.context["pinned_modules"]}
        for key, title, url in MODULES:
            with self.subTest(module=key):
                self.assertEqual(reverse(f"{key}:overview"), url)
                self.assertIn(key, pinned)
                self.assertContains(home, f'href="{url}"')
                landing = self.client.get(url)
                self.assertContains(landing, f"<h1>{title}</h1>", html=True)
                self.assertContains(landing, f'href="{url}" aria-current="true"')
                self.assertEqual(self.client.post(url).status_code, 405)

    @skipUnless(apps.is_installed("purchases"), "Restaurantverzeichnis deaktiviert")
    def test_directory_scopes_recent_places_and_search(self):
        from django.utils import timezone
        from purchases.models import Restaurant, RestaurantVisit
        from vacations.models import Accommodation

        url = reverse("master_data")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.sign_in(self.owner)
        for owner in (self.owner, self.emergency):
            restaurant = Restaurant.objects.create(owner=owner.user, name="Seehaus " + owner.user.username)
            RestaurantVisit.objects.create(restaurant=restaurant, day=timezone.localdate())
            Accommodation.objects.create(owner=owner.user, name="Seehotel " + owner.user.username)
        recent = self.client.get(url)
        self.assertContains(recent, "Seehaus person")
        self.assertNotContains(recent, "Seehaus not-admin")
        found = self.client.post(url, {"suche": "see"})
        self.assertContains(found, "Seehaus person")
        self.assertContains(found, "Seehotel person")
        self.assertNotContains(found, "not-admin")
        self.assertIn("no-store", found["Cache-Control"])
        self.sign_in(self.emergency)
        self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_saved_dashboard_can_pin_the_new_modules(self):
        DashboardPreferences.objects.create(owner=self.owner.user, pinned_modules=[])
        self.sign_in(self.owner)
        response = self.client.get(reverse("home"))
        self.assertEqual(response.context["pinned_modules"], [])
        for key, _, url in MODULES:
            self.assertContains(response, f'href="{url}"')
            self.assertContains(response, f'name="modules" value="{key}"')

        self.assertRedirects(
            self.client.post(reverse("dashboard_settings"), {"modules": ["lunch", "vacations"]}),
            reverse("home"),
        )
        response = self.client.get(reverse("home"))
        self.assertEqual(
            {module.key for module in response.context["pinned_modules"]}, {"lunch", "vacations"},
        )

    def test_landing_pages_are_private_to_personal_accounts(self):
        for _, _, url in MODULES:
            self.assertRedirects(self.client.get(url), reverse("accounts:login"))
        self.sign_in(self.emergency)
        for _, _, url in MODULES:
            self.assertRedirects(
                self.client.get(url), reverse("accounts:emergency"), fetch_redirect_response=False,
            )
