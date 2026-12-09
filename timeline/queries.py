from django.db.models import F, Prefetch, Q

from .models import TimelinePoint, TimelineRecord


MAP_KINDS = ("visit", "activity", "timelinePath")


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
    records = TimelineRecord.objects.filter(owner=owner, kind__in=MAP_KINDS)
    points = TimelinePoint.objects.order_by("ordinal")
    return records_in_period(records, first_day, last_day).prefetch_related(
        Prefetch("points", queryset=points),
    ).order_by(F("started_at").asc(nulls_last=True), "pk")
