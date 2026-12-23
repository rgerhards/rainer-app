import os
from datetime import date
from unittest import skipUnless
from unittest.mock import patch
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .health_fallback import health_segments, latest_health_day


class MissingHealthTests(SimpleTestCase):
    def test_inactive_module_never_needs_a_database(self):
        with patch("timeline.health_fallback.apps.is_installed", return_value=False):
            self.assertEqual(health_segments(None, date(2026, 1, 3)), ([], False))
            self.assertIsNone(latest_health_day(None))


@skipUnless(apps.is_installed("health"), "Health is an optional module.")
class HealthFallbackTests(TestCase):
    day = date(2026, 1, 3)
    index = "fake-route-index"

    def setUp(self):
        from health.google import data_cipher

        environment = patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": Fernet.generate_key().decode()})
        environment.start()
        self.addCleanup(environment.stop)
        tz = timezone.override(ZoneInfo("Europe/Berlin"))
        tz.__enter__()
        self.addCleanup(tz.__exit__, None, None, None)
        self.cipher = data_cipher()
        self.user = get_user_model().objects.create_user("fallback-owner")

    def workout(self, tracks, *, user=None, day=None, start=None, end=None):
        from health.archive_api import ArchivePoint, archive_key
        from health.models import ArchiveMeasurement, ArchiveStream, ExerciseRoute, GoogleHealthConnection
        from health.tests_tcx import tcx

        day = day or self.day
        connection, _ = GoogleHealthConnection.objects.get_or_create(owner=user or self.user, defaults={
            "archive_authorized": True,
            "encrypted_google_user_id": self.cipher.encrypt(b"123"),
            "encrypted_refresh_token": self.cipher.encrypt(b"token"),
            "encrypted_archive_key": self.cipher.encrypt(self.index.encode()),
        })
        stream, _ = ArchiveStream.objects.get_or_create(connection=connection, kind="exercise")
        key = str(ArchiveMeasurement.objects.count())
        payload = {"time": {"startTime": start or f"{day}T08:00:00Z", "endTime": end or f"{day}T09:00:00Z"}}
        measurement = ArchiveMeasurement.objects.create(
            stream=stream, source_key=key,
            day_key=archive_key(self.index, "day", day.isoformat()),
            encrypted_payload=ArchivePoint(key, day, payload).encrypt(self.cipher),
        )
        return ExerciseRoute.objects.create(
            measurement=measurement, encrypted_identifier=self.cipher.encrypt(b"123"),
            revision="test", encrypted_tcx=self.cipher.encrypt(tcx(f"<Lap>{tracks}</Lap>")), pending=False,
        )

    def point(self, coordinates, timestamp=None):
        from health.tests_tcx import trackpoint

        point = trackpoint(*coordinates)
        if timestamp:
            point = point.replace("<Trackpoint>", f"<Trackpoint><Time>{timestamp}</Time>")
        return point

    def test_day_page_keeps_google_outside_archived_walk(self):
        from datetime import datetime
        from django.urls import reverse
        from accounts.models import Account
        from .models import TimelinePoint, TimelineRecord

        account = Account.objects.create(user=self.user)
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        start = self.point((48, 9), f"{self.day}T08:00:00Z")
        end = self.point((49, 9), f"{self.day}T08:15:00Z")
        self.workout(f"<Track>{start}{end}</Track>")
        path = TimelineRecord.objects.create(
            owner=self.user, kind="timelinePath", local_start=self.day, local_end=self.day, sha256="a" * 64,
        )
        for ordinal, clock in enumerate(("07:30", "08:10", "08:30")):
            TimelinePoint.objects.create(
                record=path, ordinal=ordinal, latitude=45 + ordinal, longitude=9,
                observed_at=datetime.fromisoformat(f"{self.day}T{clock}:00Z"),
            )
        response = self.client.get(reverse("timeline:overview"), {"tag": self.day.isoformat()})
        self.assertEqual(response.context["map_segments"], [[[45, 9]], [[47, 9]], [[48, 9], [49, 9]]])
        self.assertContains(response, "timeline-source-google")
        self.assertContains(response, "timeline-source-health")
        self.assertEqual([(s["key"], s["segments"]) for s in response.context["map_sources"]],
                         [("google", 2), ("health", 1)])

    def test_late_google_import_reuses_workout_and_disconnect_purges_cache(self):
        from .day_cache import cached_day_map
        from .models import DayMapCache, TimelinePoint, TimelineRecord

        route = self.workout(f"<Track>{self.point((48, 9))}</Track>")
        expected = cached_day_map(self.user, self.day)
        self.assertEqual(expected[0], [[[48, 9]]])
        with patch("health.tcx.parse_tcx", side_effect=AssertionError):
            self.assertEqual(cached_day_map(self.user, self.day), expected)
            record = TimelineRecord.objects.create(
                owner=self.user, kind="position", local_start=self.day, sha256="d" * 64,
            )
            TimelinePoint.objects.create(record=record, ordinal=0, latitude=49, longitude=10)
            self.assertEqual(cached_day_map(self.user, self.day)[0], [[[49, 10]], [[48, 9]]])
        route.measurement.stream.connection.delete()
        self.assertFalse(DayMapCache.objects.exists())
        self.assertEqual(cached_day_map(self.user, self.day)[0], [[[49, 10]]])

    def test_recording_pause_splits_health_route(self):
        points = "".join(self.point((48, 9), f"{self.day}T08:{minute}:00Z") for minute in ("00", "16"))
        self.workout(f"<Track>{points}</Track>")
        self.assertEqual(health_segments(self.user, self.day), ([[[48, 9]], [[48, 9]]], False))

    def test_local_midnight_only_exposes_points_on_requested_day(self):
        before = self.point((48, 9), "2026-01-03T22:59:00Z")
        then = self.point((49, 9), "2026-01-03T23:01:00Z")
        after = self.point((50, 9), "2026-01-04T00:01:00Z")
        final = self.point((51, 9), "2026-01-04T01:01:00Z")
        self.workout(
            f"<Track>{before}{then}<Trackpoint/>{after}</Track><Track>{final}</Track>",
            start="2026-01-03T22:59:00Z", end="2026-01-04T01:01:00Z",
        )
        self.assertEqual(health_segments(self.user, self.day), ([[[48, 9]]], False))
        following_day = date(2026, 1, 4)
        self.assertEqual(health_segments(self.user, following_day), ([[[49, 9]], [[50, 9]], [[51, 9]]], False))
        self.assertEqual(latest_health_day(self.user), following_day)

    def test_foreign_day_never_selects_tcx_column(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.workout("<Track/>", day=date(2026, 1, 4))
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(health_segments(self.user, self.day), ([], False))
        for query in queries:
            self.assertNotIn("encrypted_tcx", query["sql"].split(" FROM ")[0])

    @patch("timeline.health_fallback.ROUTE_LIMIT", 1)
    def test_skipped_neighbor_still_counts_towards_scan_limit(self):
        self.workout(f"<Track>{self.point((48, 9))}</Track>")
        self.workout("<Track/>", day=date(2026, 1, 4))
        self.assertEqual(health_segments(self.user, self.day), ([], True))

    def test_untimed_points_are_drawable_only_for_single_day_workouts(self):
        self.workout(f"<Track>{self.point((48, 9))}{self.point((49, 9))}</Track>")
        self.workout(
            f"<Track>{self.point((50, 9))}</Track>",
            start="2026-01-03T22:58:00Z", end="2026-01-03T23:02:00Z",
        )
        self.assertEqual(health_segments(self.user, self.day), ([[[48, 9], [49, 9]]], False))
        self.assertEqual(latest_health_day(self.user), self.day)

    def test_another_owners_files_are_excluded_even_with_same_day_index_key(self):
        other = get_user_model().objects.create_user("other-fallback-owner")
        self.workout(f"<Track>{self.point((48, 9))}</Track>")
        self.workout(f"<Track>{self.point((50, 9))}</Track>", user=other)
        self.assertEqual(health_segments(self.user, self.day), ([[[48, 9]]], False))
        self.assertEqual(health_segments(other, self.day), ([[[50, 9]]], False))

    @patch("timeline.health_fallback.POINT_LIMIT", 3)
    def test_dense_routes_are_sampled_with_an_explicit_flag(self):
        points = "".join(self.point((index, 9)) for index in range(5))
        self.workout(f"<Track>{points}</Track>")
        self.assertEqual(health_segments(self.user, self.day), ([[[0, 9], [2, 9], [4, 9]]], True))
