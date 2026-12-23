from datetime import date, datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from accounts.models import Account
from core.models import AppConfiguration, EsriTileUsage


class EsriTileUsageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = Account.objects.create(user=get_user_model().objects.create_user(username="map-user"))

    def setUp(self):
        self.url = reverse("esri_tile_usage")

    def sign_in(self):
        self.client.force_login(self.owner.user)
        session = self.client.session
        session["account_epoch"] = self.owner.epoch
        session.save()

    def report(self, count):
        return self.client.post(self.url, {"count": count}, content_type="application/json")

    def test_login_post_and_csrf_are_required(self):
        self.assertEqual(self.report(1).status_code, 302)
        self.client = Client(enforce_csrf_checks=True)
        self.sign_in()
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.report(1).status_code, 403)
        self.assertFalse(EsriTileUsage.objects.exists())
        self.client.get(reverse("app_settings"))
        AppConfiguration.objects.create(pk=1, esri_api_key="map-key")
        response = self.client.post(
            self.url, {"count": 1}, content_type="application/json",
            headers={"X-CSRFToken": self.client.cookies["csrftoken"].value},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(EsriTileUsage.objects.get().count, 1)

    def test_small_usage_and_warning_boundaries(self):
        self.sign_in()
        AppConfiguration.objects.create(pk=1, esri_api_key="map-key")
        self.report(119)
        url = reverse("app_settings")
        self.assertContains(self.client.get(url), "Weniger als 0,01 Prozent")
        for count, display, warning in (
            (1_599_999, "79,99", 0), (1_600_000, "80", 80),
            (1_899_999, "94,99", 80), (1_900_000, "95", 95),
        ):
            with self.subTest(count=count):
                EsriTileUsage.objects.update(count=count)
                response = self.client.get(url)
                self.assertContains(response, f'aria-valuetext="{display} Prozent"')
                self.assertEqual(response.context["usage"]["warning"], warning)

    def test_valid_reports_without_a_key_do_not_create_rows(self):
        self.sign_in()
        self.assertEqual(self.report(1).status_code, 204)
        self.assertFalse(AppConfiguration.objects.exists())
        AppConfiguration.objects.create(pk=1)
        self.assertEqual(self.report(1).status_code, 204)
        self.assertFalse(EsriTileUsage.objects.exists())

    @patch("core.esri.timezone.now", return_value=datetime(2027, 1, 22, 23, 30, tzinfo=timezone.utc))
    def test_reports_increment_german_calendar_day_and_reject_invalid_payloads(self, _now):
        self.sign_in()
        AppConfiguration.objects.create(pk=1, esri_api_key="map-key")
        self.assertEqual(self.report(1).status_code, 204)
        self.assertEqual(self.report(1000).status_code, 204)
        for count in (True, "2", 1.0, 0, -1, 1001, None):
            with self.subTest(count=count):
                self.assertEqual(self.report(count).status_code, 400)
        self.assertEqual(self.client.post(self.url, "{", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(self.url, {"count": 1}).status_code, 400)
        entry = EsriTileUsage.objects.get()
        self.assertEqual(entry.date, date(2027, 1, 23))
        self.assertEqual(entry.count, 1001)

    @patch("core.esri.timezone.now", return_value=datetime(2027, 1, 22, 12, tzinfo=timezone.utc))
    def test_settings_summary_spans_year_boundary_and_shows_empty_days(self, now):
        self.sign_in()
        AppConfiguration.objects.create(pk=1, esri_api_key="map-key")
        EsriTileUsage.objects.bulk_create([
            EsriTileUsage(date=date(2026, 12, 22), count=17),
            EsriTileUsage(date=date(2026, 12, 23), count=1_600_000),
            EsriTileUsage(date=date(2027, 1, 22), count=99),
            EsriTileUsage(date=date(2027, 1, 23), count=2_100_000),
        ])
        settings_url = reverse("app_settings")
        usage = self.client.get(settings_url).context["usage"]
        self.assertEqual(usage["start"], date(2026, 12, 23))
        self.assertEqual(usage["end"], date(2027, 1, 22))
        self.assertEqual(usage["total"], 1_600_099)
        self.assertEqual(usage["today"], 99)
        self.assertEqual(usage["limit"], 2_000_000)
        self.assertEqual(usage["warning"], 80)
        self.assertEqual(usage["progress"], 80)
        self.assertEqual(len(usage["days"]), 30)
        self.assertEqual(usage["days"][0], {"date": date(2026, 12, 24), "count": 0, "height": 0})
        self.assertEqual(usage["days"][-1], {"date": date(2027, 1, 22), "count": 99, "height": 100})

        now.return_value = datetime(2027, 1, 23, 12, tzinfo=timezone.utc)
        usage = self.client.get(settings_url).context["usage"]
        self.assertEqual(usage["start"], date(2027, 1, 23))
        self.assertEqual(usage["end"], date(2027, 2, 22))
        self.assertEqual(usage["total"], 2_100_000)
        self.assertEqual(usage["percent"], 105)
        self.assertEqual(usage["progress"], 100)
        self.assertEqual(usage["warning"], 95)


class EsriUsageMigrationTests(TransactionTestCase):
    def test_existing_key_keeps_working_after_expiry_backfill(self):
        previous = [("core", "0005_agenttoken")]
        target = [("core", "0006_esri_usage")]
        executor = MigrationExecutor(connection)
        old_apps = executor.migrate(previous).apps
        old_configuration = old_apps.get_model("core", "AppConfiguration")
        try:
            old_configuration.objects.create(pk=1, esri_api_key="existing-key")
        finally:
            MigrationExecutor(connection).migrate(target)

        configuration = AppConfiguration.current()
        self.assertEqual(configuration.esri_expires_on, date(2027, 12, 23))
        self.assertEqual(configuration.esri_api_key, "existing-key")
        self.assertFalse(EsriTileUsage.objects.exists())
        self.assertEqual(old_configuration.objects.get(pk=1).esri_api_key, "existing-key")
