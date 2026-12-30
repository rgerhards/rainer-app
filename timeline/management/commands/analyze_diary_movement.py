from collections import Counter
from datetime import date, timedelta
from time import monotonic

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.timezone import localtime

from timeline.foot_cache import analyze_walks, walk_version
from timeline.history_priority import lower_priority
from timeline.location_rests import _bounds
from timeline.mode_models import DiaryScanCursor, MovementDay
from timeline.modes import ALGORITHM_VERSION, analyze_day


HISTORICAL_BATCH_SIZE = 3
SCAN_POINTS = 10000
RECENT_DAYS = 14
HISTORICAL_START_HOUR = 1
HISTORICAL_END_HOUR = 5
# Keep time for the final day analysis before the service's 14-minute timeout.
HISTORICAL_START_BUDGET_SECONDS = 10 * 60


def _historical_window_open():
    return HISTORICAL_START_HOUR <= localtime().hour < HISTORICAL_END_HOUR


def _missing_days(points, history, start, limit):
    # Seek on the primary key. Don't scan ten years of GPS fixes on every tick.
    cursor, _ = DiaryScanCursor.objects.get_or_create(pk=1)
    window = points.filter(pk__gt=cursor.last_pk).order_by("pk")
    upper = window.values_list("pk", flat=True)[SCAN_POINTS - 1:SCAN_POINTS].first()
    if upper is not None:
        window = window.filter(pk__lte=upper)
    analyzed = history.filter(owner_id=OuterRef("account__user_id"), day=OuterRef("day"))
    missing = list(
        window.filter(recorded_at__lt=start).annotate(day=TruncDate("recorded_at"))
        .filter(~Exists(analyzed)).order_by("day", "account__user_id")
        .values_list("account__user_id", "day").distinct()[:limit]
    )
    # Keep the window until all its work has actually been committed. Wrap to
    # catch late commits and points that were still recent on the previous pass.
    if not missing:
        cursor.last_pk = upper or 0
        cursor.save(update_fields=["last_pk"])
    return missing


def _historical_days(points, start, since, version):
    history = MovementDay.objects.filter(day__lt=since)
    stale = ~Q(algorithm_version=ALGORITHM_VERSION)
    if version:
        stale |= ~Q(walk_version=version)
    candidates = ("owner_id", "day")
    backlog = list(history.filter(stale).order_by(F("history_checked_at").asc(nulls_first=True), "day", "owner_id")
                   .values_list(*candidates)[:HISTORICAL_BATCH_SIZE])
    remaining = HISTORICAL_BATCH_SIZE - len(backlog)
    if remaining:
        backlog.extend(_missing_days(points, history, start, remaining))
    # Reserve spare capacity for retries and rechecks, oldest attempt first.
    # Late diary events can affect a day even when both algorithm versions match.
    remaining = HISTORICAL_BATCH_SIZE - len(backlog)
    if remaining:
        pending = Q(match_pending=True)
        if version:
            pending |= Q(walk_pending=True)
        current = history.exclude(stale)
        order = (F("history_checked_at").asc(nulls_first=True), "pk")
        # With one opening, pick the least recently attempted day across both sets.
        if remaining == 1:
            backlog.extend(current.order_by(*order).values_list(*candidates)[:1])
        else:
            backlog.extend(current.filter(pending).order_by(*order).values_list(*candidates)[:remaining - 1])
            backlog.extend(current.exclude(pending).order_by(*order).values_list(*candidates)[:1])
    return backlog


class Command(BaseCommand):
    help = (
        "Compute travel modes and optional road and walking geometry for the Android location diary. "
        "Runs without --since or --until also backfill older days between 01:00 and 05:00 local time."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=RECENT_DAYS,
            help="Recent days to check, capped at 14 for scheduled runs without explicit dates.",
        )
        parser.add_argument("--since", type=date.fromisoformat)
        parser.add_argument("--until", type=date.fromisoformat)

    def handle(self, *args, **options):
        started = monotonic()
        if not apps.is_installed("lunch"):
            return
        until = options["until"] or timezone.localdate()
        if not 1 <= options["days"] <= 366:
            raise CommandError("--days must be between 1 and 366.")
        automatic = options["since"] is None and options["until"] is None
        recent_days = min(options["days"], RECENT_DAYS) if automatic else options["days"]
        since = options["since"] or (until - timedelta(days=recent_days - 1))
        if not timedelta(0) <= until - since <= timedelta(days=365):
            raise CommandError("Choose a date range of up to 366 days.")
        start, end = _bounds(since)[0], _bounds(until)[1]
        point = apps.get_model("lunch", "LocationDiaryPoint")
        owner_days = point.objects.filter(recorded_at__gte=start, recorded_at__lt=end).annotate(
            day=TruncDate("recorded_at"),
        ).values_list("account__user_id", "day").order_by("account__user_id", "day").distinct()
        status = Counter()
        walks = Counter()
        owners = get_user_model().objects
        version = walk_version()

        def analyze(owner_id, day, movement_status, walk_status):
            owner = owners.get(pk=owner_id)
            movement_status[analyze_day(owner, day)] += 1
            if version:
                walk_status[analyze_walks(owner, day)] += 1

        for owner_id, day in owner_days.iterator(chunk_size=100):
            analyze(owner_id, day, status, walks)
        self.stdout.write(
            f"Aktualisiert {status['updated']} · unverändert {status['cached']} · "
            f"erneute Kartenanpassung nötig {status['pending']}"
        )
        if walks:
            self.stdout.write(
                f"Fußwege aktualisiert {walks['updated']} · unverändert {walks['cached']} · "
                f"erneute Kartenanpassung nötig {walks['pending']}"
            )
        if automatic and _historical_window_open():
            history = Counter()
            historical_walks = Counter()
            if monotonic() - started < HISTORICAL_START_BUDGET_SECONDS:
                lower_priority()
                # Older installed units may still specify --days 7. Cover the
                # intervening days at night instead of leaving a permanent gap.
                cutoff = since
                for owner_id, day in _historical_days(point.objects, _bounds(cutoff)[0], cutoff, version):
                    if (
                        monotonic() - started >= HISTORICAL_START_BUDGET_SECONDS
                        or not _historical_window_open()
                    ):
                        break
                    analyze(owner_id, day, history, historical_walks)
                    MovementDay.objects.filter(owner_id=owner_id, day=day).update(
                        history_checked_at=timezone.now(),
                    )
            if history:
                self.stdout.write(
                    f"Ältere Tage aktualisiert {history['updated']} · unverändert {history['cached']} · "
                    f"erneute Kartenanpassung nötig {history['pending']}"
                )
            if historical_walks:
                self.stdout.write(
                    f"Ältere Fußwege aktualisiert {historical_walks['updated']} · "
                    f"unverändert {historical_walks['cached']} · "
                    f"erneute Kartenanpassung nötig {historical_walks['pending']}"
                )
