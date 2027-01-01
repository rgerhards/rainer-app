from collections import defaultdict
from datetime import UTC, date, datetime
from hashlib import sha256
from itertools import pairwise
import json
import math
from time import monotonic
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .models import DiaryWaypoint
from .forms import FIRST_MAP_DAY, LAST_MAP_DAY


def manual_waypoints(owner, day):
    """Return this owner's saved shape points indexed by measured endpoints."""
    intervals = defaultdict(list)
    for row in DiaryWaypoint.objects.filter(owner=owner, day=day).order_by("position"):
        intervals[str(row.before_point), str(row.after_point)].append(_serialize(row))
    return intervals


def _serialize(row):
    result = {"id": row.pk, "latitude": row.latitude, "longitude": row.longitude}
    if row.recorded_at is not None:
        local = timezone.localtime(row.recorded_at)
        result.update(manual=True, recorded_at=local.isoformat(), time=local.strftime("%H:%M:%S %Z"))
    return result


def chronological_waypoints(via):
    return sorted(
        (point for point in via if point.get("manual")),
        key=lambda point: datetime.fromisoformat(point["recorded_at"]),
    )


@sensitive_variables()
def anchor_points(start, via, end):
    return [start, *([point["latitude"], point["longitude"]] for point in via), end]


@sensitive_variables()
def anchor_shape_key(points):
    return sha256(json.dumps(points, separators=(",", ":")).encode()).hexdigest()


@sensitive_variables()
def _shapes(owner, start, via, end, deadline, *, base=None, road_results=None, foot_results=None):
    from . import manual_routing

    if not via:
        return {}
    points = anchor_points(start, via, end)
    if road_results is not None:
        signature = anchor_shape_key(points)
        return {
            key: shape for key, source in (("road", road_results), ("foot", foot_results or {}))
            if (shape := source.get(signature))
        }
    if base:
        from .movement_routing import RoutingUnavailable
        from .valhalla_walk import walk_shape

        shapes = manual_routing.manual_shapes(owner.pk, points, deadline=deadline, base=base, include_foot=False)
        try:
            if foot := walk_shape(points, deadline):
                shapes["foot"] = foot
        except RoutingUnavailable:
            pass
        return shapes
    return manual_routing.manual_shapes(owner.pk, points, deadline=deadline)


@sensitive_variables()
def add_manual_routes(owner, geometry, source, *, road_results=None, foot_results=None):
    """Apply manual anchors after automatic estimates, including older edits."""
    deadline = monotonic() + 3
    saved = source.get("segmentWaypoints", {})
    if saved:
        routes = {}
        for segment, samples in zip(geometry, source["points"]):
            for i, sample in enumerate(samples[:-1]):
                key = sample["id"]
                if key in saved:
                    routes[key] = _shapes(
                        owner, segment[i], saved[key], segment[i + 1], deadline,
                        road_results=road_results, foot_results=foot_results,
                    )
        source["manualRoutes"] = routes
    for i, gap in enumerate(source.get("gaps", [])):
        if gap.get("connected") and gap.get("waypoints"):
            gap["routes"] = _shapes(
                owner, geometry[i][-1], gap["waypoints"], geometry[i + 1][0], deadline,
                road_results=road_results, foot_results=foot_results,
            )


def _recorded_at(value, bounds):
    if bounds == (None, None):
        if value:
            raise ValueError
        return None
    recorded_at = datetime.fromisoformat(value)
    if timezone.is_naive(recorded_at):
        raise ValueError
    recorded_at = recorded_at.astimezone(UTC)
    if not bounds[0] < recorded_at < bounds[1]:
        raise ValueError
    return recorded_at


def _day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value or not FIRST_MAP_DAY <= parsed <= LAST_MAP_DAY:
        raise ValueError
    return parsed


def _uuid(value):
    if not isinstance(value, str):
        raise ValueError
    return UUID(value)


def _coordinate(value, low, high):
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError
    return number


def _waypoint_id(value):
    if not value:
        return None
    number = int(value)
    if not 0 < number <= 2**63 - 1:
        raise ValueError
    return number


def _locked_gap(owner, day, before, after):
    # Lock a row that exists even when this gap has no waypoints yet.
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    return DiaryWaypoint.objects.filter(
        owner=owner, day=day, before_point=before, after_point=after,
    ).order_by("position")


def _editable_interval(owner, day, before, after):
    # Import locally: location_diary calls manual_waypoints for its render data.
    from .location_diary import diary_map

    geometry, _, summary = diary_map(owner, day)
    if not summary:
        return None
    before_id, after_id = str(before), str(after)
    for i, gap in enumerate(summary.get("gaps", ())):
        if gap.get("connected") and gap["before"] == before_id and gap["after"] == after_id:
            return (None, None), geometry[i][-1], geometry[i + 1][0]
    for coords, segment in zip(geometry, summary["points"]):
        for i, (left, right) in enumerate(pairwise(segment)):
            if left.get("editableAfter") and left["id"] == before_id and right["id"] == after_id:
                bounds = datetime.fromisoformat(left["at"]), datetime.fromisoformat(right["at"])
                return bounds, coords[i], coords[i + 1]
    return None


def _route_response(request, day, interval, result):
    # Routing must never hold the account row lock or roll back a saved point.
    if isinstance(result, JsonResponse):
        return result
    from .foot_cache import analyze_walks
    from .routing_comparison import routing_bases, selected_diary_router

    owner = request.user
    analyze_walks(owner, day)
    _, start, end = interval
    base = routing_bases().get("valhalla") if selected_diary_router(request) == "valhalla" else None
    routes = _shapes(owner, start, result["waypoints"], end, monotonic() + 3, base=base)
    if routes:
        result["routes"] = routes
    return JsonResponse(result)


@login_required
@require_POST
@never_cache
@sensitive_variables()
def waypoint_save(request):
    try:
        day = _day(request.POST.get("day", ""))
        before = _uuid(request.POST.get("before"))
        after = _uuid(request.POST.get("after"))
        latitude = _coordinate(request.POST.get("latitude"), -90, 90)
        longitude = _coordinate(request.POST.get("longitude"), -180, 180)
        waypoint_id = _waypoint_id(request.POST.get("waypoint"))
        left = _waypoint_id(request.POST.get("left"))
        right = _waypoint_id(request.POST.get("right"))
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"error": "invalid_request"}, status=400)
    interval = _editable_interval(request.user, day, before, after) if before != after else None
    if interval is None:
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    try:
        recorded_at = _recorded_at(request.POST.get("recorded_at"), interval[0])
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"error": "invalid_time"}, status=400)
    result = _save(request.user, day, before, after, waypoint_id, recorded_at, latitude, longitude, left, right)
    return _route_response(request, day, interval, result)


@sensitive_variables()
@transaction.atomic
def _save(owner, day, before, after, waypoint_id, recorded_at, latitude, longitude, left, right):
    gap = _locked_gap(owner, day, before, after)
    points = list(gap)
    if recorded_at is not None and any(
        point.pk != waypoint_id and point.recorded_at == recorded_at for point in points
    ):
        return JsonResponse({"error": "time_conflict"}, status=409)
    if waypoint_id is not None:
        point = next((point for point in points if point.pk == waypoint_id), None)
        if point is None:
            return JsonResponse({"error": "waypoint_unavailable"}, status=404)
        point.latitude = latitude
        point.longitude = longitude
        if recorded_at is not None:
            point.recorded_at = recorded_at
        point.save(update_fields=["latitude", "longitude", "recorded_at", "updated_at"])
    else:
        if recorded_at is not None:
            index = len(points)
        else:
            boundaries = pairwise([None, *(point.pk for point in points), None])
            index = next((i for i, pair in enumerate(boundaries) if pair == (left, right)), None)
            if index is None:
                return JsonResponse({"error": "segment_changed"}, status=409)
        position = points[index - 1].position + 1 if index else 0
        # Move higher positions first so the uniqueness constraint holds throughout.
        for point in reversed(points[index:]):
            point.position += 1
            point.save(update_fields=["position"])
        point = gap.create(
            owner=owner, day=day, before_point=before, after_point=after,
            latitude=latitude, longitude=longitude, position=position, recorded_at=recorded_at,
        )
        points.insert(index, point)
    waypoints = [_serialize(point) for point in points]
    return {
        "id": point.pk, "waypoints": chronological_waypoints(waypoints) if recorded_at is not None else waypoints,
    }


@login_required
@require_POST
@never_cache
@sensitive_variables()
def waypoint_delete(request):
    try:
        day = _day(request.POST.get("day", ""))
        before = _uuid(request.POST.get("before"))
        after = _uuid(request.POST.get("after"))
        waypoint_id = _waypoint_id(request.POST.get("waypoint"))
        if waypoint_id is None:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"error": "invalid_request"}, status=400)
    interval = _editable_interval(request.user, day, before, after) if before != after else None
    if interval is None:
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    with transaction.atomic():
        gap = _locked_gap(request.user, day, before, after)
        deleted, _ = gap.filter(pk=waypoint_id).delete()
        if not deleted:
            return JsonResponse({"error": "waypoint_unavailable"}, status=404)
        waypoints = [_serialize(point) for point in gap]
    if interval[0][0] is not None:
        waypoints = chronological_waypoints(waypoints)
    return _route_response(request, day, interval, {"waypoints": waypoints})
