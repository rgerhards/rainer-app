import os
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Account

from .google import LOCATION_SCOPE, SCOPES, data_cipher
from .models import ArchiveMeasurement, ArchiveStream, ExerciseRoute, GoogleHealthAuthorization, GoogleHealthConnection


@override_settings(WEBAUTHN_ORIGIN="https://app.example.com")
class RouteConsentTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "GOOGLE_HEALTH_CLIENT_ID": "synthetic-client",
            "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-secret",
            "GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode(),
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.cipher = data_cipher()
        self.owner = get_user_model().objects.create_user("routes-owner")
        account = Account.objects.create(user=self.owner)
        self.client.force_login(self.owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    def request_consent(self, *, routes=False):
        form = {"archive_consent": "1"}
        if routes:
            form["routes_consent"] = "1"
        response = self.client.post(reverse("health:connect"), form, secure=True)
        params = parse_qs(urlsplit(response.context["auth_url"]).query)
        requested = (*SCOPES, LOCATION_SCOPE) if routes else SCOPES
        self.assertEqual(params["scope"][0].split(), list(requested))
        self.assertEqual(GoogleHealthAuthorization.objects.get(owner=self.owner).routes_consent, routes)
        return params["state"][0]

    def callback(self, state, scopes, **params):
        with (
            patch("health.google.Flow.fetch_token", return_value={
                "access_token": "synthetic-access-token", "refresh_token": "replacement", "scope": scopes,
            }),
            patch("health.google.get_json", return_value={"healthUserId": "12345"}),
        ):
            response = self.client.get(reverse("health:oauth_callback"), {
                "state": state, "code": "synthetic-code", **params,
            }, secure=True)
        self.assertRedirects(response, reverse("health:overview"), fetch_redirect_response=False)
        self.assertFalse(GoogleHealthAuthorization.objects.filter(owner=self.owner).exists())

    def test_routes_are_opt_in_and_cannot_be_enabled_by_callback_parameters(self):
        response = self.client.get(reverse("health:disclosure"), secure=True)
        self.assertContains(response, '<input type="checkbox" name="routes_consent" value="1">', html=True)

        state = self.request_consent()
        with patch("health.exercise_routes.restart_exercise_history") as restart:
            self.callback(state, (*SCOPES, LOCATION_SCOPE), routes_consent="1")

        restart.assert_not_called()
        connection = GoogleHealthConnection.objects.get(owner=self.owner)
        self.assertTrue(connection.archive_authorized)
        self.assertFalse(connection.routes_authorized)

    def test_missing_google_location_scope_preserves_existing_connection(self):
        token = self.cipher.encrypt(b"previous")
        connection = GoogleHealthConnection.objects.create(
            owner=self.owner, archive_authorized=True,
            encrypted_google_user_id=self.cipher.encrypt(b"12345"), encrypted_refresh_token=token,
        )
        state = self.request_consent(routes=True)
        with patch("health.exercise_routes.restart_exercise_history") as restart:
            self.callback(state, " ".join(SCOPES))

        restart.assert_not_called()
        connection.refresh_from_db()
        self.assertFalse(connection.routes_authorized)
        self.assertEqual(bytes(connection.encrypted_refresh_token), token)

    def test_first_grant_and_regrant_restart_exercise_history_without_removing_archive(self):
        route_scopes = (*SCOPES, LOCATION_SCOPE)
        with patch("health.exercise_routes.restart_exercise_history") as restart:
            self.callback(self.request_consent(routes=True), route_scopes)
            connection = GoogleHealthConnection.objects.get(owner=self.owner)
            self.assertTrue(connection.routes_authorized)
            self.assertEqual(self.cipher.decrypt(bytes(connection.encrypted_refresh_token)), b"replacement")
            restart.assert_called_once_with(connection)

            response = self.client.get(reverse("health:disclosure"), secure=True)
            self.assertContains(response, '<input type="checkbox" name="routes_consent" value="1" checked>', html=True)
            stream = ArchiveStream.objects.create(connection=connection, kind="exercise")
            measurement = ArchiveMeasurement.objects.create(
                stream=stream, source_key="exercise", day_key="day", encrypted_payload=self.cipher.encrypt(b"exercise"),
            )
            route = ExerciseRoute.objects.create(
                measurement=measurement, encrypted_identifier=self.cipher.encrypt(b"synthetic-exercise-id"),
                revision="synthetic-revision", encrypted_tcx=self.cipher.encrypt(b"synthetic-tcx"), pending=False,
            )

            self.callback(self.request_consent(routes=True), route_scopes)
            restart.assert_called_once()
            self.callback(self.request_consent(), SCOPES)
            connection.refresh_from_db()
            self.assertFalse(connection.routes_authorized)
            restart.assert_called_once()
            route.refresh_from_db()
            self.assertEqual(self.cipher.decrypt(bytes(route.encrypted_tcx)), b"synthetic-tcx")

            self.callback(self.request_consent(routes=True), route_scopes)
            connection.refresh_from_db()
            self.assertTrue(connection.routes_authorized)
            self.assertEqual(restart.call_count, 2)
            restart.assert_called_with(connection)
