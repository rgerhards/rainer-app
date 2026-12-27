import os
from datetime import datetime, timedelta, timezone
from unittest import skipUnless
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from core.week_health import health_intervals


@skipUnless(apps.is_installed("health"), "Google-Health-Archiv deaktiviert")
class WeekHealthTests(TestCase):
    start = datetime(2026, 12, 21, 10, tzinfo=timezone.utc)
    day = start.date()

    def setUp(self):
        from health.models import ArchiveStream, GoogleHealthConnection

        key = Fernet.generate_key()
        self.enterContext(patch.dict(os.environ, {"GOOGLE_HEALTH_FERNET_KEYS": key.decode()}))
        self.cipher = Fernet(key)
        self.secret = "week-archive"
        self.user = get_user_model().objects.create_user("exercise-owner")
        connection = GoogleHealthConnection.objects.create(
            owner=self.user, archive_authorized=True,
            encrypted_google_user_id=b"", encrypted_refresh_token=b"",
            encrypted_archive_key=self.cipher.encrypt(self.secret.encode()),
        )
        self.stream = ArchiveStream.objects.create(connection=connection, kind="exercise")

    def measurement(self, key, *, seconds=300, meters=500, **metadata):
        from health.archive_api import ArchivePoint, archive_key
        from health.models import ArchiveMeasurement

        end = self.start + timedelta(seconds=seconds)
        payload = {
            "time": {"startTime": self.start.isoformat(), "endTime": end.isoformat()},
            "metrics": {"distanceMillimeters": str(meters * 1000)},
            **metadata,
        }
        return ArchiveMeasurement.objects.create(
            stream=self.stream, source_key=key,
            day_key=archive_key(self.secret, "day", self.day.isoformat()),
            encrypted_payload=ArchivePoint(key, self.day, payload).encrypt(self.cipher),
        )

    def route(self, measurement, points, *, padding=0):
        from health.models import ExerciseRoute

        trackpoints = []
        for seconds, latitude in points:
            time = self.start + timedelta(seconds=seconds)
            trackpoints.append(
                f"<Trackpoint><Time>{time.isoformat()}</Time><Position>"
                f"<LatitudeDegrees>{latitude}</LatitudeDegrees><LongitudeDegrees>9</LongitudeDegrees>"
                "</Position></Trackpoint>"
            )
        comment = f"<!--{' ' * padding}-->" if padding else ""
        tcx = (f"<TrainingCenterDatabase>{comment}<Activities><Activity><Lap><Track>"
               + "".join(trackpoints) + "</Track></Lap></Activity></Activities></TrainingCenterDatabase>")
        return ExerciseRoute.objects.create(
            measurement=measurement, encrypted_identifier=b"", revision="test", file_revision="test",
            encrypted_tcx=self.cipher.encrypt(tcx.encode()), pending=False,
        )

    def test_prefers_timed_route_and_keeps_driving_separate(self):
        record = self.measurement("hike", displayName="Wandern", hasGps=True, meters=7000)
        self.route(record, [(0, 49), (60, 49.0007), (120, 49.0014),
                            (180, 49.0104), (240, 49.0194), (300, 49.0201)])
        intervals, limited = health_intervals(self.user, self.day, self.day)
        self.assertFalse(limited)
        self.assertEqual([interval.mode for interval in intervals], ["hike", "car", "hike"])
        self.assertEqual([interval.source for interval in intervals], ["health_gps"] * 3)
        self.assertEqual(len({interval.activity_id for interval in intervals}), 1)
        self.assertEqual(len(intervals[0].points), 3)
        self.assertEqual(intervals[0].end, intervals[1].start)
        self.assertEqual(intervals[1].end, intervals[2].start)
        self.assertAlmostEqual(intervals[0].meters + intervals[2].meters, 234, delta=3)
        self.assertAlmostEqual(intervals[1].meters, 2002, delta=3)

    def test_gap_is_not_counted_as_a_bridge(self):
        record = self.measurement("walk", exerciseType="WALKING", hasGps=True, seconds=400, meters=1600)
        self.route(record, [(0, 49), (60, 49.0007), (300, 49.0100), (360, 49.0107)])
        intervals, limited = health_intervals(self.user, self.day, self.day)
        self.assertTrue(limited)
        self.assertEqual([interval.mode for interval in intervals], ["walk", "walk"])
        self.assertAlmostEqual(sum(interval.meters for interval in intervals), 156, delta=3)

    def test_long_drive_absorbs_stops_and_parking_without_fragmenting_walks(self):
        record = self.measurement("mixed", displayName="Wandern", hasGps=True, seconds=1000, meters=20000)
        points = [(0, 49)]
        for seconds in range(1, 1001):
            if seconds <= 400 or seconds > 900:
                # Walking at about 1 m/s, with an occasional misplaced fix.
                base = 49 + (seconds * .00001 if seconds <= 400 else .0703 + (seconds - 900) * .00001)
                latitude = base + (.0001 if seconds % 25 == 0 else 0)
            elif seconds <= 600:
                latitude = 49.004 + (seconds - 400) * .00017
            elif seconds <= 640:
                latitude = 49.038
            elif seconds <= 830:
                latitude = 49.038 + (seconds - 640) * .00017
            else:
                latitude = 49.0703
            points.append((seconds, latitude))
        self.route(record, points)
        intervals, limited = health_intervals(self.user, self.day, self.day)
        self.assertTrue(limited)
        self.assertEqual([interval.mode for interval in intervals], ["hike", "car", "hike"])
        drive = intervals[1]
        self.assertAlmostEqual((drive.start / 1000) - self.start.timestamp(), 400, delta=5)
        self.assertAlmostEqual((drive.end / 1000) - self.start.timestamp(), 900, delta=8)
        self.assertAlmostEqual(drive.meters, 7370, delta=25)
        self.assertGreater(intervals[-1].meters, 80)

    def test_summary_is_scoped_to_owner_and_respects_consent(self):
        self.measurement("walk", displayName="Gehen", estimated=True)
        self.measurement("hike", exerciseType="EXERCISE_TYPE_HIKING", meters=800, hasGps=True)
        intervals, limited = health_intervals(self.user, self.day, self.day)
        self.assertTrue(limited)
        self.assertEqual([(i.mode, i.source, i.meters) for i in intervals],
                         [("walk", "health", 500), ("hike", "health", 800)])
        other = get_user_model().objects.create_user("other-exercise-owner")
        self.assertEqual(health_intervals(other, self.day, self.day), ([], False))
        self.stream.connection.archive_authorized = False
        self.stream.connection.save(update_fields=["archive_authorized"])
        self.assertEqual(health_intervals(self.user, self.day, self.day), ([], False))

    def test_six_large_route_files_are_normalized_across_the_week(self):
        first = self.day
        encrypted_bytes = 0
        for offset in range(6):
            self.start = WeekHealthTests.start + timedelta(days=offset)
            self.day = self.start.date()
            record = self.measurement(str(offset), displayName="Wandern", hasGps=True)
            route = self.route(record, [(0, 49), (60, 49.0007)], padding=9 * 1024 * 1024 // 4)
            encrypted_bytes += len(route.encrypted_tcx)
        self.assertGreater(encrypted_bytes, 16 * 1024 * 1024)

        intervals, limited = health_intervals(self.user, first, first + timedelta(days=6))
        self.assertFalse(limited)
        self.assertEqual(len(intervals), 6)
        self.assertEqual({(interval.mode, interval.source) for interval in intervals}, {("hike", "health_gps")})
        self.assertEqual(
            {datetime.fromtimestamp(interval.start / 1000, tz=timezone.utc).date() for interval in intervals},
            {first + timedelta(days=offset) for offset in range(6)},
        )

    def test_individual_and_total_route_limits_still_apply(self):
        for offset in range(2):
            self.start = WeekHealthTests.start + timedelta(days=offset)
            self.day = self.start.date()
            record = self.measurement(str(offset), displayName="Wandern", hasGps=True)
            route = self.route(record, [(0, 49), (60, 49.0007)])
        with patch("core.week_health.MAX_ROUTE_FILE_BYTES", 1):
            self.assertEqual(health_intervals(self.user, WeekHealthTests.day, self.day), ([], True))
        with patch("core.week_health.MAX_ROUTE_BYTES", len(route.encrypted_tcx)):
            intervals, limited = health_intervals(self.user, WeekHealthTests.day, self.day)
            self.assertTrue(limited)
            self.assertEqual(len(intervals), 1)

    def test_six_days_private_preview_and_no_health_in_home_shell(self):
        from datetime import date

        from accounts.models import Account
        from core.tests.profiles import full_account

        for offset in range(6):
            self.start = WeekHealthTests.start + timedelta(days=offset)
            self.day = self.start.date()
            self.measurement(str(offset), displayName="Gehen" if offset == 5 else "Wandern")
        url = "/startseite/bewegung/"
        self.assertEqual(self.client.get(url).status_code, 302)
        account = full_account(user=self.user)
        self.client.force_login(self.user)
        session = self.client.session
        session["account_epoch"] = account.epoch
        session.save()
        with patch("core.dashboard.timezone.localdate", return_value=date(2026, 12, 26)):
            home = self.client.get("/")
            self.assertContains(home, "data-week-preview")
            self.assertNotContains(home, "3,0 km")
            response = self.client.get(url)
            self.assertContains(response, "6 von 6 Tagen")
            self.assertContains(response, "Davon Touren")
            self.assertEqual(response.context["week"]["summaries"][1]["hike"], .5)
            self.assertEqual(response.context["week"]["summaries"][0]["hike"], 3)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertEqual(response.headers["X-Rainer-Week-Preview"], "1")
