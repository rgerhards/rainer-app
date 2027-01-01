"""Route-specific motorway access. Only the local router sees the itinerary."""
from bisect import bisect_left
from math import atan2, ceil, cos, degrees, radians
import re
from time import monotonic
from urllib.error import HTTPError

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from core.valhalla import ValhallaUnavailable, request_valhalla

from .ev_models import DrivePlan
from .ev_routing import PlanningError, along_route, meters, request_osrm


def bearing(a, b):
    return round(degrees(atan2((b[1] - a[1]) * cos(radians(a[0])), b[0] - a[0]))) % 360


def motorway_ref(step):
    if any("motorway" in (i.get("classes") or []) for i in step["intersections"]):
        match = re.search(r"\bA\s*([0-9]+)\b", step.get("ref", ""))
        if match:
            return match.group(1)
    return None


def on_route(segment, maneuver, entering=False, tolerance=12):
    # Full route geometry contains the junction node. Check carriageway direction
    # too, since the opposite ramp can be only a few metres away.
    point = maneuver["location"][::-1]
    for a, b in zip(segment, segment[1:]):
        if meters(b if not entering else a, point) > tolerance:
            continue
        angle = maneuver["bearing_after" if entering else "bearing_before"]
        if abs((bearing(a, b) - angle + 180) % 360 - 180) < 50:
            return True
    return False


def _joins_route(segment, step, *, valhalla):
    if on_route(segment, step["maneuver"], True, tolerance=3 if valhalla else 12):
        return True
    if not valhalla or step["maneuver"]["type"] not in {"on ramp", "merge"}:
        return False
    # Valhalla may represent the ramp and the motorway as one step with
    # the motorway ref. Look for its first junction on our carriageway.
    for intersection in step["intersections"]:
        direction = intersection.get("out")
        bearings = intersection.get("bearings") or []
        if ("motorway" in (intersection.get("classes") or [])
                and direction is not None and 0 <= direction < len(bearings)
                and on_route(segment, {
                    "location": intersection["location"], "bearing_after": bearings[direction],
                }, True, tolerance=3)):
            return True
    return False


def direct_rest_area(name, ref, inbound, outbound, segment, *, valhalla=False):
    # A short trip or the word Autobahn alone is insufficient evidence.
    label = name + " " + inbound[0].get("destinations", "")
    if not re.search(r"rast(stätte|staette|platz|anlage|hof|station)|\bTR[ -]Anlage", label, re.I):
        return False
    if "autohof" in label.lower() or inbound[0].get("exits"):
        return False
    access = list(inbound)
    for step in outbound:
        if motorway_ref(step):
            return (motorway_ref(step) == ref and _joins_route(segment, step, valhalla=valhalla)
                    and not any(s.get("ref") or "roundabout" in s["maneuver"]["type"]
                                for s in access))
        access.append(step)
    return False


@sensitive_variables()
def access(route, along, stop, *, provider=None):
    lo = max(0, bisect_left(along, stop["at_m"] - 6500) - 1)
    hi = min(len(route) - 1, bisect_left(along, stop["at_m"] + 6500))
    start = bearing(route[lo], route[lo + 1])
    end = bearing(route[hi - 1], route[hi])
    points = [route[lo], (stop["lat"], stop["lon"]), route[hi]]
    valhalla = (provider or settings.EV_ROUTER) == "valhalla"
    if valhalla:
        locations = [{"lat": lat, "lon": lon} for lat, lon in points]
        for location, heading in ((locations[0], start), (locations[-1], end)):
            location.update(heading=heading, heading_tolerance=60)
        try:
            data = request_valhalla(settings.VALHALLA_URL, "route", {
                "locations": locations, "format": "osrm", "shape_format": "geojson",
                "directions_type": "maneuvers",
            })
        except ValhallaUnavailable:
            raise PlanningError("Der lokale Routenplaner ist vorübergehend nicht erreichbar.") from None
        if data is None or any(
            not 0 <= waypoint["distance"] <= limit
            for waypoint, limit in zip(data["waypoints"], (35, 100, 35), strict=True)
        ):
            return None, False
    else:
        try:
            data = request_osrm("route", points,
                                f"steps=true&overview=false&geometries=geojson&bearings={start},60;;{end},60", 3)
        except HTTPError as error:
            if error.code == 400 and re.search(rb'"No(Route|Segment)"', error.read(2048)):
                return None, False
            raise
    if data["waypoints"][1]["distance"] > 100:
        return None, False
    arrival, departure = data["routes"][0]["legs"]
    steps = arrival["steps"]
    segment = route[lo:hi + 1]
    for i in range(len(steps) - 1, 0, -1):
        turn = steps[i]["maneuver"]
        if turn["type"] != "off ramp":
            continue
        ref = motorway_ref(steps[i - 1])
        if not ref or not on_route(segment, turn):
            return None, False
        inbound = steps[i:]
        distance = ceil(round(sum(s["distance"] for s in inbound), 3))
        return distance, direct_rest_area(stop["name"], ref, inbound, departure["steps"], segment, valhalla=valhalla)
    return None, False


@login_required
@require_POST
@never_cache
@sensitive_post_parameters()
@sensitive_variables()
def motorway(request):
    plans = DrivePlan.objects.filter(owner=request.account)
    saved = plans.first()
    created = request.POST.get("created")
    if not saved or not created or saved.payload["created_at"] != created:
        return JsonResponse({}, status=409)
    stops = saved.payload["stops"]
    try:
        offset = int(request.POST.get("offset", ""))
        if not 0 <= offset < len(stops):
            raise ValueError
    except ValueError:
        return JsonResponse({}, status=400)

    results, extra = [], {}
    deadline = monotonic() + 2
    route = saved.payload["route"]
    along = None
    try:
        for index in range(offset, min(offset + 64, len(stops))):
            key = str(index)
            if key not in saved.motorway_access:
                if along is None:
                    along = along_route(route, saved.payload["distance_m"])
                extra[key] = access(route, along, stops[index], provider=saved.payload.get("router", "osrm"))
            distance, rest = saved.motorway_access.get(key, extra.get(key))
            results.append(dict(index=index, motorway_m=distance, rest_area=rest))
            if monotonic() >= deadline:
                break
    except (PlanningError, OSError, ValueError, IndexError, KeyError, TypeError, AttributeError, OverflowError):
        return JsonResponse({}, status=503)

    if extra:
        # Never hold the row lock while contacting the router. Merge concurrent pages
        # only if the owner has not replaced or deleted the plan meanwhile.
        with transaction.atomic():
            current = plans.select_for_update().filter(pk=saved.pk, payload__created_at=created).first()
            if not current:
                return JsonResponse({}, status=409)
            current.motorway_access.update(extra)
            current.save(update_fields=["motorway_access"])
    following = offset + len(results)
    return JsonResponse({"results": results, "next": following if following < len(stops) else None})
