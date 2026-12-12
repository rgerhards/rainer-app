from django.db.models import Exists, F, OuterRef, Prefetch, Q

from .models import TimelinePoint, TimelineRecord


MAP_KINDS = ("visit", "activity", "timelinePath")
DAY_MAP_KINDS = (*MAP_KINDS, "position")


def map_records(owner):
    return TimelineRecord.objects.filter(owner=owner, kind__in=MAP_KINDS)


def latest_map_day(owner):
    records = TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS).filter(
        Exists(TimelinePoint.objects.filter(record_id=OuterRef("pk"))),
    )
    latest_start = records.filter(local_start__isnull=False).order_by("-local_start").values_list(
        "local_start", flat=True,
    ).first()
    ends = records.filter(local_end__gte=latest_start) if latest_start else records.filter(local_end__isnull=False)
    return ends.order_by("-local_end").values_list("local_end", flat=True).first() or latest_start


def records_in_period(records, first_day=None, last_day=None):
    if first_day is not None:
        records = records.filter(Q(local_end__gte=first_day) | Q(local_start__gte=first_day))
    if last_day is not None:
        records = records.filter(Q(local_start__lte=last_day) | Q(local_end__lte=last_day))
    return records


def locations_for_period(owner, first_day, last_day):
    """Provide one owner's dated visits and paths, with all available points in source order."""
    if first_day is None or last_day is None or first_day > last_day:
        raise ValueError("Ein vollständiger Zeitabschnitt ist erforderlich.")
    records = map_records(owner)
    points = TimelinePoint.objects.order_by("ordinal")
    return records_in_period(records, first_day, last_day).prefetch_related(
        Prefetch("points", queryset=points),
    ).order_by(F("started_at").asc(nulls_last=True), "pk")
