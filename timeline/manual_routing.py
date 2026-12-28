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

from tracks.gpx import distance_between

from .ev_routing import PlanningError, request_osrm
from .foot_display import _index


MAX_ANCHORS = 50
MAX_SHAPE_POINTS = 4_000
ROAD_ENDPOINT_SNAP_M = 100
ROAD_VIA_SNAP_M = 25
MAX_OSRM_TIMEOUT = 2
CACHE_SECONDS = 300


def _coordinate(point):
    lat, lon = map(float, point)
    if not (isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid route coordinate")
    return [lat, lon]


def _road_leg(start, end, steps, start_limit, end_limit):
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
    if (not vertices or distance_between(start, vertices[0]) > start_limit
            or distance_between(end, vertices[-1]) > end_limit):
        raise ValueError("Road too far from an anchor")
    line = [start, *vertices, end]
    distance = sum(distance_between(a, b) for a, b in pairwise(line))
    if distance > 3 * distance_between(start, end) + 300:
        raise ValueError("Road detour is too long")
    return line


@sensitive_variables()
def _road_shape(points, deadline):
    limits = [ROAD_ENDPOINT_SNAP_M, *([ROAD_VIA_SNAP_M] * (len(points) - 2)), ROAD_ENDPOINT_SNAP_M]
    radiuses = ";".join(map(str, limits))
    remaining = deadline - monotonic()
    if remaining <= 0:
        return None
    data = request_osrm(
        "route", points,
        f"overview=false&steps=true&geometries=geojson&continue_straight=false&radiuses={radiuses}",
        min(MAX_OSRM_TIMEOUT, remaining),
    )
    waypoints = data["waypoints"]
    legs = data["routes"][0]["legs"]
    if len(waypoints) != len(points) or len(legs) != len(points) - 1:
        raise ValueError("Road route omitted a leg")
    if any(not 0 <= waypoint["distance"] <= limit for waypoint, limit in zip(waypoints, limits)):
        raise ValueError("Road too far from an anchor")
    line = [points[0]]
    for (start, end), (start_limit, end_limit), leg in zip(pairwise(points), pairwise(limits), legs):
        line.extend(_road_leg(start, end, leg["steps"], start_limit, end_limit)[1:])
        if len(line) > MAX_SHAPE_POINTS:
            raise ValueError("Too many road vertices")
    return line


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
    except (PlanningError, OSError, TypeError, ValueError, KeyError, AttributeError, IndexError, OverflowError):
        return None
    if shape is None or monotonic() >= deadline:
        return None
    try:
        cache.set(key, shape, CACHE_SECONDS)
    except Exception:
        pass
    return shape


@sensitive_variables()
def manual_shapes(owner_id, points, *, deadline):
    """Return display shapes that preserve every anchor in the supplied order."""
    if not 3 <= len(points) <= MAX_ANCHORS:
        return {}
    try:
        points = [_coordinate(point) for point in points]
    except (TypeError, ValueError, OverflowError):
        return {}
    shapes = {}
    if settings.OSRM_URL:
        if road := _cached_shape(owner_id, points, ("road", settings.OSRM_URL), _road_shape, deadline):
            shapes["road"] = road
    if foot_version := _foot_version():
        if foot := _cached_shape(owner_id, points, ("foot", foot_version), _foot_shape, deadline):
            shapes["foot"] = foot
    return shapes
