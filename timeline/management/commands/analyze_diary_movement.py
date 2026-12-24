from collections import Counter
from datetime import date, timedelta

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models.functions import TruncDate
from django.utils import timezone

from timeline.location_rests import _bounds
from timeline.modes import analyze_day


class Command(BaseCommand):
    help = "Compute approximate travel modes and optional road geometry for Android location diary points."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7)
        parser.add_argument("--since", type=date.fromisoformat)
        parser.add_argument("--until", type=date.fromisoformat)

    def handle(self, *args, **options):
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
