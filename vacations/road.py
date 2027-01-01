"""Driving estimates from the configured private routing service."""

import json
from http.client import HTTPException
from math import isfinite
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_safe

from core.valhalla import ValhallaUnavailable, request_valhalla, route_locations

from .plan_access import editable_drafts


MAX_REPLY_BYTES = 2_000_000
MAX_POINTS = 50_000
TIMEOUT_SECONDS = 3
MAX_SNAP_M = 1500


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _number(value):
    return type(value) in (float, int) and isfinite(value)


@sensitive_variables()
def _osrm_response(start, end):
    root = settings.OSRM_URL.rstrip("/")
    # Only use the separate Montenegro graph when both endpoints are in its region.
    if settings.OSRM_ME_URL and all(41.8 <= lat <= 43.6 and 18.4 <= lon <= 20.5 for lat, lon in (start, end)):
        root = settings.OSRM_ME_URL.rstrip("/")
    if not root:
        return {}
    parts = urlsplit(root)
    if parts.scheme not in {"http", "https"} or not parts.hostname or (
        parts.query or parts.fragment or parts.username is not None
    ):
        return {}
    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in (start, end))
    url = (
        f"{root}/route/v1/driving/{coordinates}"
        f"?overview=simplified&geometries=geojson&steps=false&radiuses={MAX_SNAP_M};{MAX_SNAP_M}&generate_hints=false"
    )
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(url, timeout=TIMEOUT_SECONDS) as response:
        raw = response.read(MAX_REPLY_BYTES + 1)
    return {} if len(raw) > MAX_REPLY_BYTES else json.loads(raw)


@sensitive_variables()
def _valhalla_response(start, end):
    data = request_valhalla(settings.VALHALLA_URL, "route", {
        "locations": route_locations((start, end), (MAX_SNAP_M, MAX_SNAP_M)),
        "format": "osrm", "shape_format": "geojson", "directions_type": "none",
    }, timeout=TIMEOUT_SECONDS, max_bytes=MAX_REPLY_BYTES)
    if data is None or len(data["waypoints"]) != 2 or any(
        not 0 <= waypoint["distance"] <= MAX_SNAP_M for waypoint in data["waypoints"]
    ):
        return {}
    return data


@sensitive_variables()
def _route(start, end):
    if None in (*start, *end) or start == end:
        return {}
    try:
        if settings.VACATION_ROUTER == "valhalla" and settings.VALHALLA_URL:
            data = _valhalla_response(start, end)
        else:
            data = _osrm_response(start, end)
        if data.get("code") != "Ok":
            return {}
        item = data["routes"][0]
        geometry = item["geometry"]
        points = geometry["coordinates"]
        if geometry["type"] != "LineString" or not 2 <= len(points) <= MAX_POINTS:
            return {}
        meters, seconds = item["distance"], item["duration"]
        if not (_number(meters) and _number(seconds) and meters >= 0 and seconds >= 0):
            return {}
        line = []
        for lon, lat in points:
            if not (_number(lon) and _number(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                return {}
            line.append([lat, lon])
        return {"points": line, "meters": meters, "seconds": seconds}
    except (ValhallaUnavailable, OSError, HTTPException, AttributeError, IndexError, KeyError, TypeError,
            ValueError, OverflowError, RecursionError):
        return {}


@never_cache
@login_required
@require_safe
def leg(request, pk, start, end):
    draft = get_object_or_404(editable_drafts(request.user), pk=pk)
    stages = draft.stages.only("latitude", "longitude").in_bulk({start, end})
    if start not in stages or end not in stages:
        raise Http404
    origin, destination = stages[start], stages[end]
    return JsonResponse(_route((origin.latitude, origin.longitude), (destination.latitude, destination.longitude)))
