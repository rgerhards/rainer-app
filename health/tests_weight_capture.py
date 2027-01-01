import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone as django_timezone

from core.tests.profiles import full_account

from .google import SCOPES, WEIGHT_WRITE_SCOPE, Error, HealthError, data_cipher, parse_weight
from .models import CapturedWeight, GoogleHealthConnection
from .sync import store_weights
from .weight_capture import capture_weight, export_due_weight, latest_weight, weight_observations


@override_settings(WEBAUTHN_ORIGIN="https://app.example.com")
class WeightCaptureTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "GOOGLE_HEALTH_CLIENT_ID": "synthetic-client",
            "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-secret",
            "GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode(),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.cipher = data_cipher()
        self.owner = get_user_model().objects.create_user("weight-owner")
        self.other = get_user_model().objects.create_user("weight-other")
        self.measured_at = datetime(2026, 12, 31, 8, 25, tzinfo=timezone(timedelta(hours=1)))
        self.kilograms = Decimal("82.45")
        self.client_id = uuid4()
        self.resource = "users/12345/dataTypes/weight/dataPoints"
        self.name = f"{self.resource}/synthetic-remote-id"
        self.operation = {"done": True, "response": {"name": self.name}}

    def connection(self, *, write_authorized=True):
        return GoogleHealthConnection.objects.create(
            owner=self.owner, archive_authorized=True, weight_write_authorized=write_authorized,
            encrypted_google_user_id=self.cipher.encrypt(b"12345"),
            encrypted_refresh_token=self.cipher.encrypt(b"original"),
        )

    def save(self, **overrides):
        data = {"kilograms": self.kilograms, "measured_at": self.measured_at, "client_id": self.client_id}
        return capture_weight(self.owner, **(data | overrides))

    def refresh_access(self):
        return patch("health.weight_capture.Client.refresh_access", return_value=(
            "access-token", self.cipher.encrypt(b"refreshed"),
        ))

    def test_local_capture_is_encrypted_owner_scoped_and_idempotent(self):
        with patch("health.weight_capture.get_json") as google:
            local = self.save()
            connection = self.connection(write_authorized=False)
            self.assertEqual(self.save(measured_at=self.measured_at.astimezone(timezone.utc)).pk, local.pk)
            with self.assertRaises(ValidationError) as failure:
                self.save(kilograms=Decimal("80"))
            self.assertEqual(failure.exception.code, "conflict")
            google.assert_not_called()
        self.assertNotIn(b"82.45", bytes(local.encrypted_payload))
        self.assertNotIn(b"2026-12-31", bytes(local.encrypted_payload))
        connection.delete()
        self.assertFalse(CapturedWeight.objects.get(pk=local.pk).exported)
        self.assertIsNone(latest_weight(self.other))
        self.assertEqual(latest_weight(self.owner).kilograms, self.kilograms)
        self.assertEqual(len(weight_observations(self.owner)), 1)

    def test_successful_export_is_sent_once_and_downstream_import_is_deduplicated(self):
        connection = self.connection()
        with self.refresh_access(), patch("health.weight_capture.get_json", return_value=self.operation) as google:
            saved = self.save()
            self.assertTrue(saved.exported)
            self.assertTrue(self.save().exported)
            google.assert_called_once()
            session, token, resource = google.call_args.args
            self.assertEqual((token, resource), ("access-token", self.resource))
            payload = google.call_args.kwargs["body"]
            self.assertEqual(payload["weight"]["sampleTime"], {
                "physicalTime": "2026-12-31T07:25:00Z", "utcOffset": "3600s",
            })
            self.assertEqual(payload["weight"]["weightGrams"], 82450)
        point = parse_weight("12345", {
            "name": self.name,
            "weight": {**payload["weight"], "weightGrams": Decimal("82450")},
        })
        store_weights(connection, [point], self.cipher)
        self.assertEqual(len(weight_observations(self.owner)), 1)
        self.assertEqual(latest_weight(self.owner).export_label, "An Google Health übertragen")
        connection.delete()
        self.assertEqual(len(weight_observations(self.owner)), 1)

    def test_rate_limit_retries_an_explicitly_rejected_write(self):
        self.connection()
        with self.refresh_access(), patch("health.weight_capture.get_json") as google:
            google.side_effect = [HealthError(Error.RATE_LIMIT, 120), self.operation]
            saved = self.save()
            self.assertEqual(saved.export_state, CapturedWeight.ExportState.PENDING)
            export_due_weight(self.owner)
            self.assertEqual(google.call_count, 1)
            CapturedWeight.objects.filter(pk=saved.pk).update(retry_at=django_timezone.now())
            export_due_weight(self.owner)
            self.assertEqual(google.call_count, 2)
            saved.refresh_from_db()
            self.assertTrue(saved.exported)

    def test_ambiguous_write_only_checks_google_and_reconciles_matching_read(self):
        self.connection()
        with self.refresh_access(), patch("health.weight_capture.get_json") as google:
            google.side_effect = HealthError(Error.NETWORK)
            saved = self.save()
            self.assertEqual(saved.export_state, CapturedWeight.ExportState.UNCERTAIN)
            written = google.call_args.kwargs["body"]
            self.assertFalse(self.save().exported)
            google.assert_called_once()
            CapturedWeight.objects.filter(pk=saved.pk).update(retry_at=django_timezone.now())
            google.side_effect = [
                {"nextPageToken": "continuation"},
                {"dataPoints": [{
                    "name": self.name,
                    "weight": {**written["weight"], "weightGrams": Decimal("82450")},
                }]},
            ]
            export_due_weight(self.owner)
            self.assertEqual(google.call_count, 3)
            self.assertNotIn("body", google.call_args.kwargs)
            self.assertEqual(google.call_args.kwargs["params"]["pageToken"], "continuation")
            saved.refresh_from_db()
            self.assertTrue(saved.exported)

    def test_write_scope_is_explicit_and_withdrawal_cancels_pending_export(self):
        account = full_account(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

        def consent(*, write, granted_scopes):
            form = {"archive_consent": "1"}
            if write:
                form["weight_write_consent"] = "1"
            response = self.client.post(reverse("health:connect"), form, secure=True)
            params = parse_qs(urlsplit(response.context["auth_url"]).query)
            self.assertEqual(WEIGHT_WRITE_SCOPE in params["scope"][0].split(), write)
            with (
                patch("health.google.Flow.fetch_token", return_value={
                    "access_token": "access-token", "refresh_token": "new-refresh", "scope": granted_scopes,
                }),
                patch("health.google.get_json", return_value={"healthUserId": "12345"}),
            ):
                self.client.get(reverse("health:oauth_callback"), {
                    "state": params["state"][0], "code": "code", "weight_write_consent": "1",
                }, secure=True)

        consent(write=True, granted_scopes=SCOPES)
        self.assertFalse(GoogleHealthConnection.objects.filter(owner=self.owner).exists())
        consent(write=False, granted_scopes=SCOPES)
        self.assertFalse(GoogleHealthConnection.objects.get(owner=self.owner).weight_write_authorized)
        consent(write=True, granted_scopes=(*SCOPES, WEIGHT_WRITE_SCOPE))
        self.assertTrue(GoogleHealthConnection.objects.get(owner=self.owner).weight_write_authorized)
        with patch("health.weight_capture.Client.refresh_access", side_effect=HealthError(Error.NETWORK)):
            pending = self.save()
        self.assertIsNotNone(pending.export_connection_id)
        consent(write=False, granted_scopes=SCOPES)
        consent(write=True, granted_scopes=(*SCOPES, WEIGHT_WRITE_SCOPE))
        with patch("health.weight_capture.get_json") as google:
            export_due_weight(self.owner)
            google.assert_not_called()
        pending.refresh_from_db()
        self.assertIsNone(pending.export_connection_id)
        self.assertFalse(pending.exported)
