from datetime import datetime, time, timedelta
from math import isfinite
from uuid import UUID

from django.apps import apps
from django.db import connection
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .week_intervals import Interval


RECORDED_TRACK_ID = r"^(?:[0-9]{1,32}|android-[A-Za-z0-9_-]{22})$"
MAX_TRACKS = 512
MAX_DIARY_WAYPOINTS = 33
DIARY_MODES = {"foot": "walk", "car": "car"}


def _midnight(day):
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


def _milliseconds(instant):
    return round(instant.timestamp() * 1000)


def _coordinates(points):
    return tuple(
        (lat, lon) for lat, lon in points
        if isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
    )


@sensitive_variables()
def _track_intervals(owner, first, last):
    from tracks.models import HikeVisit, Track

    visits = HikeVisit.objects.filter(hike__owner=owner, hike__standard_track__owner=owner, confirmed=True)
    first_time, end_time = _midnight(first), _midnight(last + timedelta(days=1))
    tracks = list(Track.objects.filter(owner=owner, started_at__lt=end_time).filter(
        Q(started_at__gte=first_time) | Q(ended_at__gt=first_time),
    ).annotate(confirmed=Exists(visits.filter(track_id=OuterRef("pk")))).filter(
        Q(confirmed=True) | Q(source_id__regex=RECORDED_TRACK_ID),
    ).order_by("-confirmed", "-distance_m", "started_at", "pk").values_list(
        "started_at", "ended_at", "distance_m", "moving_time_s", "max_speed_kmh", "route_sample", "confirmed",
    )[:MAX_TRACKS + 1])
    limited = len(tracks) > MAX_TRACKS or visits.filter(timeline_day__range=(first, last)).exists()
    intervals = []
    for started, ended, distance, moving, maximum, points, confirmed in tracks[:MAX_TRACKS]:
        if not ended or ended <= started:
            limited = True
            if not confirmed:
                continue
            day = timezone.localdate(started)
            started, ended = _midnight(day), _midnight(day + timedelta(days=1))
        else:
            seconds = min(moving or float("inf"), (ended - started).total_seconds())
            # A confirmed hike can contain brief GPS spikes or fast downhill sections.
            # Recorded tracks without a confirmed visit need stricter speed evidence.
            if distance / seconds > (3.5 if confirmed else 2.5) or (
                maximum is not None and maximum > (55 if confirmed else 20)
            ):
                limited |= confirmed
                continue
        start, end = _milliseconds(started), _milliseconds(ended)
        if start < end and (distance or confirmed):
            intervals.append(Interval(start, end, distance, "hike" if confirmed else "walk", "track", _coordinates(points)))
    return intervals, limited


def _sample_refs(refs):
    if not isinstance(refs, list):
        return ()
    count = min(len(refs), MAX_DIARY_WAYPOINTS)
    if count < 2:
        return ()
    return tuple(refs[index * (len(refs) - 1) // (count - 1)] for index in range(count))


@sensitive_variables()
def _diary_waypoints(owner, sections):
    if not apps.is_installed("lunch"):
        return {}
    point_ids = set()
    for refs in sections:
        for ref in refs:
            if not isinstance(ref, str):
                continue
            try:
                point_ids.add(UUID(ref.split(":", 1)[1]))
            except (IndexError, ValueError):
                continue
    if not point_ids:
        return {}
    points = apps.get_model("lunch", "LocationDiaryPoint").objects.filter(account__user=owner)
    ids = list(point_ids)
    batch_size = (connection.features.max_query_params or 10_000) - 1
    result = {}
    for offset in range(0, len(ids), batch_size):
        batch = points.filter(point_id__in=ids[offset:offset + batch_size]).values_list(
            "account_id", "point_id", "latitude", "longitude",
        )
        result.update((f"{account}:{point_id}", (lat, lon)) for account, point_id, lat, lon in batch)
    return result


@sensitive_variables()
def _diary_intervals(owner, first, last):
    from timeline.mode_models import MovementDay

    days = MovementDay.objects.filter(owner=owner, day__range=(first, last)).values_list("segments", flat=True)
    sections = []
    for day in days.iterator():
        for section in day:
            start, end, distance = (section.get(field) for field in ("start", "end", "distance_m"))
            if not all(type(value) is int for value in (start, end, distance)) or start >= end or distance < 0:
                continue
            matched = section.get("matched_distance_m")
            if section.get("map_uncertain") is False and type(matched) is int and matched >= 0:
                distance = matched
            mode = DIARY_MODES.get(section.get("mode"), "other")
            sections.append((start, end, distance, mode, _sample_refs(section.get("point_ids"))))
    waypoints = _diary_waypoints(owner, (refs for *_, refs in sections))
    return [
        Interval(start, end, distance, mode, "diary", _coordinates(
            waypoints[ref] for ref in refs if isinstance(ref, str) and ref in waypoints
        ))
        for start, end, distance, mode, refs in sections
    ]


@sensitive_variables()
def local_intervals(owner, first, last, keys):
    """Return local movement intervals for the inclusive range of civil dates."""
    intervals, limited = _track_intervals(owner, first, last) if "tracks" in keys else ([], False)
    if "timeline" in keys:
        intervals.extend(_diary_intervals(owner, first, last))
    return intervals, limited
