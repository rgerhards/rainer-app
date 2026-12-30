from datetime import datetime, time, timedelta, timezone as datetime_timezone
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from core.tests.profiles import full_account

from .mode_models import DiaryScanCursor, MovementDay
from .modes import ALGORITHM_VERSION
from .movement_routing import RoutingUnavailable


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
@override_settings(OSRM_URL="http://127.0.0.1:5000", FOOT_OSM_FILE="")
@patch("timeline.management.commands.analyze_diary_movement.HISTORICAL_BATCH_SIZE", 1)
@patch("timeline.management.commands.analyze_diary_movement.lower_priority", new=lambda: None)
class MovementHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="movement-history")
        cls.account = full_account(user=cls.owner)
        cls.today = timezone.localdate()

    def record(self, day, *, route=False):
        # A local 00:30 fix belongs to the new day even when its UTC date is earlier.
        start = datetime.combine(day, time(0, 30), tzinfo=timezone.get_current_timezone())
        start = start.astimezone(datetime_timezone.utc)
        session = uuid4()
        for index in range(3 if route else 1):
            apps.get_model("lunch", "LocationDiaryPoint").objects.create(
                account=self.account, session_id=session, point_id=uuid4(),
                recorded_at=start + timedelta(seconds=index * 150),
                latitude=49 + index * 0.02, longitude=9, accuracy=8,
            )

    def analyze(self, **options):
        hour = options.pop("hour", 2)
        now = datetime.combine(self.today, time(hour), tzinfo=timezone.get_current_timezone())
        with patch("timeline.management.commands.analyze_diary_movement.localtime", return_value=now):
            call_command("analyze_diary_movement", stdout=StringIO(), **options)

    def test_regular_runs_update_current_and_resume_older_days_even_without_sections(self):
        old = self.today - timedelta(days=500)
        older_missing = old + timedelta(days=1)
        for day in (self.today, old, older_missing):
            self.record(day)
        stale = MovementDay.objects.create(owner=self.owner, day=old, source_fingerprint="stale")

        self.analyze(days=7)
        stale.refresh_from_db()
        self.assertEqual(stale.algorithm_version, ALGORITHM_VERSION)
        self.assertEqual(stale.segments, [])
        self.assertTrue(MovementDay.objects.filter(day=self.today, algorithm_version=ALGORITHM_VERSION).exists())
        self.assertFalse(MovementDay.objects.filter(day=older_missing).exists())

        self.analyze(days=7)
        self.assertTrue(MovementDay.objects.filter(day=older_missing, algorithm_version=ALGORITHM_VERSION).exists())
        resumed_at = stale.analyzed_at
        stale.refresh_from_db()
        self.assertEqual(stale.analyzed_at, resumed_at)

    def test_failed_map_matches_do_not_block_new_days_and_retry_in_order(self):
        old = self.today - timedelta(days=30)
        next_day = old + timedelta(days=1)
        for day in (old, next_day):
            self.record(day, route=True)

        with patch("timeline.modes.road_match", side_effect=RoutingUnavailable):
            self.analyze(days=7)
            self.analyze(days=7)
        self.assertEqual(MovementDay.objects.filter(match_pending=True).count(), 2)

        with patch("timeline.modes.road_match", return_value=None):
            self.analyze(days=7)
            self.assertEqual(MovementDay.objects.get(match_pending=True).day, next_day)
            self.analyze(days=7)
        self.assertFalse(MovementDay.objects.filter(match_pending=True).exists())

    def test_explicit_bounds_stay_inside_requested_dates(self):
        old = self.today - timedelta(days=40)
        self.record(old)
        self.record(self.today)

        self.analyze(since=self.today)
        self.analyze(until=self.today)
        self.assertEqual(list(MovementDay.objects.values_list("day", flat=True)), [self.today])

    def test_automatic_history_only_starts_during_low_activity(self):
        recent = self.today - timedelta(days=13)
        old = self.today - timedelta(days=14)
        for day in (recent, old):
            self.record(day)

        self.analyze(hour=0)
        self.analyze(hour=5)
        self.assertEqual(list(MovementDay.objects.values_list("day", flat=True)), [recent])

        self.analyze(hour=1)
        self.assertTrue(MovementDay.objects.filter(day=old).exists())

    def test_explicit_older_date_can_be_analyzed_outside_low_activity(self):
        old = self.today - timedelta(days=500)
        unselected = old + timedelta(days=1)
        for day in (old, unselected):
            self.record(day)

        self.analyze(hour=12, since=old, until=old)
        self.assertEqual(list(MovementDay.objects.values_list("day", flat=True)), [old])

    def test_missing_day_scan_resumes_and_wraps_without_skipping_work(self):
        self.record(self.today)
        old = self.today - timedelta(days=3650)
        self.record(old)
        with patch("timeline.management.commands.analyze_diary_movement.SCAN_POINTS", 1):
            self.analyze()
            first = DiaryScanCursor.objects.get().last_pk
            self.assertGreater(first, 0)
            self.assertFalse(MovementDay.objects.filter(day=old).exists())
            self.analyze()
            self.assertTrue(MovementDay.objects.filter(day=old).exists())
            self.assertEqual(DiaryScanCursor.objects.get().last_pk, first)
            self.analyze()
            self.assertGreater(DiaryScanCursor.objects.get().last_pk, first)
            self.analyze()
            self.assertEqual(DiaryScanCursor.objects.get().last_pk, 0)

    def test_walk_version_change_revisits_historical_days_with_current_movement_version(self):
        old = self.today - timedelta(days=3650)
        newer = old + timedelta(days=3000)
        for day in (old, newer):
            self.record(day)
            MovementDay.objects.create(
                owner=self.owner, day=day, algorithm_version=ALGORITHM_VERSION, walk_version="old",
            )

        def analyze_walks(owner, day):
            MovementDay.objects.filter(owner=owner, day=day).update(walk_version="new")
            return "updated"

        module = "timeline.management.commands.analyze_diary_movement"
        with patch(f"{module}.walk_version", return_value="new"), patch(
            f"{module}.analyze_walks", side_effect=analyze_walks,
        ) as analyze:
            self.analyze(hour=12)
            analyze.assert_not_called()
            self.analyze(hour=2)
            analyze.assert_called_once_with(self.owner, old)
            self.analyze(hour=2)
            self.assertEqual(analyze.call_count, 2)
            analyze.assert_called_with(self.owner, newer)
            history = MovementDay.objects.filter(day__in=[old, newer])
            self.assertEqual(history.filter(walk_version="new", history_checked_at__isnull=False).count(), 2)

            # Cached days are also revisited in bounded batches to pick up late inputs.
            self.analyze(hour=2)
            self.assertEqual(analyze.call_count, 3)
            analyze.assert_called_with(self.owner, old)
