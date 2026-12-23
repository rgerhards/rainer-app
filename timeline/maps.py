from bisect import bisect_left, bisect_right
from math import asin, cos, radians, sin, sqrt
from datetime import time, timedelta
from itertools import groupby

from django.db.models import Exists, OuterRef
from django.db.models.functions import Coalesce, Greatest, Least
from django.views.decorators.debug import sensitive_variables

from .health_fallback import timed_health_segments
from .inspect_google import _field, _local_time, _timestamp
from .models import TimelinePoint, TimelineRecord
from .queries import DAY_MAP_KINDS, records_in_period
from .track_fallback import timed_track_segments


DAY_RECORD_LIMIT = 500
DAY_POINT_LIMIT = 5000


def _point_segments(kind, points):
    segments = []
    previous = None
    for point in points:
        continuous = (
            previous is not None
            and point.ordinal == previous.ordinal + 1
            and point.observed_at is not None
            and previous.observed_at is not None
            and point.observed_at >= previous.observed_at
        )
        if kind != "timelinePath" or not continuous:
            segments.append([])
        segments[-1].append(point)
        previous = point
    return segments


def _coordinates(segments):
    return [[[point.latitude, point.longitude] for point in segment] for segment in segments]


def map_segments(kind, points):
    """Keep source order and avoid joining points across recording gaps."""
    return _coordinates(_point_segments(kind, points))


def _point_day(record, point):
    if record.kind == "position":
        return record.local_start
    if record.kind == "activity" and point.ordinal < 2:
        return record.local_start if point.ordinal == 0 else record.local_end
    payload = record.payload or {}
    if record.kind == "activity":
        value = _field(payload, "activity", "parking", "startTime")
    else:
        path = payload.get("timelinePath")
        value = _field(path[point.ordinal], "time") if isinstance(path, list) and point.ordinal < len(path) else None
    timestamp = _timestamp(value)
    if timestamp is not None:
        start_offset = payload.get("startTimeTimezoneUtcOffsetMinutes")
        end_offset = payload.get("endTimeTimezoneUtcOffsetMinutes")
        if start_offset is None:
            timestamp = _local_time(payload, "end", timestamp)
        elif end_offset in (None, start_offset):
            timestamp = _local_time(payload, "start", timestamp)
        elif value.endswith("Z"):
            # UTC-only point times do not identify where the recorded offset changed.
            boundaries = [
                (abs(timestamp - boundary), prefix)
                for prefix, boundary in (("start", record.started_at), ("end", record.ended_at))
                if boundary is not None
            ]
            if boundaries:
                _, nearest = min(boundaries, key=lambda boundary: boundary[0])
                timestamp = _local_time(payload, nearest, timestamp)
        return timestamp.date()
    if record.local_end in (None, record.local_start):
        return record.local_start
    if record.local_start is None:
        return record.local_end
    return None


def _points_for_day(record, points, day):
    if record.kind == "visit":
        return points if day <= _last_visit_day(record) else ()
    return (point for point in points if _point_day(record, point) == day)


def _last_visit_day(record):
    payload = record.payload or {}
    last_day = max(day for day in (record.local_start, record.local_end) if day is not None)
    local_end = _local_time(payload, "end", _timestamp(payload.get("endTime")))
    # A stay ending exactly at midnight does not continue into that day.
    if record.local_start != last_day == record.local_end and local_end is not None and local_end.time() == time.min:
        return last_day - timedelta(days=1)
    return last_day


def _day_segments_for_records(owned, day):
    has_points = Exists(TimelinePoint.objects.filter(record_id=OuterRef("pk")))
    ids = list(owned.filter(has_points).order_by("started_at", "pk").values_list(
        "pk", flat=True,
    )[:DAY_RECORD_LIMIT + 1])
    records = owned.in_bulk(ids[:DAY_RECORD_LIMIT])
    points = list(TimelinePoint.objects.filter(record_id__in=records).order_by(
        "record_id", "ordinal",
    )[:DAY_POINT_LIMIT + 1])
    segments = []
    has_path = False
    for record_id, group in groupby(points[:DAY_POINT_LIMIT], key=lambda point: point.record_id):
        record = records[record_id]
        record_segments = _point_segments(record.kind, _points_for_day(record, group, day))
        has_path |= record.kind == "timelinePath" and bool(record_segments)
        segments.extend(record_segments)
    return segments, len(ids) > DAY_RECORD_LIMIT or len(points) > DAY_POINT_LIMIT, has_path


def _day_point_segments(owner, day):
    owned = records_in_period(TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS), day, day)
    segments, limited, has_path = _day_segments_for_records(owned.exclude(kind="position"), day)
    if not has_path:
        locations, locations_limited, _ = _day_segments_for_records(owned.filter(kind="position").defer("payload"), day)
        segments.extend(locations)
        limited |= locations_limited
    return segments, limited


def day_map_segments(owner, day):
    """Return bounded day geometry, separated by source record and point continuity."""
    segments, limited = _day_point_segments(owner, day)
    return _coordinates(segments), limited


@sensitive_variables()
def _coverage(*sources):
    intervals = sorted(
        (segment[0][0], segment[-1][0])
        for source in sources for segment in source
        if segment[0][0] < segment[-1][0]
    )
    merged = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _exclude_covered_points(segments, coverage):
    ends = [end for _, end in coverage]
    for segment in segments:
        part = []
        previous_interval = None
        for point in segment:
            timestamp = point.observed_at
            interval = bisect_left(ends, timestamp) if timestamp is not None else len(ends)
            covered = timestamp is not None and interval < len(coverage) and coverage[interval][0] <= timestamp
            if part and (covered or interval != previous_interval):
                yield part
                part = []
            if not covered:
                part.append(point)
                previous_interval = interval
        if part:
            yield part


def _plausible_link(a, b, seconds):
    """Reject GPS jitter and implausible jumps between sparse measurements."""
    lat, lon = map(radians, a)
    lat2, lon2 = map(radians, b)
    h = sin((lat2 - lat) / 2) ** 2 + cos(lat) * cos(lat2) * sin((lon2 - lon) / 2) ** 2
    meters = 12_742_000 * asin(sqrt(min(1, h)))
    return 50 <= meters <= 50 * seconds


@sensitive_variables()
def _connections(owner, day, google, coverage, tracks, health):
    """Connect only the outside of each merged GPS interval to nearby Google samples."""
    if not coverage:
        return []
    endpoints = {stamp: xy for source in (tracks, health) for line in source
                 for stamp, xy in (line[0], line[-1])}
    # Raw positions may be the only observations on the way to a recording.
    raw = TimelinePoint.objects.filter(
        record__owner=owner, record__kind="position", record__local_start=day,
        observed_at__isnull=False,
    ).order_by("observed_at", "pk").values_list("observed_at", "latitude", "longitude")
    points = {stamp: [lat, lon] for stamp, lat, lon in raw[:DAY_POINT_LIMIT]}
    points.update((p.observed_at, [p.latitude, p.longitude])
                  for line in google for p in line if p.observed_at is not None)
    times = sorted(points)
    links = []
    for i, (start, end) in enumerate(coverage):
        for stamp, step, index in ((start, -1, bisect_left(times, start) - 1),
                                   (end, 1, bisect_right(times, end))):
            if not 0 <= index < len(times):
                continue
            other = times[index]
            if step < 0 and i and other <= coverage[i - 1][1]:
                continue
            if step > 0 and i + 1 < len(coverage) and other >= coverage[i + 1][0]:
                continue
            seconds = abs((stamp - other).total_seconds())
            a, b = endpoints[stamp], points[other]
            if seconds <= 1800 and _plausible_link(a, b, seconds):
                links.append([b, a] if step < 0 else [a, b])
    return links


@sensitive_variables()
def mixed_day_map(owner, day):
    """Overlay independently recorded routes and keep Google points outside their spans."""
    google, google_limited = _day_point_segments(owner, day)
    tracks, tracks_limited = timed_track_segments(owner, day)
    health, health_limited = timed_health_segments(owner, day)
    coverage = _coverage(tracks, health)
    sources = (
        ("google", "Google-Zeitachse", _coordinates(_exclude_covered_points(google, coverage))),
        ("connection", "Ungefähre Verbindung", _connections(owner, day, google, coverage, tracks, health)),
        ("tracks", "Tracks", [[point for _, point in segment] for segment in tracks]),
        ("health", "Google Health", [[point for _, point in segment] for segment in health]),
    )
    segments, legend = [], []
    for key, label, geometry in sources:
        if geometry:
            legend.append({"key": key, "label": label, "segments": len(geometry)})
            segments.extend(geometry)
    return segments, google_limited or tracks_limited or health_limited, legend


def previous_drawable_day(owner, before):
    """Find the newest actual point date when the newest record ends on an empty day."""
    records = TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS).filter(
        Exists(TimelinePoint.objects.filter(record_id=OuterRef("pk"))),
    ).alias(
        first_day=Least(Coalesce("local_start", "local_end"), Coalesce("local_end", "local_start")),
        last_day=Greatest(Coalesce("local_start", "local_end"), Coalesce("local_end", "local_start")),
    ).filter(first_day__lt=before).order_by("-last_day", "pk")
    latest = None
    for record in records.iterator(chunk_size=10):
        dates = [day for day in (record.local_start, record.local_end) if day is not None]
        first_day, last_day = min(dates), max(dates)
        if latest and last_day <= latest:
            break
        if record.kind == "visit":
            candidate = min(_last_visit_day(record), before - timedelta(days=1))
        else:
            candidate = max((
                day for point in record.points.iterator(chunk_size=250)
                if (day := _point_day(record, point)) is not None and first_day <= day <= last_day and day < before
            ), default=None)
        if candidate and first_day <= candidate and (latest is None or latest < candidate):
            latest = candidate
    return latest
