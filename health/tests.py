import json
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection as database
from django.test import Client as DjangoClient, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from oauthlib.oauth2.rfc6749.parameters import parse_token_response

from accounts.models import Account

from .google import SCOPE, SCOPES, Client, Error, HealthError, WeightPoint, fetch_weights, get_json
from .models import GoogleHealthAuthorization, GoogleHealthConnection, WeightMeasurement
from .sync import synchronize
from .weight_history import find_outliers


class WeightOutlierTests(SimpleTestCase):
    def test_only_short_extreme_excursions_against_consistent_local_readings_are_flagged(self):
        examples = (
            ("isolated", [69, 70, 10, 69, 68], 1, {"2"}),
            ("adjacent", [69, 70, 10, 8, 69, 68], 1, {"2", "3"}),
            ("highest", [69, 70, 140, 69, 68], 1, {"2"}),
            ("newest", [69, 70, 68, 10], 1, {"3"}),
            ("oldest", [10, 69, 70, 68], 1, {"0"}),
            ("sparse", [69, 70, 10, 69, 68], 5, set()),
            ("too few", [69, 70, 10, 69], 1, set()),
            ("modest latest change", [69, 70, 69, 54], 1, set()),
            ("inconsistent baseline", [69, 70, 10, 90, 91], 1, set()),
            ("sustained shift", [69, 70, 69, 10, 11, 10], 1, set()),
            ("shift at the edge", [69, 70, 69, 10, 11], 1, set()),
            ("longer episode", [69, 70, 10, 8, 10, 69, 68], 1, set()),
        )
        start = datetime(2026, 11, 1, tzinfo=timezone.utc)
        for label, weights, spacing, expected in examples:
            with self.subTest(scenario=label):
                points = [
                    WeightPoint(str(index), start + timedelta(days=index * spacing), Decimal(kilograms))
                    for index, kilograms in enumerate(weights)
                ]
                self.assertEqual(find_outliers(points), expected)


class OfflineTests(SimpleTestCase):
    def test_health_pages_are_not_cached_offline(self):
        from core.modules import offline_prefixes
        self.assertNotIn("/gesundheit/", offline_prefixes())


@override_settings(WEBAUTHN_ORIGIN="https://app.example.com")
class HealthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("person")
        cls.other = users.create_user("andere-person")
        cls.emergency = users.create_user("not-admin")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)
        Account.objects.create(user=cls.emergency, emergency=True)

    def setUp(self):
        configuration = patch.dict(os.environ, {
            "GOOGLE_HEALTH_CLIENT_ID": "synthetic-client",
            "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-secret",
            "GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode(),
        })
        configuration.start()
        self.addCleanup(configuration.stop)
        self.google = Client.from_env()
        self.login(self.client, self.owner)

    @staticmethod
    def login(browser, user):
        browser.force_login(user)
        session = browser.session
        session["account_epoch"] = user.account.epoch
        session.save()

    def connection(self, owner):
        return GoogleHealthConnection.objects.create(
            owner=owner, encrypted_google_user_id=self.google.cipher.encrypt(b"12345"),
            encrypted_refresh_token=self.google.cipher.encrypt(b"refresh-token"),
        )

    def state(self):
        response = self.client.post(reverse("health:connect"), {"archive_consent": "1"}, secure=True)
        url = urlsplit(response.context["auth_url"])
        self.assertEqual(url.hostname, "accounts.google.com")
        params = parse_qs(url.query)
        self.assertEqual(set(params["scope"][0].split()), set(SCOPES))
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["access_type"], ["offline"])
        return params["state"][0]

    @patch("health.views.Client.authorize")
    def test_oauth_state_is_bound_to_session_and_single_use(self, authorize):
        state = self.state()
        same_owner_other_session = DjangoClient()
        self.login(same_owner_other_session, self.owner)
        callback = reverse("health:oauth_callback")
        params = {"state": state, "code": "synthetic-code"}
        same_owner_other_session.get(callback, params, secure=True)
        authorize.assert_not_called()

        encrypted = self.google.cipher.encrypt(b"synthetic-token")
        authorize.return_value = ("12345", encrypted)
        self.client.get(callback, params, secure=True)
        self.client.get(callback, params, secure=True)
        authorize.assert_called_once()
        connection = GoogleHealthConnection.objects.get(owner=self.owner)
        self.assertEqual(bytes(connection.encrypted_refresh_token), encrypted)
        self.assertNotEqual(bytes(connection.encrypted_google_user_id), b"12345")
        self.assertTrue(connection.archive_authorized)

    def test_partial_or_aborted_archive_consent_preserves_existing_weight_token(self):
        connection = self.connection(self.owner)
        callback = reverse("health:oauth_callback")
        rejected = self.client.post(reverse("health:connect"), secure=True)
        self.assertRedirects(rejected, reverse("health:disclosure"), fetch_redirect_response=False)
        self.assertFalse(GoogleHealthAuthorization.objects.filter(owner=self.owner).exists())
        state = self.state()
        self.client.get(callback, {"state": state, "error": "access_denied"}, secure=True)

        state = self.state()
        with patch("health.google.Flow.fetch_token", return_value={
            "access_token": "synthetic-token", "refresh_token": "other-token", "scope": SCOPE,
        }):
            self.client.get(callback, {"state": state, "code": "synthetic-code"}, secure=True)
        connection.refresh_from_db()
        self.assertFalse(connection.archive_authorized)
        self.assertEqual(self.google.cipher.decrypt(bytes(connection.encrypted_refresh_token)), b"refresh-token")

    def test_complete_google_consent_accepts_the_scope_list_parsed_by_oauthlib(self):
        state = self.state()
        token = parse_token_response(json.dumps({
            "access_token": "synthetic-token", "refresh_token": "archive-token",
            "scope": " ".join(SCOPES), "token_type": "Bearer",
        }), scope=SCOPES)
        with (
            patch("health.google.Flow.fetch_token", return_value=token),
            patch("health.google.get_json", return_value={"healthUserId": "12345"}),
        ):
            self.client.get(reverse("health:oauth_callback"), {"state": state, "code": "synthetic-code"}, secure=True)
        connection = GoogleHealthConnection.objects.get(owner=self.owner)
        self.assertTrue(connection.archive_authorized)
        self.assertEqual(self.google.cipher.decrypt(bytes(connection.encrypted_refresh_token)), b"archive-token")

    def test_legacy_client_remains_available_during_personal_client_switch(self):
        connection = self.connection(self.owner)
        with patch.dict(os.environ, {
            "GOOGLE_HEALTH_LEGACY_CLIENT_ID": "old-client",
            "GOOGLE_HEALTH_LEGACY_CLIENT_SECRET": "old-secret",
        }):
            with patch("health.sync.fetch_weights", return_value=([], connection.encrypted_refresh_token)) as fetch:
                self.assertTrue(synchronize(self.owner)[0])
            self.assertEqual(fetch.call_args.args[1].client_id, "old-client")
            self.assertEqual(Client.from_env().client_id, "synthetic-client")

    def test_mutations_require_csrf_and_emergency_cannot_read_health(self):
        browser = DjangoClient(enforce_csrf_checks=True)
        self.login(browser, self.owner)
        for operation in ("connect", "sync", "remove"):
            self.assertEqual(browser.post(reverse(f"health:{operation}"), secure=True).status_code, 403)
        measurements_url = reverse("health:measurements")
        self.assertEqual(browser.post(measurements_url, secure=True).status_code, 403)
        self.assertEqual(self.client.post(measurements_url, secure=True).status_code, 405)
        self.login(browser, self.emergency)
        for url in (reverse("health:overview"), measurements_url):
            response = browser.get(url, secure=True)
            self.assertRedirects(response, reverse("accounts:emergency"), fetch_redirect_response=False)

    def test_account_not_linked_maps_to_actionable_error(self):
        session = Mock()
        response = session.get.return_value
        response.status_code = 400
        response.json.return_value = {"error": {
            "status": "FAILED_PRECONDITION",
            "details": [{"reason": "ACCOUNT_NOT_LINKED", "domain": "health.googleapis.com"}],
        }}
        with self.assertRaises(HealthError) as error:
            get_json(session, "synthetic-token", "users/me/identity")
        self.assertEqual(error.exception.kind, Error.NOT_LINKED)
    def test_other_owners_measurements_and_connection_are_private(self):
        connection = self.connection(self.other)
        point = WeightPoint("source", datetime(2026, 12, 1, tzinfo=timezone.utc), Decimal("88.147"))
        WeightMeasurement.objects.create(
            connection=connection, source_key=point.source_key,
            encrypted_payload=point.encrypt(self.google.cipher), position=0,
        )
        response = self.client.get(reverse("health:overview"), secure=True)
        self.assertIsNone(response.context["connection"])
        self.assertNotContains(response, "88,147")
        self.assertIn("no-store", response.headers["Cache-Control"])
        url = reverse("health:measurements")
        response = self.client.get(url, {"fragment": "1"}, secure=True)
        self.assertNotContains(response, "88,147")
        self.assertContains(response, "Es sind noch keine Messungen gespeichert.")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("private", response.headers["Cache-Control"])
        self.login(self.client, self.other)
        response = self.client.get(url, {"fragment": "1"}, secure=True)
        self.assertContains(response, "88,147 kg")
        self.login(self.client, self.owner)
        anonymous = DjangoClient().get(url, {"fragment": "1"}, secure=True)
        self.assertEqual(anonymous.status_code, 302)
        self.assertNotIn(b"88,147", anonymous.content)
        self.client.post(reverse("health:remove"), secure=True)
        self.assertTrue(GoogleHealthConnection.objects.filter(pk=connection.pk).exists())
        self.assertTrue(WeightMeasurement.objects.filter(connection=connection).exists())

    @patch("health.weight_history.timezone.localdate", return_value=date(2026, 12, 5))
    def test_weight_dashboard_spans_table_pages_and_uses_local_dates(self, localdate):
        connection = self.connection(self.owner)
        first_record = datetime(2025, 1, 1, tzinfo=timezone.utc)
        measurements = [
            (first_record + timedelta(days=index), Decimal("85"), False)
            for index in range(55)
        ]
        measurements.extend([
            (datetime(2026, 11, 7, 22, 30, tzinfo=timezone.utc), Decimal("100"), False),
            (datetime(2026, 11, 7, 23, 30, tzinfo=timezone.utc), Decimal("92"), False),
            (datetime(2026, 12, 1, tzinfo=timezone.utc), Decimal("91"), True),
            (datetime(2026, 12, 5, tzinfo=timezone.utc), Decimal("90"), False),
        ])
        for position, (measured_at, kilograms, missing) in enumerate(reversed(measurements)):
            point = WeightPoint(f"source-{position}", measured_at, kilograms)
            WeightMeasurement.objects.create(
                connection=connection, source_key=point.source_key,
                encrypted_payload=point.encrypt(self.google.cipher), position=position, missing_once=missing,
            )

        with CaptureQueriesContext(database) as queries, patch("health.views.Paginator") as paginator:
            response = self.client.get(reverse("health:overview"), {"seite": "2"}, secure=True)
        paginator.assert_not_called()
        weight_queries = [query for query in queries if WeightMeasurement._meta.db_table in query["sql"]]
        self.assertEqual(len(weight_queries), 1)
        self.assertTemplateNotUsed(response, "health/measurement_results.html")
        self.assertContains(response, '<details class="card weight-measurements" id="weight-measurements">')
        self.assertNotContains(response, "<table")
        history = response.context["history"]
        series = history["series"]
        self.assertEqual(len(series), len(measurements))
        self.assertEqual(history["latest"].kilograms, Decimal("90"))
        self.assertEqual(history["start"], date(2026, 11, 8))
        self.assertEqual(history["recent_count"], 3)
        self.assertEqual(history["change"], Decimal("-2"))
        self.assertTrue(history["has_missing"])
        self.assertEqual([point["average"] for point in series[:7]], [None] * 6 + [85])
        self.assertEqual([point["date"] for point in series[-4:-2]], ["2026-11-07", "2026-11-08"])
        self.assertTrue(series[-2]["missing"])
        self.assertAlmostEqual(series[-1]["average"], (85 * 3 + 100 + 92 + 91 + 90) / 7)
        self.assertContains(response, 'id="weight-chart-data"')
        self.assertContains(response, "Gleitender Mittelwert aus 7 Messungen")

        url = reverse("health:measurements")
        first_page = self.client.get(url, secure=True)
        self.assertTemplateUsed(first_page, "base.html")
        self.assertEqual(len(first_page.context["page"]), 50)
        self.assertContains(first_page, "Fehlte bei einem späteren Abruf")
        self.assertContains(first_page, f'href="{url}?seite=2"')
        second_page = self.client.get(url, {"seite": "2", "fragment": "1"}, secure=True)
        self.assertTemplateNotUsed(second_page, "base.html")
        self.assertEqual(len(second_page.context["page"]), len(measurements) - 50)
        self.assertContains(second_page, f'href="{url}?seite=1"')
        self.assertIn("no-store", second_page.headers["Cache-Control"])

    @patch("health.weight_history.timezone.localdate", return_value=date(2026, 12, 5))
    def test_outliers_are_preserved_in_table_and_excluded_from_all_aggregates(self, localdate):
        connection = self.connection(self.owner)
        start = datetime(2026, 11, 27, tzinfo=timezone.utc)
        weights = ["69", "70", "69", "10.125", "69", "68", "70", "70", "9.875"]
        for index, kilograms in enumerate(weights):
            point = WeightPoint(f"source-{index}", start + timedelta(days=index), Decimal(kilograms))
            WeightMeasurement.objects.create(
                connection=connection, source_key=point.source_key,
                encrypted_payload=point.encrypt(self.google.cipher), position=len(weights) - index,
            )

        url = reverse("health:overview")
        overview = self.client.get(url, secure=True)
        history = overview.context["history"]
        self.assertEqual(history["recent_count"], 7)
        self.assertEqual(history["latest"].kilograms, Decimal("70"))
        self.assertEqual(history["latest"].measured_at, start + timedelta(days=7))
        self.assertEqual(history["change"], Decimal("1"))
        self.assertEqual([point["weight"] for point in history["series"]], [69, 70, 69, 69, 68, 70, 70])
        self.assertEqual([point["average"] for point in history["series"][:-1]], [None] * 6)
        self.assertAlmostEqual(history["series"][-1]["average"], 485 / 7)
        self.assertContains(overview, "Auffällige Messwerte ansehen")
        self.assertNotContains(overview, "10,125 kg")
        self.assertNotContains(overview, "9,875 kg")
        self.assertEqual(WeightMeasurement.objects.filter(connection=connection).count(), len(weights))

        url = reverse("health:measurements")
        table = self.client.get(url, secure=True)
        self.assertContains(table, "Auffälliger Messwert", count=2)
        self.assertEqual(len(table.context["page"]), len(weights))
        review = self.client.get(url, {"auffaellig": "1", "fragment": "1"}, secure=True)
        self.assertEqual(len(review.context["page"]), 2)
        self.assertContains(review, "Alle Messwerte anzeigen")
        self.assertContains(review, "10,125 kg")
        self.assertContains(review, "9,875 kg")

    @patch("health.management.commands.sync_google_health.synchronize", return_value=(True, "Abgeglichen."))
    def test_scheduled_command_requires_active_personal_owner(self, synchronize_mock):
        self.other.is_active = False
        self.other.save(update_fields=["is_active"])
        for owner in (self.other, self.emergency):
            with self.assertRaises(CommandError):
                call_command("sync_google_health", owner.username)
        synchronize_mock.assert_not_called()
        output = StringIO()
        call_command("sync_google_health", self.owner.username, stdout=output)
        synchronize_mock.assert_called_once_with(self.owner, retry_blocked=False, archive_only=False)
        self.assertEqual(output.getvalue(), "Abgeglichen.\n")

    @patch("health.google.get_json")
    @patch("health.google.Client.refresh_access", return_value=("access-token", b"encrypted-refresh"))
    def test_fetch_follows_pages_and_deduplicates_resources(self, refresh_access, get_json):
        connection = self.connection(self.owner)
        point = {
            "name": "users/12345/dataTypes/weight/dataPoints/weight1",
            "weight": {
                "sampleTime": {"physicalTime": "2026-12-01T10:00:00Z"},
                "weightGrams": Decimal("80000.625"),
            },
        }
        get_json.side_effect = [
            {"dataPoints": [point], "nextPageToken": "next"},
            {"dataPoints": [point]},
        ]
        weights, _ = fetch_weights(connection, self.google)
        self.assertEqual([weight.kilograms for weight in weights], [Decimal("80.000625")])
        self.assertEqual(get_json.call_args.kwargs["params"]["pageToken"], "next")
        refresh_access.assert_called_once()

    @patch("health.sync.fetch_weights")
    def test_repeated_import_updates_and_permanently_retains_absent_measurements(self, fetch_weights_mock):
        connection = self.connection(self.owner)
        measurement = WeightPoint("source", datetime(2026, 12, 1, tzinfo=timezone.utc), Decimal("80.2"))
        fetch_weights_mock.return_value = ([measurement], bytes(connection.encrypted_refresh_token))
        self.assertTrue(synchronize(self.owner)[0])
        row = WeightMeasurement.objects.get(connection=connection)
        self.assertFalse(row.missing_once)
        self.assertNotIn(b"80.2", bytes(row.encrypted_payload))
        self.assertTrue(synchronize(self.owner)[0])
        self.assertEqual(WeightMeasurement.objects.get(connection=connection).pk, row.pk)

        fetch_weights_mock.return_value = ([], bytes(connection.encrypted_refresh_token))
        self.assertTrue(synchronize(self.owner)[0])
        row.refresh_from_db()
        self.assertTrue(row.missing_once)
        with patch("health.sync.fetch_weights", side_effect=HealthError(Error.NETWORK)):
            self.assertFalse(synchronize(self.owner)[0])
        self.assertTrue(WeightMeasurement.objects.filter(pk=row.pk).exists())
        self.assertTrue(synchronize(self.owner)[0])
        row.refresh_from_db()
        self.assertTrue(row.missing_once)
        fetch_weights_mock.return_value = ([measurement], bytes(connection.encrypted_refresh_token))
        self.assertTrue(synchronize(self.owner)[0])
        row.refresh_from_db()
        self.assertFalse(row.missing_once)
