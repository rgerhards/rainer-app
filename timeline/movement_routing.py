"""Approximate road shapes via the configured private routing service."""
import json
import math
from itertools import pairwise
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from django.views.decorators.debug import sensitive_variables

from core.valhalla import URL_PREFIX, ValhallaUnavailable, decode_shape, request_valhalla, route_locations
from tracks.gpx import distance_between


MAX_REPLY_BYTES = 1_000_000
MAX_GEOMETRY_POINTS = 2_000
DISPLAY_CONFIDENCE = 0.90
STRONG_MATCH_CONFIDENCE = 0.65
MIN_MATCH_CONFIDENCE = 0.10
MIN_LOW_CONFIDENCE_FIXES = 6
MAX_LOW_CONFIDENCE_SNAP_M = 8
MAX_CONTEXT_SECONDS = 300
# Five minutes at 30 s plus independent vehicle, Wi-Fi and activity fixes.
MAX_CONTEXT_POINTS = 16
PARKING_RADIUS_M = 35
MAX_CONTEXT_DISTANCE_M = 5_000
MAX_DRIVE_SECONDS = 30 * 60
MAX_DRIVE_DISTANCE_M = 40_000
MAX_DRIVE_POINTS = 32
MAX_DRIVE_ALTERNATIVES = 3
MIN_DRIVE_VIA_RADIUS_M = 20
MAX_STOP_JITTER_M = 25
MAX_STOP_SNAP_M = 5
MAX_STOP_INTERVAL_SECONDS = 90
MAX_DRIVE_MANOEUVRING_ALLOWANCE_SECONDS = 30
CONTEXT_ROUTE_SCORE = 0.30


class RoutingUnavailable(Exception):
    """The service failed rather than rejecting a particular trajectory."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _coordinate(raw):
    longitude, latitude = raw
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError
    return [latitude, longitude]


def _two_fix_shape_fits(shape, projections, distance):
    # A two-fix estimate has no intermediate observations to confirm its shape.
    return (
        distance_between(shape[0], projections[0]) <= 5
        and distance_between(shape[-1], projections[-1]) <= 5
        and distance_between(*projections) <= distance + 5
        and sum(distance_between(a, b) for a, b in pairwise(shape)) <= distance + 25
    )


def _route_shape(geometry):
    coords = geometry["coordinates"]
    if geometry["type"] != "LineString" or not 2 <= len(coords) <= MAX_GEOMETRY_POINTS:
        return None
    return [_coordinate(coord) for coord in coords]


def _accepted_match(payload, points, direct_distance):
    matchings = payload["matchings"]
    traces = payload["tracepoints"]
    if len(matchings) != 1 or len(traces) != len(points):
        return None
    match = matchings[0]
    confidence = match["confidence"]
    if not 0 < confidence <= 1:
        return None
    if any(trace is None or trace["matchings_index"] != 0 for trace in traces):
        return None
    if confidence >= DISPLAY_CONFIDENCE and (
        any(trace.get("alternatives_count") != 0 for trace in traces)
        or match["distance"] > direct_distance * 1.20 + 30
    ):
        return None
    low_confidence = confidence < MIN_MATCH_CONFIDENCE
    if low_confidence and (
        len(points) < MIN_LOW_CONFIDENCE_FIXES
        or any(trace.get("alternatives_count") != 0 for trace in traces[1:-1])
    ):
        return None
    two_fixes = len(points) == 2
    if sum(trace.get("alternatives_count", 0) > 0 for trace in traces) > (0 if two_fixes else 1):
        return None
    # At diary intervals OSRM can rate an otherwise coherent match poorly.
    # An uncertain shape requires more points, unique intermediate projections,
    # and a tight fit in both position and distance.
    uncertain = confidence < STRONG_MATCH_CONFIDENCE
    distance = match["distance"]
    if uncertain and (
        len(points) < 5
        or any(trace.get("alternatives_count", 0) for trace in traces[1:-1])
        or distance > direct_distance * 1.18 + 100
    ):
        return None
    projections = [_coordinate(trace["location"]) for trace in traces]
    for point, snapped in zip(points, projections):
        if confidence >= DISPLAY_CONFIDENCE:
            snap_limit = 12
        elif low_confidence:
            snap_limit = MAX_LOW_CONFIDENCE_SNAP_M
        elif two_fixes:
            snap_limit = max(12, point.accuracy)
        else:
            snap_limit = max(8, point.accuracy) if uncertain else max(18, point.accuracy * 2)
        if distance_between((point.latitude, point.longitude), snapped) > snap_limit:
            return None
    seconds = (points[-1].recorded_at - points[0].recorded_at).total_seconds()
    if not 0 < distance <= min(direct_distance * 1.65 + 150, seconds * 83.4):
        return None
    if not 0 <= match["duration"] <= seconds * 1.35 + 60:
        return None
    if two_fixes and (
        distance > direct_distance * 1.30 + 100
        or not 0 < match["duration"] <= seconds * 1.15 + 30
    ):
        return None
    shape = _route_shape(match["geometry"])
    if shape is None or (two_fixes and not _two_fix_shape_fits(shape, projections, distance)):
        return None
    return shape, round(distance), confidence


def _valhalla_match_candidate(path, points, direct_distance):
    traces, edges = path["matched_points"], path["edges"]
    if len(traces) != len(points) or not edges:
        return None
    projections = []
    previous_edge = 0
    for point, trace in zip(points, traces):
        if (trace["type"] not in {"matched", "interpolated"}
                or trace.get("begin_route_discontinuity") or trace.get("end_route_discontinuity")):
            return None
        edge = trace["edge_index"]
        if type(edge) is not int or not previous_edge <= edge < len(edges):
            return None
        previous_edge = edge
        snapped = _coordinate((trace["lon"], trace["lat"]))
        if distance_between((point.latitude, point.longitude), snapped) > 12:
            return None
        projections.append(snapped)
    if any(a["end_shape_index"] != b["begin_shape_index"] for a, b in pairwise(edges)):
        return None
    seconds = (points[-1].recorded_at - points[0].recorded_at).total_seconds()
    distance = sum(edge["length"] for edge in edges) * 1000
    duration = edges[-1]["end_node"]["elapsed_time"]
    if not 0 < distance <= min(direct_distance * 1.20 + 30, seconds * 83.4):
        return None
    if not 0 < duration <= seconds * 1.35 + 60:
        return None
    shape = decode_shape(path["shape"], MAX_GEOMETRY_POINTS)
    if (len(shape) < 2 or edges[0]["begin_shape_index"] != 0
            or edges[-1]["end_shape_index"] != len(shape) - 1
            or distance_between(shape[0], projections[0]) > 5
            or distance_between(shape[-1], projections[-1]) > 5):
        return None
    shape_distance = sum(distance_between(a, b) for a, b in pairwise(shape))
    if abs(shape_distance - distance) > max(25, distance * 0.05):
        return None
    if len(points) == 2 and (
        duration > seconds * 1.15 + 30 or not _two_fix_shape_fits(shape, projections, distance)
    ):
        return None
    return shape, round(distance)


@sensitive_variables()
def _valhalla_match(base, points, direct_distance):
    shape = [
        {"lat": round(p.latitude, 6), "lon": round(p.longitude, 6),
         "time": math.floor(p.recorded_at.timestamp()), "accuracy": max(3, p.accuracy), "radius": 12}
        for p in points
    ]
    try:
        result = request_valhalla(base, "trace_attributes", {
            "shape": shape, "shape_match": "map_snap", "alternates": 1, "units": "kilometers",
            "trace_options": {"search_radius": 12},
            "filters": {
                "action": "include",
                "attributes": [
                    "shape", "edge.length", "edge.begin_shape_index", "edge.end_shape_index",
                    "node.elapsed_time", "matched.point", "matched.type", "matched.edge_index",
                    "matched.begin_route_discontinuity", "matched.end_route_discontinuity",
                ],
            },
        })
        if result is None:
            return None
        best = _valhalla_match_candidate(result, points, direct_distance)
        if best is None:
            return None
        for alternate in result["alternate_paths"]:
            plausible = _valhalla_match_candidate(alternate, points, direct_distance)
            if plausible is not None and plausible[0] != best[0]:
                return None
        # Valhalla's best-path confidence is relative to its alternatives.
        # Expose an application score based on the independent fit checks.
        score = DISPLAY_CONFIDENCE if len(points) >= 3 else STRONG_MATCH_CONFIDENCE
        return *best, score
    except (ValhallaUnavailable, ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise RoutingUnavailable from None


@sensitive_variables()
def _routing_payload(base, service, points, options):
    try:
        server = urlsplit(base)
    except ValueError:
        raise RoutingUnavailable from None
    if server.scheme not in {"http", "https"} or not server.hostname or (
        server.query or server.fragment or server.username is not None
    ):
        raise RoutingUnavailable
    positions = ";".join(f"{p.longitude:.6f},{p.latitude:.6f}" for p in points)
    opener = build_opener(ProxyHandler({}), _NoRedirect)
    try:
        # Keep coordinates between Django and the configured server. Do not follow redirects
        # or use the system proxy. No raw request URL is written to app logs.
        url = f"{base.rstrip('/')}/{service}/v1/driving/{positions}?{urlencode(options)}"
        with opener.open(url, timeout=3) as response:
            data = response.read(MAX_REPLY_BYTES + 1)
    except HTTPError as exc:
        try:
            # OSRM returns HTTP 400 when the coordinates have no usable route.
            if exc.code != 400:
                raise RoutingUnavailable from None
            data = exc.read(MAX_REPLY_BYTES + 1)
        except OSError:
            raise RoutingUnavailable from None
        finally:
            exc.close()
    except (ValueError, OSError, URLError):
        raise RoutingUnavailable from None
    if len(data) > MAX_REPLY_BYTES:
        raise RoutingUnavailable
    try:
        return json.loads(data)
    except ValueError:
        raise RoutingUnavailable from None


@sensitive_variables()
def road_match(base, points, direct_distance):
    if base.startswith(URL_PREFIX):
        return _valhalla_match(base.removeprefix(URL_PREFIX), points, direct_distance)
    payload = _routing_payload(base, "match", points, {
        "geometries": "geojson",
        "overview": "full",
        "gaps": "ignore",
        "tidy": "false",
        "timestamps": ";".join(str(math.floor(p.recorded_at.timestamp())) for p in points),
        "radiuses": ";".join(f"{max(3, p.accuracy):.1f}" for p in points),
    })
    try:
        if payload["code"] in {"NoMatch", "NoSegment"}:
            return None
        if payload["code"] != "Ok":
            raise RoutingUnavailable
        return _accepted_match(payload, points, direct_distance)
    except (ValueError, TypeError, KeyError, IndexError):
        raise RoutingUnavailable from None


def _accepted_context_shape(route, projections, intervals, direct_distance, *,
                            max_distance=MAX_CONTEXT_DISTANCE_M, stops=(), confirmed_drive=False):
    seconds = sum(intervals)
    distance = route["distance"]
    duration = route["duration"]
    if not 0 < distance <= min(max_distance, direct_distance * 2.15 + 150, seconds * 36):
        return None
    legs = route["legs"]
    if len(legs) != len(intervals):
        return None
    visits = [projections[0]]
    moving_seconds = seconds
    for i, (leg, interval, snapped) in enumerate(zip(legs, intervals, projections[1:])):
        # Consecutive observations of the same stop may snap to the very same
        # coordinate. OSRM then has no leg to draw between the observations.
        if i in stops and 0 <= leg["duration"] <= 2 and 0 <= leg["distance"] <= MAX_STOP_SNAP_M:
            moving_seconds -= interval
            continue
        if not 0 < leg["duration"] <= interval * 2 + 45:
            return None
        visits.append(snapped)
    minimum_duration = moving_seconds * 0.30
    if confirmed_drive and len(visits) >= 3:
        # A third road observation corroborates the path even when pulling out
        # or parking takes substantially longer than the router's driving time.
        minimum_duration = max(
            moving_seconds * 0.15, minimum_duration - MAX_DRIVE_MANOEUVRING_ALLOWANCE_SECONDS,
        )
    if len(visits) < 2 or not minimum_duration <= duration <= seconds * 1.35 + 30:
        return None
    shape = _route_shape(route["geometry"])
    if shape is None or (
        distance_between(shape[0], projections[0]) > 5
        or distance_between(shape[-1], projections[-1]) > 5
    ):
        return None
    interior = iter(shape[1:-1])
    for via in visits[1:-1]:
        if not any(distance_between(coord, via) <= 5 for coord in interior):
            return None
    shape_distance = sum(distance_between(a, b) for a, b in pairwise(shape))
    if abs(shape_distance - distance) > max(25, distance * 0.05):
        return None
    return shape


@sensitive_variables()
def context_route(base, points):
    """Estimate a short drive supported by independently confirmed activity."""
    return _context_route(base, points)


@sensitive_variables()
def drive_route(base, points):
    """Estimate a bounded trip with vehicle activity confirmed by the caller."""
    return _context_route(base, points, confirmed_drive=True)


@sensitive_variables()
def _context_route(base, points, *, confirmed_drive=False):
    max_points = MAX_DRIVE_POINTS if confirmed_drive else MAX_CONTEXT_POINTS
    max_seconds = MAX_DRIVE_SECONDS if confirmed_drive else MAX_CONTEXT_SECONDS
    max_distance = MAX_DRIVE_DISTANCE_M if confirmed_drive else MAX_CONTEXT_DISTANCE_M
    if not 2 <= len(points) <= max_points or any(not 0 <= p.accuracy <= 65 for p in points):
        return None
    intervals = [(b.recorded_at - a.recorded_at).total_seconds() for a, b in pairwise(points)]
    if min(intervals) < 1 or sum(intervals) > max_seconds:
        return None
    fixes = [(p.latitude, p.longitude) for p in points]
    distances = [distance_between(a, b) for a, b in pairwise(fixes)]
    direct_distance = sum(distances)
    if not 0 < direct_distance <= max_distance:
        return None
    # A precise fix on a parking lot may still be far from a drivable road.
    # Allow a modest offset at intermediate fixes when vehicle activity is confirmed.
    minimum_radius = MIN_DRIVE_VIA_RADIUS_M if confirmed_drive else 12
    radiuses = [max(minimum_radius, p.accuracy) for p in points]
    radiuses[0] = radiuses[-1] = PARKING_RADIUS_M
    alternatives = "false"
    if len(points) == 2:
        alternatives = str(MAX_DRIVE_ALTERNATIVES) if confirmed_drive else "true"
    try:
        if base.startswith(URL_PREFIX):
            payload = request_valhalla(base.removeprefix(URL_PREFIX), "route", {
                "locations": route_locations(fixes, radiuses, through=True),
                "format": "osrm", "shape_format": "geojson", "directions_type": "none",
                "alternates": MAX_DRIVE_ALTERNATIVES if len(points) == 2 else 0,
            })
            if payload is None:
                return None
        else:
            payload = _routing_payload(base, "route", points, {
                "geometries": "geojson",
                "overview": "full",
                "radiuses": ";".join(f"{radius:.1f}" for radius in radiuses),
                # Alternatives only apply to two waypoints. Intermediate fixes
                # constrain longer routes and must be visited in order.
                "alternatives": alternatives,
                "continue_straight": "true",
            })
        if payload["code"] in {"NoRoute", "NoSegment"}:
            return None
        if payload["code"] != "Ok":
            raise RoutingUnavailable
        waypoints = payload["waypoints"]
        if len(waypoints) != len(points):
            return None
        projections = [_coordinate(waypoint["location"]) for waypoint in waypoints]
        if any(distance_between(fix, snap) > radius for fix, snap, radius in zip(fixes, projections, radiuses)):
            return None
        stops = {
            i for i, ((a, b), distance, elapsed) in enumerate(zip(pairwise(projections), distances, intervals))
            if distance <= MAX_STOP_JITTER_M and elapsed <= MAX_STOP_INTERVAL_SECONDS
            and distance_between(a, b) <= MAX_STOP_SNAP_M
        } if confirmed_drive else ()
        routes = payload["routes"]
        if not routes or (confirmed_drive and len(routes) > 1 + MAX_DRIVE_ALTERNATIVES):
            return None
        chosen = None
        for i, route in enumerate(routes):
            route_projections = projections
            if i and base.startswith(URL_PREFIX) and len(points) == 2:
                # Valhalla supplies top-level waypoints only for the primary
                # route. An alternate may use a different nearby carriageway.
                alternate_shape = _route_shape(route["geometry"])
                if alternate_shape is None:
                    continue
                route_projections = [alternate_shape[0], alternate_shape[-1]]
                if any(distance_between(fix, snap) > radius
                       for fix, snap, radius in zip(fixes, route_projections, radiuses)):
                    continue
            shape = _accepted_context_shape(
                route, route_projections, intervals, direct_distance, max_distance=max_distance, stops=stops,
                confirmed_drive=confirmed_drive,
            )
            if shape is None:
                # The short context estimate retains the primary-route rule.
                if chosen is None and not confirmed_drive:
                    return None
                continue
            if chosen is None:
                chosen = (shape, round(route["distance"]), CONTEXT_ROUTE_SCORE)
            elif shape != chosen[0]:
                # Different plausible paths receive the same support from
                # these fixes. OSRM's ordering alone cannot decide which was used.
                return None
        return chosen
    except (ValhallaUnavailable, ValueError, TypeError, KeyError, IndexError):
        raise RoutingUnavailable from None
