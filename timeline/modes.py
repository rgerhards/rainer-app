from collections import defaultdict
from datetime import datetime
import hashlib
from itertools import groupby, pairwise
import json

from django.apps import apps
from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .location_diary import POINT_LIMIT, _distance, _segments
from .drive_context import departure_index, short_drives
from .location_rests import _bounds, rest_intersections
from .mode_models import MovementDay
from .movement_routing import DISPLAY_CONFIDENCE, STRONG_MATCH_CONFIDENCE, RoutingUnavailable, context_route, road_match
from .parking import activity_index, parking_legs


ALGORITHM_VERSION = 9
MAX_LINK_SECONDS = 660
MAX_INFERENCE_ACCURACY_M = 50
MAX_TWO_FIX_MATCH_SECONDS = 300
MAX_TWO_FIX_MATCH_DISTANCE_M = 10_000
MAX_POINTS_PER_MATCH = 21
MAX_DAILY_MATCHES = 36
MAX_DAY_SECTIONS = 600


def _point_ref(point):
    return f"{point.account_id}:{point.point_id}"


def _epoch_ms(point):
    return int(point.recorded_at.timestamp() * 1000)


def _classify(before, after):
    seconds = (after.recorded_at - before.recorded_at).total_seconds()
    distance = _distance(before, after)
    if seconds < 1 or seconds > MAX_LINK_SECONDS or max(before.accuracy, after.accuracy) > MAX_INFERENCE_ACCURACY_M:
        return "unknown", "low", distance
    uncertainty = before.accuracy + after.accuracy
    lower_speed = (distance - uncertainty) / seconds
    upper_speed = (distance + uncertainty) / seconds
    # A long step with a large lower speed is typical of motor traffic.
    if lower_speed >= 6:
        return "car", "high" if lower_speed >= 11 else "medium", distance
    # Slow urban driving can look like walking. Keep walking at medium confidence.
    if lower_speed >= 0.45 and upper_speed <= 2.4:
        return "foot", "medium", distance
    return "unknown", "low", distance


def _sections(segments):
    for segment in segments:
        edges = [
            (i, *_classify(a, b)) for i, (a, b) in enumerate(pairwise(segment))
            if a.account_id == b.account_id and a.recorded_at < b.recorded_at
        ]
        for (mode, confidence), group in groupby(edges, key=lambda row: row[1:3]):
            run = []
            for edge in group:
                if run and (edge[0] != run[-1][0] + 1 or (
                    mode == "car" and len(run) == MAX_POINTS_PER_MATCH - 1
                )):
                    yield mode, confidence, segment[run[0][0]:run[-1][0] + 2], sum(row[3] for row in run)
                    run = []
                run.append(edge)
            if run:
                yield mode, confidence, segment[run[0][0]:run[-1][0] + 2], sum(row[3] for row in run)


def _trips(segments, index, departures):
    parked = {}
    for number, segment in enumerate(segments):
        first = segment[0]
        events = index.get((first.account_id, first.session_id))
        cursor = 0
        if events and first.session_id and all(p.account_id == first.account_id for p in segment):
            prior = segments[number - 1][-1] if number else None
            drives = list(short_drives(segment, events, departures, _classify, prior))
            legs = [(a, b, points, origin, "high") for a, b, points, origin in drives]
            for left, right, points in parking_legs(segment, events, _classify, parked):
                if not any(a < right and b > left for a, b, _, _ in drives):
                    legs.append((left, right, points, None, "medium"))
            for left, right, anchors, origin, confidence in sorted(legs, key=lambda row: row[0]):
                for part in _sections([segment[cursor:left + 1]]):
                    yield *part, False, None
                yield ("car", confidence, anchors,
                       sum(_distance(a, b) for a, b in pairwise(anchors)), True, origin)
                cursor = right
        for part in _sections([segment[cursor:]]):
            yield *part, False, None


def _can_match_car_section(points, distance):
    if len(points) > 2:
        return True
    seconds = (points[-1].recorded_at - points[0].recorded_at).total_seconds()
    return seconds <= MAX_TWO_FIX_MATCH_SECONDS and distance <= MAX_TWO_FIX_MATCH_DISTANCE_M


@sensitive_variables()
def _snapshot(owner, day, use_osrm, *, with_activity=False):
    start, end = _bounds(day)
    points = list(apps.get_model("lunch", "LocationDiaryPoint").objects.filter(
        account__user=owner, recorded_at__gte=start, recorded_at__lt=end,
    ).order_by("recorded_at", "pk")[:POINT_LIMIT])
    intersects_rest, _ = rest_intersections(owner, day, points)
    segments, _ = _segments(points, intersects_rest)
    # The existing diary gap rules protect corrections, pauses and recording
    # boundaries. Include those boundaries in the fingerprint for late rest data.
    fingerprint = hashlib.sha256()
    fingerprint.update(json.dumps([ALGORITHM_VERSION, use_osrm]).encode())
    for segment in segments:
        fingerprint.update(b"|")
        for p in segment:
            fingerprint.update(json.dumps([
                _point_ref(p), _epoch_ms(p), p.latitude, p.longitude, p.accuracy, str(p.session_id),
            ]).encode())
    events = activity_index(owner, start, end, fingerprint)
    departures = departure_index(owner, start, end, fingerprint)
    if with_activity:
        return segments, fingerprint.hexdigest(), events, bool(points), departures
    return segments, fingerprint.hexdigest()


@sensitive_variables()
def analyze_day(owner, day):
    if not apps.is_installed("lunch"):
        return "idle"
    osrm_url = getattr(settings, "OSRM_URL", "")
    segments, fingerprint, events, has_points, departures = _snapshot(owner, day, bool(osrm_url), with_activity=True)
    old = MovementDay.objects.filter(owner=owner, day=day).first()
    current = old and old.algorithm_version == ALGORITHM_VERSION and old.source_fingerprint == fingerprint
    if current and not old.match_pending:
        return "cached"
    # Preserve successful road shapes if a transient outage interrupts a retry.
    matched = {
        tuple(section["point_ids"]): section
        for section in old.segments if section.get("geometry")
    } if osrm_url and current else {}
    stored = []
    pending = False
    attempts = 0
    for mode, confidence, points, distance, parking, origin in _trips(segments, events, departures):
        refs = [_point_ref(point) for point in points]
        section = {
            "start": _epoch_ms(origin or points[0]),
            "end": _epoch_ms(points[-1]),
            "mode": mode,
            "confidence": confidence,
            "distance_m": round(distance),
            "point_ids": refs,
        }
        if tuple(refs) in matched:
            section = matched[tuple(refs)]
        elif (
            osrm_url and not pending and mode == "car" and attempts < MAX_DAILY_MATCHES
            and _can_match_car_section(points, distance)
        ):
            attempts += 1
            try:
                routing_points = [origin, *points] if origin else points
                match = context_route(osrm_url, routing_points) if parking else road_match(osrm_url, points, distance)
                if match is None and getattr(origin, "parking_return", False) and attempts < MAX_DAILY_MATCHES:
                    attempts += 1
                    origin = None
                    section["start"] = _epoch_ms(points[0])
                    match = context_route(osrm_url, points)
            except RoutingUnavailable:
                pending = True
            else:
                if match is not None:
                    shape, length, score = match
                    section.update(
                        geometry=shape, matched_distance_m=length, map_score=round(score, 2),
                        map_uncertain=score < STRONG_MATCH_CONFIDENCE,
                    )
                    if parking and confidence == "high":
                        section["map_kind"] = "drive"
                        returning = getattr(origin, "parking_return", False)
                        section["from_stay"] = origin is not None and not returning
                        if returning:
                            section["parking_return"] = True
                    elif confidence == "high" and score >= DISPLAY_CONFIDENCE and len(points) >= 3:
                        section["map_kind"] = "road"
        stored.append(section)
        if len(stored) == MAX_DAY_SECTIONS:
            break
    if has_points:
        MovementDay.objects.update_or_create(owner=owner, day=day, defaults={
            "algorithm_version": ALGORITHM_VERSION, "source_fingerprint": fingerprint, "segments": stored, "match_pending": pending,
        })
    elif old:
        old.delete()
    return "pending" if pending else "updated"


def _stored_sections(owner, day):
    if not apps.is_installed("lunch"):
        return []
    return MovementDay.objects.filter(owner=owner, day=day).values_list("segments", flat=True).first() or []


def day_segments(account, day):
    """Stored estimates for the Android today screen, without map geometries."""
    return [
        {key: section[key] for key in ("start", "end", "mode", "confidence", "distance_m")}
        for section in _stored_sections(account.user, day)
    ]


def _short_time(epoch_ms):
    return timezone.localtime(datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.get_default_timezone())).strftime(
        "%H:%M %Z",
    )


@sensitive_variables()
def map_movement(owner, day, segments):
    """Only show a cached estimate if every supporting point is still contiguous."""
    cached = _stored_sections(owner, day)
    if not cached:
        return []
    by_ref = defaultdict(list)
    for segment_index, segment in enumerate(segments):
        for index, point in enumerate(segment):
            by_ref[_point_ref(point)].append((segment_index, index))
    results = []
    for section in cached:
        ids = section["point_ids"]
        for segment_index, index in by_ref.get(ids[0], ()):
            support = segments[segment_index][index:index + len(ids)]
            if ids == [_point_ref(point) for point in support]:
                results.append({
                    **{key: val for key, val in section.items() if key != "point_ids"},
                    "segment": segment_index,
                    "from_index": index,
                    "to_index": index + len(ids) - 1,
                    "start_label": _short_time(section["start"]),
                    "end_label": _short_time(section["end"]),
                })
                break
    return results
