from datetime import date, timedelta
from itertools import islice

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Exists, F, OuterRef
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from timeline.day_cache import cached_day_map, cached_days, day_key
from timeline.forms import FIRST_MAP_DAY, LAST_MAP_DAY
from timeline.health_fallback import FIRST_ROUTE_DAY, NEARBY_DAYS, _keyed_days, _route_source, _single_day_start
from timeline.models import DayMapCache, TimelinePoint, TimelineRecord
from timeline.queries import DAY_MAP_KINDS
from timeline.track_fallback import _owned_tracks


RECENT_DAYS = 7
MISSING_DAYS_PER_NIGHT = 31


def _calendar_days(first, last):
    return (
        date.fromordinal(number)
        for number in range(max(first, FIRST_MAP_DAY).toordinal(), min(last, LAST_MAP_DAY).toordinal() + 1)
    )


def _google_days(owner):
    records = TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS).filter(
        Exists(TimelinePoint.objects.filter(record_id=OuterRef("pk"))),
    ).order_by().values_list("local_start", "local_end").distinct()
    for start, end in records.iterator():
        if start is not None or end is not None:
            first, last = sorted((start or end, end or start))
            yield from _calendar_days(first, last)


def _track_days(owner):
    tracks = _owned_tracks(owner)
    if tracks is None:
        return
    intervals = tracks.annotate(effective_end=F("last_at")).order_by().values_list(
        "started_at", "effective_end",
    ).distinct()
    for start, end in intervals.iterator():
        first = timezone.localdate(start)
        yield from _calendar_days(first, max(first, timezone.localdate(end)))


@sensitive_variables()
def _health_days(owner, today):
    source = _route_source(owner)
    if source is None:
        return
    routes, cipher, key = source
    summaries = routes.order_by().values_list("measurement__day_key", "measurement__encrypted_payload")
    # A summary can identify workouts whose geometry is restricted to one day.
    # For overnight workouts and unavailable summaries, match the day map's lookup window.
    by_key = {}
    for index_key, summary in summaries.iterator():
        start = _single_day_start(cipher, summary)
        by_key.setdefault(index_key, set()).add(timezone.localdate(start) if start is not None else None)
    if not by_key:
        return
    for archive_day, index_key in _keyed_days(FIRST_ROUTE_DAY, today + NEARBY_DAYS, key):
        days = by_key.get(index_key, ())
        if None in days:
            yield from _calendar_days(archive_day - NEARBY_DAYS, archive_day + NEARBY_DAYS)
        else:
            yield from (day for day in days if FIRST_MAP_DAY <= day <= LAST_MAP_DAY)


class Command(BaseCommand):
    help = "Bereitet die Zeitachsen-Tageskarten eines persönlichen Kontos vor."

    def add_arguments(self, parser):
        parser.add_argument("username", help="User-ID eines aktiven persönlichen Rainer-Kontos")
        parser.add_argument(
            "--mode", choices=("recent", "full"), default="recent",
            help="recent prüft die letzten sieben Tage und ergänzt ältere fehlende Karten. full prüft den Bestand.",
        )

    @sensitive_variables()
    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(
            username=options["username"], is_active=True, account__emergency=False,
        ).first()
        if owner is None:
            raise CommandError("Aktives persönliches Zielkonto erforderlich.")

        today = timezone.localdate()
        recent = set(_calendar_days(today - timedelta(days=RECENT_DAYS - 1), today))
        imported = set(_google_days(owner)) | set(_track_days(owner)) | set(_health_days(owner, today))
        if options["mode"] == "full":
            days = recent | imported | set(cached_days(owner))
        else:
            keys = set(DayMapCache.objects.filter(owner=owner).values_list("day_key", flat=True).iterator())
            missing = (day for day in sorted(imported - recent, reverse=True) if day_key(owner, day) not in keys)
            days = recent.union(islice(missing, MISSING_DAYS_PER_NIGHT))

        for day in sorted(days, reverse=True):
            cached_day_map(owner, day)
        self.stdout.write(f"Tageskarten geprüft: {len(days)}")
