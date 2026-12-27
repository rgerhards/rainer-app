from bisect import bisect_left
from datetime import time, timedelta
from itertools import groupby

from django.db.models import Exists, OuterRef
from django.db.models.functions import Coalesce, Greatest, Least
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .flight_geometry import aircraft_map
from .foot_display import add_foot_segments
from .health_fallback import timed_health_segments
from .inspect_google import _field, _local_time, _timestamp
from .location_diary import diary_map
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


def _day_segments_for_records(owned, day, flight_records=None, event_records=None):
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
        if flight_records is not None and (
            record.kind == "timelinePath" or (
                record.kind == "activity" and record.local_start == record.local_end == day
                and _field(record.payload or {}, "activity", "topCandidate", "type") == "FLYING"
            )
        ):
            flight_records[record_id] = record.kind
        record_segments = _point_segments(record.kind, _points_for_day(record, group, day))
        if record_segments and event_records is not None:
            event_records[record_id] = (record.kind, record.started_at)
        has_path |= record.kind == "timelinePath" and bool(record_segments)
        segments.extend(record_segments)
    return segments, len(ids) > DAY_RECORD_LIMIT or len(points) > DAY_POINT_LIMIT, has_path


def _day_point_segments(owner, day, flight_records=None, event_records=None):
    owned = records_in_period(TimelineRecord.objects.filter(owner=owner, kind__in=DAY_MAP_KINDS), day, day)
    segments, limited, has_path = _day_segments_for_records(owned.exclude(kind="position"), day, flight_records, event_records)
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


def _flight_geometry(segments, kinds, coverage, aircraft_intervals=()):
    """Keep estimated edges separate from measured geometry and source counts."""
    flights = {}
    path = []
    for segment in segments:
        for point in segment:
            if point.observed_at is None:
                continue
            kind = kinds.get(point.record_id)
            if kind == "activity":
                flights.setdefault(point.record_id, {})[point.ordinal] = point
            elif kind == "timelinePath":
                path.append(point)
    path.sort(key=lambda p: p.observed_at)
    gaps, breaks = [], set()
    for endpoints in flights.values():
        if 0 not in endpoints or 1 not in endpoints:
            continue
        start, end = endpoints[0], endpoints[1]
        a, b = start.observed_at, end.observed_at
        if b <= a or any(left < b and right > a for left, right in coverage):
            continue
        points = [start, *(p for p in path if a < p.observed_at < b), end]
        for left, right in zip(points, points[1:]):
            elapsed = right.observed_at - left.observed_at
            continuous = (left.record_id == right.record_id and right.ordinal == left.ordinal + 1
                          and left is not start)
            if continuous and elapsed < timedelta(minutes=10):
                continue
            if elapsed and (left.latitude, left.longitude) != (right.latitude, right.longitude):
                # Avoid drawing an estimated shortcut across a measured aircraft route.
                if not any(start < right.observed_at.timestamp() and end > left.observed_at.timestamp()
                           for start, end in aircraft_intervals):
                    gaps.append([left, right])
                if continuous:
                    breaks.add(right.pk)
    if not breaks:
        return segments, _coordinates(gaps)
    split = []
    for segment in segments:
        for index, point in enumerate(segment):
            if not index or point.pk in breaks:
                split.append([])
            split[-1].append(point)
    return split, _coordinates(gaps)


@sensitive_variables()
def mixed_day_map(owner, day, *, flights_enabled=True):
    """Overlay independently recorded routes and keep Google points outside their spans."""
    kinds, event_records = {}, {}
    google, google_limited = _day_point_segments(owner, day, kinds if flights_enabled else None, event_records)
    track_events = []
    tracks, tracks_limited = timed_track_segments(owner, day, events=track_events)
    health, health_limited = timed_health_segments(owner, day)
    coverage = _coverage(tracks, health)
    google = list(_exclude_covered_points(google, coverage))
    aircraft_points = {}
    aircraft, reception_gaps, intervals, aircraft_limited = (
        aircraft_map(owner, day, points=aircraft_points) if flights_enabled else ([], [], [], False)
    )
    gaps = []
    if flights_enabled and not google_limited and "activity" in kinds.values():
        google, gaps = _flight_geometry(google, kinds, coverage, intervals)
    sources = (
        ("google", "Google-Zeitachse", _coordinates(google)),
        ("tracks", "Tracks", [[point for _, point in segment] for segment in tracks]),
        ("health", "Google Health", [[point for _, point in segment] for segment in health]),
        ("aircraft", "ADS-B · Flugzeug", aircraft),
    )
    segments, legend = [], []
    google_events = []
    seen = set()
    for segment in google:
        point = segment[0]
        if point.record_id in seen or point.record_id not in event_records:
            continue
        seen.add(point.record_id)
        kind, started_at = event_records[point.record_id]
        at = point.observed_at or (started_at if started_at and timezone.localdate(started_at) == day else None)
        google_events.append({
            "at": at.isoformat() if at else "", "point": [point.latitude, point.longitude],
            "title": {"activity": "Aktivität", "visit": "Aufenthalt", "timelinePath": "Aufgezeichneter Weg"}.get(kind, "Standort"),
            "url": reverse("timeline:detail", args=[point.record_id]),
        })
    events = {"google": google_events, "tracks": track_events, "health": [
        {"at": part[0][0].isoformat(), "point": part[0][1], "title": "Aufgezeichnete Bewegung"}
        for part in health[:50]
    ]}
    for key, label, geometry in sources:
        if geometry:
            legend.append({"key": key, "label": label, "segments": len(geometry)})
            if events.get(key):
                legend[-1]["events"] = events[key]
            if key == "google" and gaps:
                legend[-1]["flightGaps"] = gaps
            if key == "aircraft" and reception_gaps:
                legend[-1]["flightGaps"] = reception_gaps
            if key == "aircraft":
                legend[-1]["flightPoints"] = aircraft_points
            if key in ("tracks", "health"):
                add_foot_segments(legend[-1], tracks if key == "tracks" else health)
            segments.extend(geometry)
    diary, diary_limited, diary_source = diary_map(owner, day, flights_enabled=flights_enabled)
    if diary_source is not None:
        segments.extend(diary)
        legend.append(diary_source)
    limited = google_limited or tracks_limited or health_limited or diary_limited or aircraft_limited
    return segments, limited, legend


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
