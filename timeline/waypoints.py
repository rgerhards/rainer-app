from collections import defaultdict
from datetime import date
from itertools import pairwise
import math
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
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
    return {"id": row.pk, "latitude": row.latitude, "longitude": row.longitude}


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


def _is_editable_interval(owner, day, before, after):
    # Import locally: location_diary calls manual_waypoints for its render data.
    from .location_diary import diary_map

    _, _, summary = diary_map(owner, day)
    if not summary:
        return False
    before_id, after_id = str(before), str(after)
    if any(
        gap.get("connected") is True
        and gap.get("before") == before_id
        and gap.get("after") == after_id
        for gap in summary.get("gaps", ())
    ):
        return True
    return any(
        left.get("editableAfter") and left["id"] == before_id and right["id"] == after_id
        for segment in summary["points"]
        for left, right in pairwise(segment)
    )


@login_required
@require_POST
@never_cache
@sensitive_variables()
@transaction.atomic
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
    if before == after or not _is_editable_interval(request.user, day, before, after):
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    gap = _locked_gap(request.user, day, before, after)
    points = list(gap)
    if waypoint_id is not None:
        point = next((point for point in points if point.pk == waypoint_id), None)
        if point is None:
            return JsonResponse({"error": "waypoint_unavailable"}, status=404)
        point.latitude = latitude
        point.longitude = longitude
        point.save(update_fields=["latitude", "longitude", "updated_at"])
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
            owner=request.user, day=day, before_point=before, after_point=after,
            latitude=latitude, longitude=longitude, position=position,
        )
        points.insert(index, point)
    return JsonResponse({"id": point.pk, "waypoints": [_serialize(point) for point in points]})


@login_required
@require_POST
@never_cache
@sensitive_variables()
@transaction.atomic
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
    if before == after or not _is_editable_interval(request.user, day, before, after):
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    gap = _locked_gap(request.user, day, before, after)
    deleted, _ = gap.filter(pk=waypoint_id).delete()
    if not deleted:
        return JsonResponse({"error": "waypoint_unavailable"}, status=404)
    return JsonResponse({"waypoints": [_serialize(point) for point in gap]})
