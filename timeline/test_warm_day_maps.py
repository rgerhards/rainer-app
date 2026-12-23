import os
from datetime import date, datetime, timedelta
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils.timezone import localdate

from accounts.models import Account

from .day_cache import day_key
from .management.commands.warm_day_maps import MISSING_DAYS_PER_NIGHT, RECENT_DAYS
from .models import DayMapCache, TimelinePoint, TimelineRecord


COMMAND = "timeline.management.commands.warm_day_maps"


class WarmDayMapsTests(TestCase):
    today = date(2026, 12, 22)

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("map-owner")
        cls.other = get_user_model().objects.create_user("map-other")
        Account.objects.create(user=cls.owner)
        Account.objects.create(user=cls.other)

    def timeline_record(self, start, end=None, owner=None, point=True):
        record = TimelineRecord.objects.create(
            owner=owner or self.owner, kind="visit", local_start=start, local_end=end, sha256=start.isoformat(),
        )
        if point:
            TimelinePoint.objects.create(record=record, ordinal=0, latitude=49, longitude=9)

    def run_warmup(self, mode="recent"):
        stdout = StringIO()
        with patch(f"{COMMAND}.timezone.localdate", side_effect=self.localdate), patch(
            f"{COMMAND}.cached_day_map",
        ) as cached:
            call_command("warm_day_maps", self.owner.username, mode=mode, stdout=stdout)
        calls = [args for args, kwargs in cached.call_args_list]
        self.assertTrue(all(owner == self.owner for owner, _ in calls))
        self.assertEqual(stdout.getvalue().strip(), f"Tageskarten geprüft: {len(calls)}")
        return [day for _, day in calls]

    def localdate(self, value=None):
        return self.today if value is None else localdate(value)

    def test_recent_refreshes_seven_dates_and_bounds_missing_cards(self):
        old = [self.today - timedelta(days=30 + offset) for offset in range(MISSING_DAYS_PER_NIGHT + 3)]
        for day in old:
            self.timeline_record(day)
        for owner, day in ((self.owner, old[0]), (self.other, old[1])):
            DayMapCache.objects.create(
                owner=owner, day_key=day_key(owner, day), encrypted_day=b"", encrypted_data=b"",
                encrypted_sources=b"",
            )
        recent = [self.today - timedelta(days=offset) for offset in range(RECENT_DAYS)]
        self.assertEqual(self.run_warmup(), recent + old[1:MISSING_DAYS_PER_NIGHT + 1])

    def test_full_includes_import_intervals_and_previously_cached_days(self):
        first = date(2017, 4, 3)
        last = date(2017, 4, 5)
        previously_cached = date(2016, 1, 1)
        self.timeline_record(first, last)
        self.timeline_record(date(2018, 1, 2), owner=self.other)
        self.timeline_record(date(2019, 1, 3), point=False)
        with patch(f"{COMMAND}.cached_days", return_value=[previously_cached]) as cached_days:
            old = self.run_warmup("full")[RECENT_DAYS:]
        cached_days.assert_called_once_with(self.owner)
        self.assertEqual(old, [last, date(2017, 4, 4), first, previously_cached])

    @skipUnless(apps.is_installed("tracks"), "Tracks are optional.")
    def test_full_includes_both_dates_of_a_gpx_track(self):
        first = date(2018, 6, 7)
        last = date(2018, 6, 8)
        tracks = apps.get_model("tracks", "Track")
        tracks.objects.create(
            owner=self.owner, source_id="track", started_at=datetime.fromisoformat(f"{first}T23:00:00+02:00"),
            ended_at=datetime.fromisoformat(f"{last}T00:01:00+02:00"), valid_point_count=2, point_count=2,
            original_gpx=b"", source_sha256="t" * 64, segments=[], quality_issues=[], distance_m=1,
            analysis_version=1,
        )
        self.assertEqual(self.run_warmup("full")[RECENT_DAYS:], [last, first])

    @skipUnless(apps.is_installed("health"), "Health is optional.")
    def test_full_includes_an_older_authorized_archived_route(self):
        from health.archive_api import ArchivePoint, archive_key
        from health.google import data_cipher
        from health.models import ArchiveMeasurement, ArchiveStream, ExerciseRoute, GoogleHealthConnection

        day = date(2019, 8, 9)
        with patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()}):
            cipher = data_cipher()
            connection = GoogleHealthConnection.objects.create(
                owner=self.owner, archive_authorized=True, encrypted_google_user_id=cipher.encrypt(b"123"),
                encrypted_refresh_token=cipher.encrypt(b"token"), encrypted_archive_key=cipher.encrypt(b"index"),
            )
            stream = ArchiveStream.objects.create(connection=connection, kind="exercise")
            observation = ArchivePoint("exercise", day, {
                "time": {"startTime": f"{day}T08:00:00Z", "endTime": f"{day}T09:00:00Z"},
            })
            measurement = ArchiveMeasurement.objects.create(
                stream=stream, source_key=observation.key, day_key=archive_key("index", "day", day.isoformat()),
                encrypted_payload=observation.encrypt(cipher),
            )
            ExerciseRoute.objects.create(
                measurement=measurement, encrypted_identifier=cipher.encrypt(b"123"),
                revision="test", encrypted_tcx=cipher.encrypt(b"<tcx/>"),
            )
            self.assertEqual(self.run_warmup("full")[RECENT_DAYS:], [day])
            connection.archive_authorized = False
            connection.save(update_fields=["archive_authorized"])
            self.assertEqual(self.run_warmup("full")[RECENT_DAYS:], [])

    def test_requires_an_active_personal_account(self):
        self.other.account.emergency = True
        self.other.account.save(update_fields=["emergency"])
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        for username in (self.other.username, self.owner.username, "unknown"):
            with self.assertRaises(CommandError):
                call_command("warm_day_maps", username)
