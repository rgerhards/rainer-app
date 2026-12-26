from datetime import date
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account


class HomeLayoutTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("test-home")
        account = Account.objects.create(user=self.user)
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_compact_is_reversible_and_does_not_load_hidden_cards(self):
        for layout in ("compact", "full"):
            self.client.post(reverse("dashboard_settings"), {
                "layout": layout, "modules": ["energy"], "energy": "on",
            })
            home = self.client.get(reverse("home"), {"tag": "2025-11-02"})
            self.assertEqual(home.context["compact"], layout == "compact")
            self.assertEqual(home.context["cards"], [])
            if layout == "compact":
                self.assertEqual(home.context["active"], {"energy"})
                self.assertEqual(home.context["sections"], [])
                self.assertNotContains(home, "data-task-preview")
                self.assertNotContains(home, "home-week__days")
            else:
                self.assertContains(home, "home-week__days")
                self.assertEqual(home.context["selected"], date(2025, 11, 2))
                self.assertTemplateUsed(home, "energy/home.html")

    @skipUnless("vacations" in settings.APP_MODULES, "Reisen nicht aktiv")
    def test_single_dated_trip_on_selected_day(self):
        from vacations.models import Vacation, VacationSource

        for user in [self.user, get_user_model().objects.create_user("someone")]:
            source = VacationSource.objects.create(owner=user, title="Urlaub")
            Vacation.objects.create(source=source, first_line=1, last_line=1,
                                    destination=user.username, start_date=date(2023, 5, 12))
        home = self.client.get(reverse("home"), {"tag": "2023-05-12"})
        self.assertEqual(home.context["trip"].destination, self.user.username)
        self.assertNotContains(home, "someone")
        self.assertNotContains(self.client.get(reverse("home"), {"tag": "2023-05-13"}), "Reise an diesem Tag")
