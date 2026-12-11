import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Account

from .archive_api import archive_key, civil_day
from .google import data_cipher
from .models import ArchiveMeasurement, ArchiveStream, GoogleHealthConnection


class ArchiveChartViewTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()})
        environment.start()
        self.addCleanup(environment.stop)
        self.cipher = data_cipher()
        self.owner = self.make_account("chart-owner")
        self.connection = self.make_connection(self.owner, "owner-chart-index")
        self.day = datetime.now(timezone.utc).date() - timedelta(days=1)
        self.url = reverse("health:archive_charts")

    @staticmethod
    def make_account(username):
        return Account.objects.create(user=get_user_model().objects.create_user(username))

    def make_connection(self, account, index_secret, archive_authorized=True):
        return GoogleHealthConnection.objects.create(
            owner=account.user, archive_authorized=archive_authorized,
            encrypted_google_user_id=self.cipher.encrypt(b"123"),
            encrypted_refresh_token=self.cipher.encrypt(b"token"),
            encrypted_archive_key=self.cipher.encrypt(index_secret.encode()),
        )

    def store_step_days(self, connection, index_secret, steps):
        stream = ArchiveStream.objects.create(connection=connection, kind="steps-day")
        for day, count in steps:
            payload = {
                "time": [civil_day(day), civil_day(day + timedelta(days=1))],
                "source": {"platform": "synthetic-private-device"},
                "metrics": {"countSum": str(count)},
            }
            ArchiveMeasurement.objects.create(
                stream=stream, source_key=archive_key(index_secret, "steps-day", day.isoformat()),
                day_key=archive_key(index_secret, "day", day.isoformat()),
                encrypted_payload=self.cipher.encrypt(json.dumps(payload).encode()),
            )

    def login(self, account):
        self.client.force_login(account.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def test_links_and_chart_retain_date_range_zero_and_gap(self):
        self.login(self.owner)
        gap_day = self.day - timedelta(days=1)
        self.store_step_days(self.connection, "owner-chart-index", [(gap_day - timedelta(days=1), 890), (self.day, 0)])

        overview = self.client.get(reverse("health:overview"), secure=True)
        self.assertContains(overview, f'href="{self.url}"')
        archive = self.client.get(reverse("health:archive"), {"typ": "steps-day", "tag": self.day}, secure=True)
        self.assertContains(archive, f'{self.url}?typ=steps-day&amp;bis={self.day.isoformat()}')

        response = self.client.get(self.url, {"typ": "steps-day", "bis": self.day, "zeitraum": 7}, secure=True)
        self.assertContains(response, 'id="archive-chart-plot"')
        self.assertContains(response, "Diagrammwerte als Tabelle")
        self.assertContains(response, "2 Werte im Zeitraum.")
        self.assertContains(response, "<td>0</td>", html=True)
        self.assertNotContains(response, "synthetic-private-device")
        self.assertEqual(response.context["plot"]["values"], [None, None, None, None, 890, None, 0])
        self.assertEqual(response.context["period"], 7)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_single_value_and_no_data_for_another_authorized_account(self):
        self.login(self.owner)
        self.store_step_days(self.connection, "owner-chart-index", [(self.day, 891)])
        response = self.client.get(self.url, {"bis": self.day}, secure=True)
        self.assertContains(response, "Ein Wert im Zeitraum.")
        self.assertContains(response, 'id="archive-chart-data"')
        self.assertNotContains(response, "Gleitender Mittelwert")

        other = self.make_account("other-chart-user")
        self.make_connection(other, "other-chart-index")
        self.login(other)
        response = self.client.get(self.url, {"bis": self.day}, secure=True)
        self.assertContains(response, "keine Werte archiviert")
        self.assertNotContains(response, 'id="archive-chart-data"')
        self.assertNotContains(response, "891")

    def test_requires_login_and_archive_consent(self):
        response = self.client.get(self.url, secure=True)
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.login(self.owner)
        self.connection.archive_authorized = False
        self.connection.save(update_fields=["archive_authorized"])
        response = self.client.get(self.url, secure=True)
        self.assertRedirects(response, reverse("health:overview"), fetch_redirect_response=False)

    def test_selects_hrv_metric_and_recovers_invalid_query_parameters(self):
        self.login(self.owner)
        hrv = "standardDeviationMilliseconds"
        response = self.client.get(self.url, {"typ": "hrv", "metrik": hrv, "zeitraum": "invalid", "bis": "invalid"}, secure=True)
        self.assertContains(response, f'<option value="{hrv}" selected>SDNN</option>', html=True)
        self.assertContains(response, " · UTC")
        self.assertEqual(response.context["period"], 30)

        response = self.client.get(self.url, {"typ": "weight", "metrik": "invalid"}, secure=True)
        self.assertEqual(response.context["spec"].key, "steps-day")
        self.assertEqual(response.context["metric_key"], "countSum")
