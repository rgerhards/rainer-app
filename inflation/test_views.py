from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account
from core.modules import offline_prefixes

from .models import InflationObservation
from .sources import SERIES


class InflationOverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.owner = Account.objects.create(user=create(username="person"))
        cls.emergency = Account.objects.create(user=create(username="recovery"), emergency=True)
        InflationObservation.objects.bulk_create([
            InflationObservation(series="euro_area", month=date(1999, 1, 1), index_value=Decimal("70.25"),
                                 yoy_percent=Decimal("0"), source_flag="p"),
            InflationObservation(series="euro_area", month=date(1999, 3, 1), index_value=Decimal("70.6")),
            InflationObservation(series="west_germany", month=date(1999, 1, 1), index_value=Decimal("105.2")),
        ])

    def sign_in(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_requires_personal_session_and_disables_offline_caching(self):
        url = reverse("inflation:overview")
        self.assertRedirects(self.client.get(url), reverse("accounts:login"))
        self.sign_in(self.emergency)
        self.assertRedirects(self.client.get(url), reverse("accounts:emergency"), fetch_redirect_response=False)
        self.sign_in(self.owner)
        response = self.client.get(url)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertNotIn(url, offline_prefixes())
        self.assertEqual(self.client.post(url).status_code, 405)

    def test_series_metadata_values_and_missing_months(self):
        self.sign_in(self.owner)
        url = reverse("inflation:overview")
        response = self.client.get(url)
        self.assertContains(response, f'href="{url}" aria-current="true"')
        self.assertContains(response, SERIES["euro_area"].source_name)
        self.assertContains(response, "70,25")
        self.assertContains(response, "0,0 %")
        self.assertContains(response, "Quellstatus")
        self.assertContains(response, "<td>p</td>", html=True)
        self.assertNotContains(response, "105,2")
        self.assertEqual(response.context["index_chart"]["path"].count("M"), 2)

        response = self.client.get(url, {"series": "west_germany", "von": "1999", "bis": "1999"})
        self.assertContains(response, SERIES["west_germany"].territory)
        self.assertContains(response, "105,2")
        self.assertNotContains(response, "70,25")
        self.assertIsNone(response.context["rate_chart"])

    def test_filter_validation_and_empty_period(self):
        self.sign_in(self.owner)
        url = reverse("inflation:overview")
        response = self.client.get(url, {"von": "2000", "bis": "1999"})
        self.assertFormError(response.context["form"], "bis", "Das Endjahr muss im oder nach dem Startjahr liegen.")
        response = self.client.get(url, {"series": "invalid"})
        self.assertTrue(response.context["form"]["series"].errors)
        self.assertNotContains(response, "70,25")
        response = self.client.get(url, {"von": "2000"})
        self.assertContains(response, "Für diesen Zeitraum liegen keine Monatswerte vor.")

    def test_month_table_pagination_preserves_selection(self):
        self.sign_in(self.owner)
        InflationObservation.objects.bulk_create([
            InflationObservation(series="west_germany", month=date(year, month, 1), index_value=100)
            for year in (1996, 1997, 1998) for month in range(1, 13)
        ])
        url = reverse("inflation:overview")
        params = {"series": "west_germany", "von": "1997", "bis": "1999"}
        first = self.client.get(url, params)
        self.assertContains(first, "?series=west_germany&amp;von=1997&amp;bis=1999&amp;seite=2#monatswerte")
        self.assertContains(first, 'datetime="1999-01"')
        self.assertNotContains(first, 'datetime="1997-01"')
        second = self.client.get(url, {**params, "seite": "2"})
        self.assertContains(second, 'datetime="1997-01"')
        self.assertNotContains(second, 'datetime="1996-12"')

    def test_index_chart_breaks_at_historical_territory_change(self):
        self.sign_in(self.owner)
        InflationObservation.objects.bulk_create([
            InflationObservation(series="west_middle_income", month=month, index_value=30)
            for month in (date(1959, 12, 1), date(1960, 1, 1), date(1960, 2, 1))
        ])
        response = self.client.get(reverse("inflation:overview"), {"series": "west_middle_income"})
        self.assertEqual(response.context["index_chart"]["path"].count("M"), 2)
        self.assertEqual(response.context["index_chart"]["path"].count("L"), 1)
