"""Read a bounded slice of the private, local exercise archive."""
import json
from collections import deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import groupby, pairwise
from math import isfinite

from cryptography.fernet import InvalidToken
from django.apps import apps
from django.db.models.functions import Length
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between

from .week_intervals import Interval


DAY = timedelta(days=1)
MAX_DAYS = 7
MAX_RECORDS = 192
MAX_ROUTE_FILES = 16
# A single TCX can approach 16 MiB after Fernet encoding. Keep individual
# reads bounded while allowing a full week of multi-megabyte recordings.
MAX_ROUTE_FILE_BYTES = 16 * 1024 * 1024 + 1024
MAX_ROUTE_BYTES = 7 * 6 * 1024 * 1024
MAX_SUMMARY_BYTES = 64 * 1024
MAX_ROUTE_POINTS = 50_000
MATCH_POINTS = 48
MAX_GAP_SECONDS = 180
MAX_FOOT_SPEED = 3.5
MIN_CAR_SPEED = 6.5
MAX_CAR_SPEED = 65
MIN_CAR_SECONDS = 45
MIN_CAR_METERS = 300
MIN_FAST_RUN_SECONDS = 8
MAX_STOP_SECONDS = 150
MAX_PARKING_SPEED = .55
MAX_PARKING_METERS = 35
MAX_ROUTE_INTERVALS = 48


def _mode(payload):
    exercise_names = set()
    for field in ("exerciseType", "displayName"):
        value = payload.get(field)
        if isinstance(value, str):
            exercise_names.add(value.strip().casefold().removeprefix("exercise_type_"))
    if exercise_names & {"hiking", "hike", "wandern", "wanderung"}:
        return "hike"
    if exercise_names & {"walking", "walk", "gehen", "spazieren", "spaziergang"}:
        return "walk"
    if exercise_names & {"driving", "car", "autofahrt"}:
        return "car"
    return "other"


def _millisecond(instant):
    return round(instant.timestamp() * 1000)


@dataclass(frozen=True)
class _Edge:
    start: datetime
    end: datetime
    left: tuple
    right: tuple
    meters: float
    seconds: float

    @property
    def speed(self):
        return self.meters / self.seconds


@sensitive_variables()
def _edges(points, start, end):
    for (before, left), (after, right) in pairwise(points):
        seconds = (after - before).total_seconds()
        if not (start <= before < after <= end and 0 < seconds <= MAX_GAP_SECONDS):
            yield None
            continue
        yield _Edge(before, after, left, right, distance_between(left, right), seconds)


def _fast_runs(edges):
    source = enumerate(edges)
    for fast, group in groupby(source, key=lambda row: MIN_CAR_SPEED <= row[1].speed <= MAX_CAR_SPEED):
        if not fast:
            continue
        run = list(group)
        first, start = run[0]
        last, finish = run[-1]
        seconds = (finish.end - start.start).total_seconds()
        # A speed spike that quickly returns to the path cannot establish a drive.
        net = distance_between(start.left, finish.right)
        if seconds >= MIN_FAST_RUN_SECONDS and net >= MIN_CAR_SPEED * seconds / 2:
            yield first, last + 1, seconds, sum(edge.meters for _, edge in run)


def _parking_bound(edges, cursor, step):
    if not 0 <= cursor < len(edges):
        return cursor
    anchor = edges[cursor].left if step == 1 else edges[cursor].right
    seconds = 0
    recent = deque()
    while 0 <= cursor < len(edges):
        edge = edges[cursor]
        recent.append((cursor, seconds, edge.left if step == 1 else edge.right))
        seconds += edge.seconds
        endpoint = edge.right if step == 1 else edge.left
        while len(recent) > 1 and seconds - recent[1][1] >= 8:
            recent.popleft()
        local_cursor, local_start, local_anchor = recent[0]
        local_seconds = seconds - local_start
        if local_seconds >= 8 and distance_between(local_anchor, endpoint) > 3 + MAX_PARKING_SPEED * local_seconds:
            return local_cursor
        meters = distance_between(anchor, endpoint)
        if seconds > MAX_STOP_SECONDS or meters > MAX_PARKING_METERS:
            break
        cursor += step
    return cursor


@sensitive_variables()
def _drive_spans(edges):
    groups = []
    for first, last, seconds, meters in _fast_runs(edges):
        if groups and (edges[first].start - edges[groups[-1][1] - 1].end).total_seconds() <= MAX_STOP_SECONDS:
            left, _, earlier_seconds, earlier_meters = groups[-1]
            groups[-1] = left, last, earlier_seconds + seconds, earlier_meters + meters
        else:
            groups.append((first, last, seconds, meters))
    for first, last, seconds, meters in groups:
        if seconds >= MIN_CAR_SECONDS and meters >= MIN_CAR_METERS:
            yield _parking_bound(edges, first - 1, -1) + 1, _parking_bound(edges, last, 1)


def _mode_runs(edges, mode):
    previous = 0
    if mode in {"hike", "walk"}:
        for first, last in _drive_spans(edges):
            yield mode, edges[previous:first]
            yield "car", edges[max(previous, first):last]
            previous = last
    yield mode, edges[previous:]


@sensitive_variables()
def _route_intervals(points, start, end, mode, activity_id):
    if sum(map(len, points)) > MAX_ROUTE_POINTS:
        return [], True
    result, limited = [], False
    for segment in points:
        for connected, group in groupby(_edges(segment, start, end), key=lambda edge: edge is not None):
            if not connected:
                limited = True
                continue
            for kind, run in _mode_runs(list(group), mode):
                maximum = MAX_FOOT_SPEED if kind in {"hike", "walk"} else MAX_CAR_SPEED
                edges = [edge for edge in run if edge.speed <= maximum]
                limited |= len(edges) < len(run)
                distance = sum(edge.meters for edge in edges)
                if distance <= 0:
                    continue
                begin, finish = _millisecond(edges[0].start), _millisecond(edges[-1].end)
                if begin >= finish:
                    continue
                # Omitted edges add no distance. Sample only accepted GPS fixes.
                waypoints = [edges[0].left, *(edge.right for edge in edges)]
                if len(waypoints) > MATCH_POINTS:
                    waypoints = [waypoints[index * (len(waypoints) - 1) // (MATCH_POINTS - 1)]
                                 for index in range(MATCH_POINTS)]
                result.append(Interval(begin, finish, distance, kind, "health_gps", tuple(waypoints), activity_id))
    if len(result) > MAX_ROUTE_INTERVALS:
        largest = sorted(result, key=lambda interval: -interval.meters)[:MAX_ROUTE_INTERVALS]
        return sorted(largest, key=lambda interval: interval.start), True
    return result, limited or not result


@sensitive_variables()
def _summary_interval(payload, mode, start, end, activity_id):
    distance = payload.get("metrics", {}).get("distanceMillimeters")
    if distance is None:
        return None
    meters = float(distance) / 1000
    duration = (end - start).total_seconds()
    begin, finish = _millisecond(start), _millisecond(end)
    speed_limit = MAX_FOOT_SPEED if mode in {"hike", "walk"} else MAX_CAR_SPEED
    if not isfinite(meters) or meters < 0 or begin >= finish or meters > speed_limit * duration:
        return None
    return Interval(begin, finish, meters, mode, "health", (), activity_id)


@sensitive_variables()
def health_intervals(owner, first, last):
    """Return local exercise routes and summary-only fallback distances."""
    if first > last or not getattr(owner, "pk", None) or not apps.is_installed("health"):
        return [], False

    from django.utils import timezone
    from health.archive_api import archive_key, physical_time
    from health.google import HealthError, data_cipher, decrypt
    from health.models import ArchiveMeasurement, ExerciseRoute, GoogleHealthConnection
    from health.tcx import parse_tcx

    connection = GoogleHealthConnection.objects.filter(owner=owner, archive_authorized=True).values_list(
        "pk", "encrypted_archive_key",
    ).first()
    if connection is None:
        return [], False
    connection_id, encrypted_key = connection
    if not encrypted_key:
        return [], True
    try:
        cipher = data_cipher()
        secret = decrypt(cipher, encrypted_key)
    except HealthError:
        return [], True

    limited = (last - first).days >= MAX_DAYS
    last = min(last, first + (MAX_DAYS - 1) * DAY)
    zone = timezone.get_current_timezone()
    lower = datetime.combine(first, time.min, tzinfo=zone)
    upper = datetime.combine(last + DAY, time.min, tzinfo=zone)
    lower_ms, upper_ms = _millisecond(lower), _millisecond(upper)
    # Google's archive keys use the activity's civil day. Travel can put a
    # local start on the adjacent day, and an evening activity can span midnight.
    keys = [archive_key(secret, "day", (first + DAY * offset).isoformat())
            for offset in range(-2, (last - first).days + 3)]
    measurements = ArchiveMeasurement.objects.filter(
        stream__connection_id=connection_id, stream__connection__owner=owner,
        stream__connection__archive_authorized=True, stream__kind="exercise", day_key__in=keys,
    )
    index = list(measurements.annotate(
        summary_size=Length("encrypted_payload"), route_size=Length("route__encrypted_tcx"),
    ).order_by("day_key", "pk").values_list("pk", "summary_size", "route_size")[:MAX_RECORDS + 1])
    limited |= len(index) > MAX_RECORDS
    sizes = {pk: route_size for pk, summary_size, route_size in index[:MAX_RECORDS]
             if 0 < summary_size <= MAX_SUMMARY_BYTES}
    limited |= len(sizes) < min(len(index), MAX_RECORDS)
    result = []
    route_count, remaining_bytes = 0, MAX_ROUTE_BYTES
    rows = measurements.filter(pk__in=sizes).annotate(summary_size=Length("encrypted_payload")).filter(
        summary_size__lte=MAX_SUMMARY_BYTES,
    ).order_by("pk").values_list("pk", "encrypted_payload")
    for pk, ciphertext in rows.iterator(chunk_size=32):
        try:
            payload = json.loads(decrypt(cipher, ciphertext))
            mode = _mode(payload)
            interval = payload["time"]
            start = physical_time(interval["startTime"])
            end = physical_time(interval["endTime"])
        except (AttributeError, HealthError, KeyError, TypeError, ValueError, OverflowError):
            limited = True
            continue
        if end <= lower or start >= upper:
            continue
        activity_id = f"health:{pk}"
        route_size = sizes[pk]
        read_limit = min(remaining_bytes, MAX_ROUTE_FILE_BYTES)
        if route_size and route_count < MAX_ROUTE_FILES and route_size <= read_limit:
            route_count += 1
            route = ExerciseRoute.objects.filter(measurement__in=measurements.filter(pk=pk)).annotate(
                route_size=Length("encrypted_tcx"),
            ).filter(route_size__lte=read_limit).values_list("encrypted_tcx", flat=True).first()
            if route:
                remaining_bytes -= len(route)
                try:
                    track = parse_tcx(cipher.decrypt(bytes(route)), include_times=True)
                    sections, partial = _route_intervals(track, start, end, mode, activity_id)
                except (InvalidToken, HealthError, OverflowError, ValueError):
                    sections, partial = [], True
                result.extend(section for section in sections
                              if section.end > lower_ms and section.start < upper_ms)
                limited |= partial
                # The archive's total may include the portions just rejected.
                continue
        if route_size:
            limited = True
            continue
        limited |= bool(payload.get("hasGps"))
        try:
            summary = _summary_interval(payload, mode, start, end, activity_id)
        except (AttributeError, TypeError, ValueError, OverflowError):
            summary = None
        if summary is not None:
            result.append(summary)
        elif mode != "other" or payload.get("metrics"):
            limited = True
    return result, limited
