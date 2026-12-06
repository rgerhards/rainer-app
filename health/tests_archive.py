import json
import os
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from accounts.models import Account

from .archive_api import STREAMS, archive_key, civil_day, parse_point, request_page
from .archive_sync import WINDOW_PAGE_LIMIT, fresh_cutoff, morning_cutoff, next_window, refresh_due
from .google import Error, HealthError, data_cipher
from .models import ArchiveMeasurement, ArchiveStream, GoogleHealthConnection
from .sync import synchronize


class ArchiveAPITests(SimpleTestCase):
    @patch("health.archive_api.time.sleep")
    @patch("health.archive_api.get_json")
    def test_hourly_rollup_keeps_the_same_body_across_transient_retries(self, get_json, sleep):
        get_json.side_effect = [
            HealthError(Error.RATE_LIMIT, 1),
            HealthError(Error.NETWORK),
            {"rollupDataPoints": [], "nextPageToken": "continuation"},
        ]
        spec = STREAMS["steps-hour"]
        when = date(2026, 10, 25)
        with patch("health.archive_api.time.monotonic", return_value=0):
            page = request_page(None, "token", "123", spec, when, when + timedelta(days=1), "prior", 35)
        self.assertEqual(page, ([], "continuation"))
        self.assertEqual(get_json.call_count, 3)
        for call in get_json.call_args_list:
            self.assertTrue(call.args[2].endswith("/steps/dataPoints:rollUp"))
            self.assertEqual(call.kwargs["body"], {
                "pageSize": 1000, "pageToken": "prior", "windowSize": "3600s",
                "range": {"startTime": "2026-10-25T00:00:00Z", "endTime": "2026-10-26T00:00:00Z"},
            })
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 1])

    @patch("health.archive_api.get_json", return_value={})
    def test_list_filters_use_documented_clock_and_session_page_size(self, get_json):
        start, end = date(2026, 10, 25), date(2026, 10, 26)
        examples = (
            ("sleep", "sleep.interval.civil_end_time", "2026-10-25", "2026-10-26", 25),
            ("exercise", "exercise.interval.civil_start_time", "2026-10-25", "2026-10-26", 25),
            ("hrv-day", "daily_heart_rate_variability.date", "2026-10-25", "2026-10-26", 1000),
            ("heart-rate", "heart_rate.sample_time.physical_time", "2026-10-25T00:00:00Z", "2026-10-26T00:00:00Z", 1000),
        )
        for kind, filter_field, beginning, ending, size in examples:
            with self.subTest(kind=kind), patch("health.archive_api.time.monotonic", return_value=0):
                request_page(None, "token", "123", STREAMS[kind], start, end, "", 35)
                self.assertEqual(get_json.call_args.kwargs["params"], {
                    "pageSize": size, "filter": f'{filter_field} >= "{beginning}" AND {filter_field} < "{ending}"',
                })

    def test_sleep_end_uses_recorded_local_day_and_missing_duration_stays_missing(self):
        day = date(2026, 10, 25)
        point = {"sleep": {"interval": {
            "startTime": "2026-10-24T20:00:00Z", "endTime": "2026-10-24T23:30:00Z",
            "civilEndTime": civil_day(day), "endUtcOffset": "7200s",
        }}}
        parsed = parse_point("private-key", "123", STREAMS["sleep"], point, day, day + timedelta(days=1))
        self.assertEqual(parsed.day, day)
        self.assertEqual(parsed.payload["metrics"], {})
        self.assertEqual(parsed.payload["time"]["endUtcOffset"], "7200s")

    def test_window_selection_reserves_history_for_the_historical_phase(self):
        now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        stream = SimpleNamespace(
            window_start=None, fresh_until=now.date(), history_before=date(2026, 11, 1),
            last_fresh_at=now - timedelta(days=1), last_error="",
        )
        first = date(2026, 1, 1)
        self.assertEqual(next_window(stream, STREAMS["heart-rate"], first, now, historical=True), (
            date(2026, 10, 29), date(2026, 11, 1), True,
        ))
        self.assertEqual(next_window(stream, STREAMS["heart-rate"], first, now), (
            date(2026, 12, 3), date(2026, 12, 6), False,
        ))

    def test_weekday_cutoff_uses_berlin_clock_in_summer_and_winter(self):
        for month, day, utc_hour in ((1, 5, 6), (7, 6, 5)):
            with self.subTest(month=month):
                cutoff = datetime(2026, month, day, utc_hour, 30, tzinfo=timezone.utc)
                latest = cutoff - timedelta(minutes=5)
                tomorrow = cutoff.date() + timedelta(days=1)
                self.assertFalse(refresh_due(tomorrow, latest, latest))
                self.assertEqual(morning_cutoff(cutoff), cutoff)
                self.assertTrue(refresh_due(tomorrow, latest, cutoff))
                self.assertFalse(refresh_due(tomorrow, cutoff, cutoff))

    def test_hourly_cutoff_includes_weekends_and_stops_at_22_berlin_time(self):
        now = datetime(2026, 7, 5, 6, tzinfo=timezone.utc)
        yesterday = now - timedelta(hours=10)
        self.assertEqual(fresh_cutoff(now - timedelta(minutes=1)), yesterday)
        self.assertEqual(fresh_cutoff(now), now)
        tomorrow = now + timedelta(days=1, hours=-4)
        final = now + timedelta(hours=14)
        self.assertEqual(fresh_cutoff(tomorrow), final)
        self.assertFalse(refresh_due(tomorrow.date(), final, tomorrow))
        self.assertTrue(refresh_due(tomorrow.date(), final, tomorrow + timedelta(hours=4)))


@override_settings(WEBAUTHN_ORIGIN="https://app.example.com")
class ArchiveSyncTests(TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "GOOGLE_HEALTH_CLIENT_ID": "synthetic-client",
            "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-secret",
            "GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode(),
            "GOOGLE_HEALTH_ARCHIVE_START": "2020-01-01",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.owner = get_user_model().objects.create_user("archiv-owner")
        self.owner_account = Account.objects.create(user=self.owner)
        self.cipher = data_cipher()
        self.connection = GoogleHealthConnection.objects.create(
            owner=self.owner, archive_authorized=True,
            encrypted_google_user_id=self.cipher.encrypt(b"123"),
            encrypted_refresh_token=self.cipher.encrypt(b"token"),
            encrypted_archive_key=self.cipher.encrypt(b"synthetic-index-key"),
        )
        self.day = datetime.now(timezone.utc).date() - timedelta(days=1)

    def login(self, owner, account):
        self.client.force_login(owner)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()

    @patch("health.google.Client.refresh_access")
    def test_scheduled_archive_sync_does_not_use_weight_only_grant(self, refresh_access):
        self.connection.archive_authorized = False
        self.connection.save(update_fields=["archive_authorized"])
        with self.assertRaisesMessage(CommandError, "keine Archivfreigabe"):
            call_command("sync_google_health", self.owner.username, archive_only=True)
        refresh_access.assert_not_called()
        self.connection.refresh_from_db()
        self.assertIsNone(self.connection.last_started_at)

    @patch("health.management.commands.google_health_sync_status.timezone.now")
    @patch("health.google.Client.refresh_access")
    def test_status_distinguishes_incomplete_and_blocked_from_completed_history(self, refresh_access, now):
        now.return_value = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        last_day = now.return_value.date()
        first_day = date(2020, 1, 1)
        weight = ArchiveStream.objects.create(
            connection=self.connection, kind="weight", history_before=first_day,
            fresh_until=last_day + timedelta(days=1), last_fresh_at=now.return_value,
        )
        pulse = ArchiveStream.objects.create(
            connection=self.connection, kind="heart-rate", history_before=last_day, fresh_until=last_day,
            window_start=last_day - timedelta(days=1), window_end=last_day, window_backfill=True,
            page_number=3, last_error=Error.PAGE_BLOCKED,
            encrypted_page_token=self.cipher.encrypt(b"synthetic-private-cursor"),
        )

        def read_status():
            output = StringIO()
            call_command("google_health_sync_status", self.owner.username, stdout=output)
            self.assertNotIn("token", output.getvalue())
            self.assertNotIn(self.owner.username, output.getvalue())
            return json.loads(output.getvalue())

        status = read_status()
        streams = {stream["kind"]: stream for stream in status["streams"]}
        self.assertFalse(status["history_complete"])
        self.assertTrue(status["any_blocked"])
        self.assertTrue(status["any_refresh_due"])
        self.assertEqual(len(streams), len(STREAMS))
        self.assertTrue(streams["weight"]["history_complete"])
        self.assertFalse(streams["weight"]["refresh_due"])
        self.assertEqual(streams["heart-rate"]["last_error"], Error.PAGE_BLOCKED)
        self.assertEqual(streams["heart-rate"]["window_pages_saved"], 3)
        self.assertIsNone(streams["sleep"]["history_before"])

        pulse.delete()
        with patch.dict(STREAMS, {"weight": STREAMS["weight"]}, clear=True):
            weight.last_fresh_at -= timedelta(hours=5)
            weight.save(update_fields=["last_fresh_at"])
            status = read_status()
            self.assertTrue(status["history_complete"])
            self.assertFalse(status["any_blocked"])
            self.assertTrue(status["any_refresh_due"])
        refresh_access.assert_not_called()

    @patch.dict(STREAMS, {"weight": STREAMS["weight"], "heart-rate": STREAMS["heart-rate"]}, clear=True)
    @patch("health.archive_sync.PAGE_BUDGET", 2)
    @patch("health.archive_sync.request_page")
    @patch("health.google.Client.refresh_access")
    def test_scheduled_run_puts_all_fresh_pages_before_existing_history(self, refresh_access, request_page_mock):
        refresh_access.return_value = ("synthetic", self.connection.encrypted_refresh_token)
        history_end = self.day - timedelta(days=10)
        history_start = history_end - timedelta(days=3)
        pulse_stream = ArchiveStream.objects.create(
            connection=self.connection, kind="heart-rate", history_before=history_end,
            fresh_until=self.day + timedelta(days=1),
            window_start=history_start, window_end=history_end, window_backfill=True, page_number=3,
            encrypted_page_token=self.cipher.encrypt(b"historical-cursor"),
        )
        request_page_mock.side_effect = (([], "fresh-cursor"), ([], ""), ([], ""), ([], "more-history"))

        call_command("sync_google_health", self.owner.username, scheduled=True, stdout=StringIO())
        self.assertEqual([call.args[6] for call in request_page_mock.call_args_list], [
            "", "", "fresh-cursor", "historical-cursor",
        ])
        self.assertEqual(request_page_mock.call_args.args[4:6], (history_start, history_end))
        pulse_stream.refresh_from_db()
        self.assertEqual(pulse_stream.page_number, 4)
        self.assertEqual(pulse_stream.paused_backfill, {})

    @patch.dict(STREAMS, {"heart-rate": STREAMS["heart-rate"]}, clear=True)
    @patch("health.archive_sync.request_page")
    @patch("health.google.Client.refresh_access")
    def test_fresh_rate_limit_persists_both_checkpoints_without_resuming_history(self, refresh_access, request_page_mock):
        refresh_access.return_value = ("synthetic", self.connection.encrypted_refresh_token)
        stream = ArchiveStream.objects.create(
            connection=self.connection, kind="heart-rate", history_before=self.day, fresh_until=self.day,
            window_start=self.day - timedelta(days=3), window_end=self.day, window_backfill=True, page_number=2,
            encrypted_page_token=self.cipher.encrypt(b"historical-cursor"),
        )
        request_page_mock.side_effect = ([], "current-cursor"), HealthError(Error.RATE_LIMIT, 60)
        with self.assertRaisesMessage(CommandError, str(HealthError(Error.RATE_LIMIT))):
            call_command("sync_google_health", self.owner.username, scheduled=True, stdout=StringIO())
        stream.refresh_from_db()
        self.assertEqual(request_page_mock.call_count, 2)
        self.assertFalse(stream.window_backfill)
        self.assertEqual(self.cipher.decrypt(bytes(stream.encrypted_page_token)), b"current-cursor")
        self.assertEqual(self.cipher.decrypt(bytes(stream.encrypted_paused_backfill_token)), b"historical-cursor")
        self.assertEqual(stream.paused_backfill["page_number"], 2)

    @patch.dict(STREAMS, {"weight": STREAMS["weight"]}, clear=True)
    @patch("health.archive_sync.timezone.now", return_value=datetime(2026, 7, 5, 6, 30, tzinfo=timezone.utc))
    @patch("health.google.Client.refresh_access")
    def test_idle_maintenance_tick_does_not_make_an_oauth_request(self, refresh_access, now):
        ArchiveStream.objects.create(
            connection=self.connection, kind="weight", history_before=date(2020, 1, 1),
            fresh_until=now.return_value.date() + timedelta(days=1), last_fresh_at=now.return_value,
        )
        call_command("sync_google_health", self.owner.username, scheduled=True, stdout=StringIO())
        refresh_access.assert_not_called()

    @patch.dict(STREAMS, {"heart-rate": STREAMS["heart-rate"]}, clear=True)
    @patch("health.archive_sync.PAGE_BUDGET", 1)
    @patch("health.archive_sync.request_page")
    @patch("health.google.Client.refresh_access")
    def test_dense_window_splits_and_repeated_single_day_token_errors_can_be_retried_manually(
        self, refresh_access, request_page_mock,
    ):
        refresh_access.return_value = ("synthetic", self.connection.encrypted_refresh_token)
        end = self.day + timedelta(days=1)
        stream = ArchiveStream.objects.create(
            connection=self.connection, kind="heart-rate", window_start=end - timedelta(days=3), window_end=end,
            encrypted_page_token=self.cipher.encrypt(b"previous-page"), page_number=WINDOW_PAGE_LIMIT - 1,
        )
        request_page_mock.side_effect = [
            ([], "still-more"),
            HealthError(Error.PAGE_TOKEN),
            HealthError(Error.PAGE_TOKEN),
            HealthError(Error.PAGE_TOKEN),
            ([], ""),
        ]
        self.assertFalse(synchronize(self.owner)[0])
        stream.refresh_from_db()
        self.assertEqual((stream.window_start, stream.window_end), (self.day, end))
        self.assertEqual(stream.page_number, 0)
        for _ in range(3):
            self.assertFalse(synchronize(self.owner)[0])
        stream.refresh_from_db()
        self.assertEqual(stream.last_error, Error.PAGE_BLOCKED)
        self.assertIsNone(stream.fresh_until)
        self.assertFalse(synchronize(self.owner)[0])
        self.assertEqual(request_page_mock.call_count, 4)
        self.assertTrue(synchronize(self.owner, retry_blocked=True)[0])
        stream.refresh_from_db()
        self.assertEqual(stream.fresh_until, end)
        self.assertFalse(stream.last_error)

    @patch.dict(STREAMS, {"steps-day": STREAMS["steps-day"]}, clear=True)
    @patch("health.archive_sync.PAGE_BUDGET", 1)
    @patch("health.archive_sync.request_page")
    @patch("health.google.Client.refresh_access")
    def test_page_resume_rate_limiting_idempotency_and_private_display(self, refresh_access, request_page_mock):
        refresh_access.return_value = ("synthetic", self.connection.encrypted_refresh_token)
        step_point = {
            "civilStartTime": civil_day(self.day),
            "civilEndTime": civil_day(self.day + timedelta(days=1)),
            "steps": {"countSum": "0"},
        }
        gap = {key: value for key, value in step_point.items() if key != "steps"}
        request_page_mock.side_effect = [
            ([gap, step_point], "next-page"),
            HealthError(Error.RATE_LIMIT, 60),
            HealthError(Error.PAGE_TOKEN),
            ([step_point], ""),
        ]

        self.assertTrue(synchronize(self.owner)[0])
        record = ArchiveMeasurement.objects.get()
        stream = ArchiveStream.objects.get()
        self.assertIsNone(stream.fresh_until)
        self.assertEqual(self.cipher.decrypt(bytes(stream.encrypted_page_token)), b"next-page")
        self.assertEqual(record.day_key, archive_key("synthetic-index-key", "day", self.day.isoformat()))
        self.assertNotIn(self.day.isoformat().encode(), bytes(record.encrypted_payload))

        self.assertFalse(synchronize(self.owner)[0])
        self.assertFalse(synchronize(self.owner)[0])
        self.assertEqual(request_page_mock.call_count, 2)
        self.assertEqual(ArchiveMeasurement.objects.get().pk, record.pk)
        GoogleHealthConnection.objects.filter(pk=self.connection.pk).update(retry_at=None)

        self.assertFalse(synchronize(self.owner)[0])
        stream.refresh_from_db()
        self.assertIsNone(stream.encrypted_page_token)
        self.assertIsNotNone(stream.window_start)
        self.assertTrue(synchronize(self.owner)[0])
        self.assertEqual([call.args[6] for call in request_page_mock.call_args_list], [
            "", "next-page", "next-page", "",
        ])
        self.assertEqual(ArchiveMeasurement.objects.get().pk, record.pk)
        stream.refresh_from_db()
        self.assertIsNotNone(stream.fresh_until)
        self.assertIsNone(stream.window_start)

        self.login(self.owner, self.owner_account)
        with self.settings(SECRET_KEY="rotated-django-key", SECRET_KEY_FALLBACKS=[self.settings_secret()]):
            response = self.client.get(reverse("health:archive"), {"typ": "steps-day", "tag": self.day}, secure=True)
        self.assertContains(response, "Schritte 0", count=1)
        self.assertIn("no-store", response.headers["Cache-Control"])

        other = get_user_model().objects.create_user("other-person")
        self.login(other, Account.objects.create(user=other))
        response = self.client.get(reverse("health:archive"), {"typ": "steps-day", "tag": self.day}, secure=True)
        self.assertRedirects(response, reverse("health:overview"), fetch_redirect_response=False)

    @staticmethod
    def settings_secret():
        from django.conf import settings

        return settings.SECRET_KEY
