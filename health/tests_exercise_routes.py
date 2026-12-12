import os
from datetime import timedelta
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account

from .archive_api import STREAMS, civil_day
from .exercise_routes import restart_exercise_history
from .google import Error, HealthError, data_cipher
from .models import ArchiveMeasurement, ArchiveStream, ExerciseRoute, GoogleHealthConnection
from .sync import synchronize
from .tests_tcx import tcx, trackpoint


@override_settings(WEBAUTHN_ORIGIN="https://app.example.com")
class WorkoutTests(TestCase):
    def setUp(self):
        day = timezone.now().date() - timedelta(days=1)
        self.day = day
        for context in (
            patch.dict(os.environ, {
                "GOOGLE_HEALTH_CLIENT_ID": "synthetic-client",
                "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-secret",
                "GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode(),
                "GOOGLE_HEALTH_ARCHIVE_START": day.isoformat(),
            }),
            patch.dict(STREAMS, {"exercise": STREAMS["exercise"]}, clear=True),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.user = get_user_model().objects.create_user("training")
        Account.objects.create(user=self.user)
        self.login(self.user)
        self.cipher = data_cipher()
        self.connection = GoogleHealthConnection.objects.create(
            owner=self.user, archive_authorized=True, routes_authorized=True,
            encrypted_google_user_id=self.cipher.encrypt(b"123"),
            encrypted_refresh_token=self.cipher.encrypt(b"token"),
            encrypted_archive_key=self.cipher.encrypt(b"private-index"),
        )
        self.content = tcx(f"<Lap><Track>{trackpoint(49.1, 9.2)}{trackpoint(49.2, 9.3)}</Track></Lap>")
        self.list_url = reverse("health:training") + "?monat=" + day.strftime("%Y-%m")
        refresh = patch("health.google.Client.refresh_access", return_value=("access", self.connection.encrypted_refresh_token))
        self.refresh = refresh.start()
        self.addCleanup(refresh.stop)
        export = patch("health.exercise_routes.fetch_tcx", return_value=self.content)
        self.export = export.start()
        self.addCleanup(export.stop)

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["account_epoch"] = user.account.epoch
        session.save()

    def workout(self, number="8123456789", gps=True, updated="2026-01-01T22:00:00Z"):
        return {
            "name": f"users/123/dataTypes/exercise/dataPoints/{number}",
            "exercise": {
                "displayName": "Wandern" if gps else "Yoga", "exerciseMetadata": {"hasGps": gps},
                "interval": {"startTime": f"{self.day}T08:00:00Z", "endTime": f"{self.day}T09:00:00Z",
                             "civilStartTime": civil_day(self.day)},
                "activeDuration": "3150s", "updateTime": updated, "metricsSummary": {"distanceMillimeters": 4500000},
            },
        }

    def run_sync(self, *workouts):
        ArchiveStream.objects.filter(connection=self.connection).update(last_fresh_at=None)
        with patch("health.archive_sync.request_page", return_value=(list(workouts), "")):
            return synchronize(self.user)

    def test_only_gps_downloaded_and_upserted_with_private_access_and_deletion(self):
        workouts = [self.workout(), self.workout("9", gps=False)]
        for _ in range(2):
            self.assertTrue(self.run_sync(*workouts)[0])
        self.assertEqual(self.export.call_count, 1)
        self.assertEqual(self.export.call_args.args[2], "8123456789")
        self.assertEqual(ArchiveMeasurement.objects.count(), 2)
        route = ExerciseRoute.objects.get()
        self.assertNotIn(b"8123456789", bytes(route.encrypted_identifier))
        self.assertNotIn(b"LatitudeDegrees", bytes(route.encrypted_tcx))
        self.assertFalse(route.pending)
        preview = reverse("health:route_preview", args=[route.measurement_id])
        download = reverse("health:route_download", args=[route.measurement_id])
        geometry = reverse("health:route_geometry", args=[route.measurement_id])
        result = self.client.get(self.list_url, secure=True)
        for text in ("Wandern", "Yoga", "52,5 min", "4,5 km", preview, download, geometry):
            self.assertContains(result, text)
        self.assertContains(result, "data-training-map-tiles checked")
        self.assertIn("https://tile.openstreetmap.org", result.headers["Content-Security-Policy"])
        self.assertNotContains(result, "8123456789")
        self.assertNotContains(result, "LatitudeDegrees")
        self.assertNotContains(result, "49.1")
        self.assertNotContains(result, "https://tile.openstreetmap.org")
        map_data = self.client.get(geometry, secure=True)
        self.assertEqual(map_data.json(), {"segments": [[[49.1, 9.2], [49.2, 9.3]]], "sampled": False})
        self.assertIn("no-store", map_data.headers["Cache-Control"])
        self.assertNotIn("https://tile.openstreetmap.org", map_data.headers["Content-Security-Policy"])
        image = self.client.get(preview, secure=True)
        self.assertEqual(image.headers["Content-Type"], "image/png")
        self.assertTrue(image.content.startswith(b"\x89PNG"))
        response = self.client.get(download, secure=True)
        self.assertEqual(response.content, self.content)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        other = get_user_model().objects.create_user("other")
        Account.objects.create(user=other)
        self.login(other)
        for url in (preview, download, geometry):
            self.assertEqual(self.client.get(url, secure=True).status_code, 404)
        self.login(self.user)
        self.client.post(reverse("health:remove"), secure=True)
        self.assertFalse(ExerciseRoute.objects.exists())
        self.assertEqual(self.client.get(geometry, secure=True).status_code, 404)

    def test_map_geometry_is_bounded_and_preserves_segment_breaks(self):
        first = "".join(trackpoint(latitude, 9) for latitude in (51, 52, 53))
        second = "".join(trackpoint(latitude, 10) for latitude in (54, 55, 56))
        self.export.return_value = tcx(f"<Lap><Track>{first}</Track><Track>{second}</Track></Lap>")
        self.assertTrue(self.run_sync(self.workout())[0])
        url = reverse("health:route_geometry", args=[ExerciseRoute.objects.get().measurement_id])
        with patch("health.training.MAP_POINT_LIMIT", 4):
            data = self.client.get(url, secure=True).json()
        self.assertEqual(data, {"segments": [[[51, 9], [52, 9]], [[54, 10], [56, 10]]], "sampled": True})
        self.client.logout()
        self.assertEqual(self.client.get(url, secure=True).status_code, 302)

    def test_regrant_revisits_only_exercise_and_keeps_old_summaries(self):
        self.connection.routes_authorized = False
        self.connection.save()
        self.assertTrue(self.run_sync(self.workout())[0])
        self.export.assert_not_called()
        self.assertFalse(ExerciseRoute.objects.exists())
        saved = ArchiveMeasurement.objects.get()
        other = ArchiveStream.objects.create(connection=self.connection, kind="steps-day", history_before=self.day)
        self.connection.routes_authorized = True
        self.connection.save(update_fields=["routes_authorized"])
        restart_exercise_history(self.connection)
        other.refresh_from_db()
        self.assertEqual(other.history_before, self.day)
        self.assertIsNone(ArchiveStream.objects.get(kind="exercise").fresh_until)
        self.assertTrue(self.run_sync(self.workout())[0])
        self.assertEqual(ExerciseRoute.objects.get().measurement_id, saved.pk)
        self.export.assert_called_once()

    def test_revised_export_keeps_previous_file_if_retry_needed(self):
        self.assertTrue(self.run_sync(self.workout())[0])
        self.export.side_effect = HealthError(Error.RESPONSE)
        self.assertTrue(self.run_sync(self.workout(updated="2026-02-01T12:00:00Z"))[0])
        route = ExerciseRoute.objects.get()
        self.assertTrue(route.pending)
        self.assertEqual(route.last_error, Error.RESPONSE)
        self.assertEqual(self.cipher.decrypt(bytes(route.encrypted_tcx)), self.content)
        self.assertContains(self.client.get(self.list_url, secure=True), "Ältere Archivkopie")
        self.export.side_effect = None
        self.assertTrue(synchronize(self.user, retry_blocked=True)[0])
        route.refresh_from_db()
        self.assertFalse(route.pending)
        self.assertEqual(route.last_error, "")
        self.assertNotContains(self.client.get(self.list_url, secure=True), "Ältere Archivkopie")

    def test_removed_gps_stops_exports_and_marks_the_archived_copy(self):
        self.assertTrue(self.run_sync(self.workout())[0])
        self.assertTrue(self.run_sync(self.workout(gps=False))[0])
        self.export.assert_called_once()
        self.assertContains(self.client.get(self.list_url, secure=True), "Ältere Archivkopie")
        route = ExerciseRoute.objects.get()
        self.assertFalse(route.pending)
        self.assertEqual(self.cipher.decrypt(bytes(route.encrypted_tcx)), self.content)
        self.assertTrue(self.run_sync(self.workout())[0])
        self.assertEqual(self.export.call_count, 2)

    def test_rate_limit_preserves_page_and_stops_other_exports(self):
        self.export.side_effect = HealthError(Error.RATE_LIMIT, 120)
        self.assertFalse(self.run_sync(self.workout("1"), self.workout("2"))[0])
        self.export.assert_called_once()
        self.connection.refresh_from_db()
        self.assertGreater(self.connection.retry_at, timezone.now())
        self.assertFalse(self.connection.sync_id)
        self.assertEqual(ExerciseRoute.objects.filter(pending=True).count(), 2)
        self.assertEqual(ArchiveMeasurement.objects.count(), 2)

    @patch("health.archive_sync.ROUTE_BUDGET", 1)
    def test_queue_continues_on_idle_run_without_reloading_finished_streams(self):
        self.assertTrue(self.run_sync(self.workout("1"), self.workout("2"))[0])
        self.assertEqual(ExerciseRoute.objects.filter(pending=True).count(), 1)
        with patch("health.archive_sync.request_page") as fetch:
            self.assertTrue(synchronize(self.user)[0])
            self.assertFalse(ExerciseRoute.objects.filter(pending=True).exists())
            self.refresh.reset_mock()
            self.assertTrue(synchronize(self.user)[0])
            fetch.assert_not_called()
            self.refresh.assert_not_called()

    def test_connection_change_during_export_aborts_save(self):
        def replace(*args):
            GoogleHealthConnection.objects.filter(pk=self.connection.pk).update(sync_id=None, routes_authorized=False)
            return self.content
        self.export.side_effect = replace
        self.assertFalse(self.run_sync(self.workout())[0])
        self.assertIsNone(ExerciseRoute.objects.get().encrypted_tcx)
