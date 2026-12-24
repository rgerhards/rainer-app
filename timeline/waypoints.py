from datetime import date
import math
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .models import DiaryWaypoint
from .forms import FIRST_MAP_DAY, LAST_MAP_DAY


def manual_waypoints(owner, day):
    """Return this owner's saved shape points indexed by measured gap endpoints."""
    return {
        (str(row.before_point), str(row.after_point)): {
            "id": row.pk,
            "latitude": row.latitude,
            "longitude": row.longitude,
        }
        for row in DiaryWaypoint.objects.filter(owner=owner, day=day)
    }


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


def _is_connected_gap(owner, day, before, after):
    # Import locally: location_diary calls manual_waypoints for its render data.
    from .location_diary import diary_map

    _, _, summary = diary_map(owner, day)
    if not summary:
        return False
    return any(
        gap.get("connected") is True
        and gap.get("before") == str(before)
        and gap.get("after") == str(after)
        for gap in summary.get("gaps", ())
    )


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
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"error": "invalid_request"}, status=400)
    if before == after or not _is_connected_gap(request.user, day, before, after):
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    row, _ = DiaryWaypoint.objects.update_or_create(
        owner=request.user, day=day, before_point=before, after_point=after,
        defaults={"latitude": latitude, "longitude": longitude},
    )
    return JsonResponse({"id": row.pk, "latitude": row.latitude, "longitude": row.longitude})


@login_required
@require_POST
@never_cache
@sensitive_variables()
def waypoint_delete(request):
    try:
        day = _day(request.POST.get("day", ""))
        before = _uuid(request.POST.get("before"))
        after = _uuid(request.POST.get("after"))
    except (TypeError, ValueError, OverflowError):
        return JsonResponse({"error": "invalid_request"}, status=400)
    if before == after or not _is_connected_gap(request.user, day, before, after):
        return JsonResponse({"error": "gap_unavailable"}, status=404)
    deleted, _ = DiaryWaypoint.objects.filter(
        owner=request.user, day=day, before_point=before, after_point=after,
    ).delete()
    return JsonResponse({"deleted": bool(deleted)})
