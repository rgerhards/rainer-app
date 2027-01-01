"""Preview a road connection through the owner's saved diary points."""
from math import isfinite
from time import monotonic

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from .ev_routing import MAX_ROUTE_POINTS, PlanningError, request_osrm
from .location_diary import diary_map
from .manual_routing import _road_shape
from .movement_routing import RoutingUnavailable
from .routing_comparison import routing_bases, selected_diary_router
from .waypoints import _day, _uuid


@sensitive_variables()
def road_line(points, *, valhalla_base=""):
    # Overlap chunks at a mandatory via to stay within the local routing limit.
    line = []
    deadline = monotonic() + 10
    for start in range(0, len(points) - 1, 49):
        chunk = points[start:start + 50]
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError
        limits = [100 if start + i in (0, len(points) - 1) else 30 for i in range(len(chunk))]
        if valhalla_base:
            shape = _road_shape(
                chunk, deadline, valhalla_base, limits=limits,
                shape_limit=MAX_ROUTE_POINTS - len(line) + bool(line),
            )
            if not shape:
                raise ValueError
            line.extend(shape[1:] if line else shape)
            continue
        data = request_osrm("route", chunk, "overview=full&geometries=geojson&steps=false", min(5, remaining))
        if (len(data["waypoints"]) != len(chunk)
                or any(not 0 <= w["distance"] <= limit for w, limit in zip(data["waypoints"], limits))):
            raise ValueError
        coords = data["routes"][0]["geometry"]["coordinates"]
        if len(coords) < 2 or len(line) + len(coords) > MAX_ROUTE_POINTS:
            raise ValueError
        if line and line[-1] != coords[0][::-1]:
            raise ValueError
        for lon, lat in coords[1 if line else 0:]:
            if not (isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
            line.append([lat, lon])
    return line


@login_required
@require_POST
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def preview(request):
    try:
        day = _day(request.POST.get("day", ""))
        before, after = (str(_uuid(request.POST.get(k))) for k in ("before", "after"))
    except (TypeError, ValueError):
        return JsonResponse({"error": "invalid_request"}, status=400)
    segments, _, summary = diary_map(request.user, day)
    for i, gap in enumerate((summary or {}).get("gaps", [])):
        if not gap["connected"] or gap["before"] != before or gap["after"] != after:
            continue
        via = [[w["latitude"], w["longitude"]] for w in gap["waypoints"]]
        try:
            provider = {"valhalla_base": routing_bases()["valhalla"]} if selected_diary_router(request) == "valhalla" else {}
            line = road_line([segments[i][-1], *via, segments[i + 1][0]], **provider)
        except (PlanningError, RoutingUnavailable, OSError, TypeError, ValueError, KeyError, IndexError, OverflowError):
            return JsonResponse({"error": "road_unavailable"}, status=422)
        return JsonResponse({"route": line})
    return JsonResponse({"error": "gap_unavailable"}, status=404)
