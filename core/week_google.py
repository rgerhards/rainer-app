"""Use reported Google activity distances and recorded waypoints for the home week."""

from bisect import bisect_left, bisect_right
from datetime import datetime, time, timedelta
from itertools import groupby
from math import isfinite

from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .week_intervals import Interval


ACTIVITY_LIMIT = 1000
PATH_POINT_LIMIT = 12000
WAYPOINT_LIMIT = 48
ACTIVITY_MODES = {
    "HIKING": "hike",
    "WALKING": "walk",
    "IN_PASSENGER_VEHICLE": "car",
    **dict.fromkeys((
        "CYCLING", "FLYING", "IN_BUS", "IN_FERRY", "IN_SUBWAY", "IN_TRAIN",
        "IN_TRAM", "IN_VEHICLE", "MOTORCYCLING", "RUNNING", "SKIING",
    ), "other"),
}


@sensitive_variables()
def _activity(payload):
    from timeline.inspect_google import _coordinates, _field

    activity = _field(payload, "activity")
    activity_type = _field(activity, "topCandidate", "type")
    mode = ACTIVITY_MODES.get(activity_type) if isinstance(activity_type, str) else None
    distance = _field(activity, "distanceMeters")
    if not mode or type(distance) not in (str, int, float):
        return None
    try:
        meters = float(distance)
    except (OverflowError, ValueError):
        return None
    if not isfinite(meters) or meters <= 0:
        return None
    endpoints = tuple(
        point for name in ("start", "end")
        if (point := _coordinates(_field(activity, name, "latLng"))) is not None
    )
    return meters, mode, endpoints


@sensitive_variables()
def _path_runs(owner, first_time, end_time):
    from timeline.models import TimelinePoint

    rows = list(TimelinePoint.objects.filter(
        record__owner=owner, record__kind="timelinePath",
        record__started_at__lt=end_time, record__ended_at__gt=first_time,
        observed_at__range=(first_time, end_time),
        observed_at__gte=F("record__started_at"), observed_at__lte=F("record__ended_at"),
    ).order_by("record_id", "ordinal").values_list(
        "record_id", "ordinal", "observed_at", "latitude", "longitude",
    )[:PATH_POINT_LIMIT + 1])
    runs = []
    for _, points in groupby(rows[:PATH_POINT_LIMIT], key=lambda row: row[0]):
        times, coordinates = [], []
        previous = -2
        for _, ordinal, when, lat, lon in points:
            if times and (ordinal != previous + 1 or when < times[-1]):
                if len(times) > 1:
                    runs.append((times, coordinates))
                times, coordinates = [], []
            times.append(when)
            coordinates.append((lat, lon))
            previous = ordinal
        if len(times) > 1:
            runs.append((times, coordinates))
    return runs, len(rows) > PATH_POINT_LIMIT


@sensitive_variables()
def _waypoints(runs, started, ended):
    best_span = timedelta(0)
    best_points = ()
    for times, points in runs:
        first = bisect_left(times, started)
        last = bisect_right(times, ended) - 1
        if first >= last or (span := times[last] - times[first]) <= best_span:
            continue
        best_span = span
        count = min(WAYPOINT_LIMIT, last - first + 1)
        best_points = tuple(points[first + i * (last - first) // (count - 1)] for i in range(count))
    return best_points


@sensitive_variables()
def google_intervals(owner, first, last):
    """Return one owner's classified activities overlapping the inclusive date window."""
    from timeline.models import TimelineRecord

    if last < first:
        return [], False
    tz = timezone.get_current_timezone()
    first_time = datetime.combine(first, time.min, tzinfo=tz)
    end_time = datetime.combine(last + timedelta(days=1), time.min, tzinfo=tz)
    records = list(TimelineRecord.objects.filter(
        owner=owner, kind="activity", started_at__lt=end_time, ended_at__gt=first_time,
        ended_at__gt=F("started_at"),
    ).order_by("started_at", "-pk").values_list("started_at", "ended_at", "payload")[:ACTIVITY_LIMIT + 1])
    activities = [
        (started, ended, details)
        for started, ended, payload in records[:ACTIVITY_LIMIT]
        if (details := _activity(payload)) is not None
    ]
    if not activities:
        return [], len(records) > ACTIVITY_LIMIT

    runs, paths_limited = _path_runs(owner, first_time, end_time)
    intervals = [
        Interval(
            round(started.timestamp() * 1000), round(ended.timestamp() * 1000),
            meters, mode, "google", _waypoints(runs, started, ended) or endpoints,
        )
        for started, ended, (meters, mode, endpoints) in activities
    ]
    return intervals, len(records) > ACTIVITY_LIMIT or paths_limited
