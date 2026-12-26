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

from accounts.models import Account

from .mode_models import MovementDay
from .modes import ALGORITHM_VERSION
from .movement_routing import RoutingUnavailable


@skipUnless(apps.is_installed("lunch"), "Lunch module is disabled")
@override_settings(OSRM_URL="http://127.0.0.1:5000")
@patch("timeline.management.commands.analyze_diary_movement.HISTORICAL_BATCH_SIZE", 1)
class MovementHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="movement-history")
        cls.account = Account.objects.create(user=cls.owner)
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
