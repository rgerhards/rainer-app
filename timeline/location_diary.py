from datetime import datetime, time, timedelta
from itertools import pairwise

from django.apps import apps
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between

from .location_rests import rest_intersections
from .waypoints import manual_waypoints


# Even a 25-hour day at one fix per second fits. Marker density is capped separately.
POINT_LIMIT = 100_000
MAX_ACCURACY_M = 100
# A stationary sample is due every 15 minutes. Allow for fix and wake-up delays.
MAX_GAP = timedelta(minutes=20)
MAX_SPEED_M_S = 300 / 3.6
MIN_DOZE_DISTANCE_M = 150
STAY_RADIUS_M = 60
MIN_STAY_DURATION = timedelta(minutes=10)


def _owned_points(owner):
    if not apps.is_installed("lunch"):
        return None
    return apps.get_model("lunch", "LocationDiaryPoint").objects.filter(account__user=owner)


def latest_diary_day(owner):
    owned = _owned_points(owner)
    if owned is None:
        return None
    recorded_at = owned.filter(accuracy__lte=MAX_ACCURACY_M).order_by("-recorded_at").values_list(
        "recorded_at", flat=True,
    ).first()
    return timezone.localdate(recorded_at) if recorded_at else None


def _distance(before, after):
    return distance_between((before.latitude, before.longitude), (after.latitude, after.longitude))


def _plausible_speed(before, after):
    elapsed = after.recorded_at - before.recorded_at
    # Account for the uncertainty at both ends before inferring an implausible speed.
    return _distance(before, after) <= elapsed.total_seconds() * MAX_SPEED_M_S + before.accuracy + after.accuracy


def _plausible_link(before, after):
    return (
        before.session_id == after.session_id
        and after.recorded_at - before.recorded_at <= MAX_GAP
        and _plausible_speed(before, after)
    )


def _outliers(points, intersects_rest):
    for index in range(1, len(points) - 1):
        before, point, after = points[index - 1:index + 2]
        if (
            before.session_id == point.session_id == after.session_id
            and not intersects_rest(before, after)
            and _plausible_link(before, after)
            and not _plausible_link(before, point)
            and not _plausible_link(point, after)
        ):
            yield index


def _segments(points, intersects_rest):
    usable = []
    skipped = False
    for point in points:
        if point.accuracy > MAX_ACCURACY_M:
            skipped = True
            continue
        point.after_exclusion = skipped
        skipped = False
        usable.append(point)
    rejected = set(_outliers(usable, intersects_rest))
    segments = []
    previous = None
    for index, point in enumerate(usable):
        if index in rejected:
            previous = None
            continue
        if (
            previous is None or point.missed or point.after_exclusion
            or not _plausible_link(previous, point) or intersects_rest(previous, point)
        ):
            segments.append([])
        segments[-1].append(point)
        previous = point
    return segments, len(points) - len(usable) + len(rejected)


def _stays(segment):
    start = 0
    while start < len(segment):
        end = start + 1
        while end < len(segment) and _distance(segment[start], segment[end]) <= STAY_RADIUS_M:
            end += 1
        candidate = segment[start:end]
        if len(candidate) >= 3 and candidate[-1].recorded_at - candidate[0].recorded_at >= MIN_STAY_DURATION:
            center = min(candidate, key=lambda point: point.accuracy)
            yield {
                "coordinates": [center.latitude, center.longitude],
                "start": _clock(candidate[0]),
                "end": _clock(candidate[-1]),
            }
        start = end


def _clock(point):
    return timezone.localtime(point.recorded_at).strftime("%H:%M:%S %Z")


def _gaps(owner, day, segments, intersects_rest):
    gaps = []
    waypoints = None
    for before, after in pairwise(segments):
        a, b = before[-1], after[0]
        rest = intersects_rest(a, b)
        connected = bool(not rest and a.session_id and a.session_id == b.session_id and _plausible_speed(a, b))
        gap = {"start": _clock(a), "end": _clock(b), "rest": bool(rest), "wifi": rest == "wifi", "connected": connected}
        # A visual hint only. Keep pauses out of measured distances.
        gap["doze_bridge"] = bool(
            rest == "doze" and a.session_id and a.session_id == b.session_id
            and _distance(a, b) > max(MIN_DOZE_DISTANCE_M, a.accuracy + b.accuracy)
            and _plausible_speed(a, b)
        )
        gap["connected"] = connected or gap["doze_bridge"]
        if gap["connected"]:
            if waypoints is None:
                waypoints = manual_waypoints(owner, day)
            before_id, after_id = str(a.point_id), str(b.point_id)
            gap.update(before=before_id, after=after_id, waypoints=waypoints.get((before_id, after_id), []))
        gaps.append(gap)
    return gaps


def _map_sample(point, departures):
    sample = {"time": _clock(point), "accuracy": point.accuracy}
    if (point.account_id, point.point_id) in departures:
        sample["departure"] = str(point.point_id)
    return sample


@sensitive_variables()
def diary_map(owner, day):
    owned = _owned_points(owner)
    if owned is None:
        return [], False, None
    zone = timezone.get_current_timezone()
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    points = list(owned.filter(recorded_at__gte=start, recorded_at__lt=end).order_by(
        "recorded_at", "pk",
    )[:POINT_LIMIT + 1])
    if not points:
        return [], False, None

    intersects_rest, departures = rest_intersections(owner, day)
    segments, excluded = _segments(points[:POINT_LIMIT], intersects_rest)
    from .modes import map_movement

    geometry = [[[point.latitude, point.longitude] for point in segment] for segment in segments]
    summary = {
        "key": "diary",
        "label": "Android · Standorttagebuch",
        "segments": len(segments),
        "excluded": excluded,
        "points": [
            [_map_sample(point, departures) for point in segment]
            for segment in segments
        ],
        "stays": [stay for segment in segments for stay in _stays(segment)],
        "gaps": _gaps(owner, day, segments, intersects_rest),
        "movement": map_movement(owner, day, segments),
    }
    return geometry, len(points) > POINT_LIMIT, summary
