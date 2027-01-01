"""Optional local route geometry through manually inserted diary points."""

from hashlib import sha256
from itertools import pairwise
import json
from math import isfinite
from pathlib import Path
from time import monotonic

from django.conf import settings
from django.core.cache import cache
from django.views.decorators.debug import sensitive_variables

from core.valhalla import URL_PREFIX, ValhallaUnavailable, decode_shape, request_valhalla, route_locations
from tracks.gpx import distance_between

from .ev_routing import PlanningError, request_osrm
from .foot_display import _index
from .movement_routing import RoutingUnavailable


MAX_ANCHORS = 50
MAX_SHAPE_POINTS = 4_000
ROAD_ENDPOINT_SNAP_M = 100
ROAD_VIA_SNAP_M = 25
MAX_ROUTING_TIMEOUT = 2
CACHE_SECONDS = 300


def _coordinate(point):
    lat, lon = map(float, point)
    if not (isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid route coordinate")
    return [lat, lon]


def _step_vertices(steps):
    vertices = []
    for step in steps:
        geometry = step["geometry"]
        coordinates = geometry["coordinates"]
        if geometry["type"] != "LineString" or not coordinates:
            raise ValueError("Invalid road step")
        if len(vertices) + len(coordinates) > MAX_SHAPE_POINTS:
            raise ValueError("Too many road vertices")
        part = [_coordinate((lat, lon)) for lon, lat in coordinates]
        if vertices and distance_between(vertices[-1], part[0]) > 1:
            raise ValueError("Disconnected road steps")
        vertices.extend(part[1:] if vertices else part)
    return vertices


def _road_leg(start, end, vertices, start_limit, end_limit):
    if (not vertices or distance_between(start, vertices[0]) > start_limit
            or distance_between(end, vertices[-1]) > end_limit):
        raise ValueError("Road too far from an anchor")
    line = [start, *vertices, end]
    distance = sum(distance_between(a, b) for a, b in pairwise(line))
    if distance > 3 * distance_between(start, end) + 300:
        raise ValueError("Road detour is too long")
    return line


@sensitive_variables()
def _road_shape(points, deadline, base, *, limits=None, shape_limit=MAX_SHAPE_POINTS):
    if limits is None:
        limits = [ROAD_ENDPOINT_SNAP_M, *([ROAD_VIA_SNAP_M] * (len(points) - 2)), ROAD_ENDPOINT_SNAP_M]
    radiuses = ";".join(map(str, limits))
    remaining = deadline - monotonic()
    if remaining <= 0:
        return None
    timeout = min(MAX_ROUTING_TIMEOUT, remaining)
    if base.startswith(URL_PREFIX):
        try:
            data = request_valhalla(base.removeprefix(URL_PREFIX), "route", {
                "locations": route_locations(points, limits), "directions_type": "none",
            }, timeout=timeout)
            if data is None:
                return None
            legs = data["trip"]["legs"]
            if len(legs) != len(points) - 1:
                raise RoutingUnavailable
            vertices = (decode_shape(leg["shape"], shape_limit) for leg in legs)
        except ValhallaUnavailable:
            raise RoutingUnavailable from None
    else:
        # Default calls use the configured OSRM root, including the EV helper's
        # normal response handling. A comparison can select an explicit root.
        options = f"overview=false&steps=true&geometries=geojson&continue_straight=false&radiuses={radiuses}"
        root = {"root": base} if base != settings.OSRM_URL else {}
        data = request_osrm("route", points, options, timeout, **root)
        waypoints = data["waypoints"]
        legs = data["routes"][0]["legs"]
        if len(waypoints) != len(points) or len(legs) != len(points) - 1:
            return None
        if any(not 0 <= waypoint["distance"] <= limit for waypoint, limit in zip(waypoints, limits)):
            return None
        vertices = (_step_vertices(leg["steps"]) for leg in legs)
    try:
        line = [points[0]]
        for (start, end), (start_limit, end_limit), leg in zip(pairwise(points), pairwise(limits), vertices):
            line.extend(_road_leg(start, end, leg, start_limit, end_limit)[1:])
            if len(line) > shape_limit:
                return None
        return line
    except ValueError:
        return None


def _foot_version():
    if not settings.FOOT_OSM_FILE:
        return None
    path = Path(settings.FOOT_OSM_FILE)
    try:
        info = path.stat()
    except OSError:
        return None
    return str(path), info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


@sensitive_variables()
def _foot_shape(points, deadline):
    index = _index()
    if index is None:
        return None
    line = [points[0]]
    matched = False
    for start, end in pairwise(points):
        if monotonic() >= deadline:
            return None
        edge = index.sparse_edges([start, end]).get(0)
        if edge:
            line.extend(_coordinate(point) for point in edge[1:-1])
            matched = True
        line.append(end)
        if len(line) > MAX_SHAPE_POINTS:
            return None
    return line if matched else None


@sensitive_variables()
def _cached_shape(owner_id, points, version, route, deadline):
    packed = json.dumps([str(owner_id), points, version], separators=(",", ":")).encode()
    key = "timeline-manual-shape-v1:" + sha256(packed).hexdigest()
    try:
        existing = cache.get(key)
    except Exception:
        # A cache outage should not prevent a manual point from being displayed.
        existing = None
    if existing is not None:
        return existing
    if monotonic() >= deadline:
        return None
    try:
        shape = route(points, deadline)
    except (PlanningError, RoutingUnavailable, OSError, TypeError, ValueError, KeyError,
            AttributeError, IndexError, OverflowError):
        return None
    if shape is None or monotonic() >= deadline:
        return None
    try:
        cache.set(key, shape, CACHE_SECONDS)
    except Exception:
        pass
    return shape


@sensitive_variables()
def manual_shapes(owner_id, points, *, deadline, base=None, include_foot=True, fresh=False):
    """Return display shapes that preserve every anchor in the supplied order."""
    if not 3 <= len(points) <= MAX_ANCHORS:
        return {}
    try:
        points = [_coordinate(point) for point in points]
    except (TypeError, ValueError, OverflowError):
        return {}
    shapes = {}
    base = settings.OSRM_URL if base is None else base
    if base:
        if fresh:
            try:
                road = _road_shape(points, deadline, base)
            except (PlanningError, TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError):
                raise RoutingUnavailable from None
            except OSError as exc:
                if getattr(exc, "code", None) == 400:
                    road = None
                else:
                    raise RoutingUnavailable from None
        else:
            road = _cached_shape(
                owner_id, points, ("road", base), lambda points, deadline: _road_shape(points, deadline, base), deadline,
            )
        if road:
            shapes["road"] = road
    if include_foot and (foot_version := _foot_version()):
        if foot := _cached_shape(owner_id, points, ("foot", foot_version), _foot_shape, deadline):
            shapes["foot"] = foot
    return shapes
