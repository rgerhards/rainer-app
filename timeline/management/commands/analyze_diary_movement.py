from collections import Counter
from datetime import date, timedelta
from time import monotonic

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Exists, OuterRef
from django.db.models.functions import TruncDate
from django.utils import timezone

from timeline.location_rests import _bounds
from timeline.mode_models import MovementDay
from timeline.modes import ALGORITHM_VERSION, analyze_day


HISTORICAL_BATCH_SIZE = 3
# Keep time for the final day analysis before the service's 14-minute timeout.
HISTORICAL_START_BUDGET_SECONDS = 10 * 60


def _historical_days(points, start, since):
    current = MovementDay.objects.filter(algorithm_version=ALGORITHM_VERSION)
    analyzed = current.filter(owner_id=OuterRef("account__user_id"), day=OuterRef("day"))
    backlog = list(
        points.filter(recorded_at__lt=start).annotate(day=TruncDate("recorded_at"))
        .filter(~Exists(analyzed)).order_by("day", "account__user_id")
        .values_list("account__user_id", "day").distinct()[:HISTORICAL_BATCH_SIZE]
    )
    # First attempts take priority. Failed map matches rotate oldest attempt first.
    remaining = HISTORICAL_BATCH_SIZE - len(backlog)
    if remaining:
        backlog.extend(current.filter(day__lt=since, match_pending=True)
                       .order_by("analyzed_at", "pk").values_list("owner_id", "day")[:remaining])
    return backlog


class Command(BaseCommand):
    help = (
        "Compute travel modes and optional road geometry for the Android location diary. "
        "Runs without --since or --until also backfill older days in small batches."
    )

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7)
        parser.add_argument("--since", type=date.fromisoformat)
        parser.add_argument("--until", type=date.fromisoformat)

    def handle(self, *args, **options):
        started = monotonic()
        if not apps.is_installed("lunch"):
            return
        until = options["until"] or timezone.localdate()
        if not 1 <= options["days"] <= 366:
            raise CommandError("--days must be between 1 and 366.")
        since = options["since"] or (until - timedelta(days=options["days"] - 1))
        if not timedelta(0) <= until - since <= timedelta(days=365):
            raise CommandError("Choose a date range of up to 366 days.")
        start, end = _bounds(since)[0], _bounds(until)[1]
        point = apps.get_model("lunch", "LocationDiaryPoint")
        owner_days = point.objects.filter(recorded_at__gte=start, recorded_at__lt=end).annotate(
            day=TruncDate("recorded_at"),
        ).values_list("account__user_id", "day").order_by("account__user_id", "day").distinct()
        status = Counter()
        owners = get_user_model().objects
        for owner_id, day in owner_days.iterator(chunk_size=100):
            status[analyze_day(owners.get(pk=owner_id), day)] += 1
        self.stdout.write(
            f"Aktualisiert {status['updated']} · unverändert {status['cached']} · "
            f"erneute Kartenanpassung nötig {status['pending']}"
        )
        if options["since"] is None and options["until"] is None:
            history = Counter()
            if monotonic() - started < HISTORICAL_START_BUDGET_SECONDS:
                for owner_id, day in _historical_days(point.objects, start, since):
                    if monotonic() - started >= HISTORICAL_START_BUDGET_SECONDS:
                        break
                    history[analyze_day(owners.get(pk=owner_id), day)] += 1
            if history:
                self.stdout.write(
                    f"Ältere Tage aktualisiert {history['updated']} · unverändert {history['cached']} · "
                    f"erneute Kartenanpassung nötig {history['pending']}"
                )
