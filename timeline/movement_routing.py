"""Approximate road shapes via the explicitly configured, private OSRM service."""
import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between


MAX_REPLY_BYTES = 1_000_000
MAX_GEOMETRY_POINTS = 2_000
STRONG_MATCH_CONFIDENCE = 0.65
MIN_MATCH_CONFIDENCE = 0.10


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


def _accepted_match(payload, points, direct_distance):
    matchings = payload["matchings"]
    traces = payload["tracepoints"]
    if len(matchings) != 1 or len(traces) != len(points):
        return None
    match = matchings[0]
    confidence = match["confidence"]
    if not MIN_MATCH_CONFIDENCE <= confidence <= 1:
        return None
    if any(trace is None or trace["matchings_index"] != 0 for trace in traces):
        return None
    if sum(trace.get("alternatives_count", 0) > 0 for trace in traces) > 1:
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
    for point, trace in zip(points, traces):
        snap_limit = max(8, point.accuracy) if uncertain else max(18, point.accuracy * 2)
        snapped = _coordinate(trace["location"])
        if distance_between((point.latitude, point.longitude), snapped) > snap_limit:
            return None
    seconds = (points[-1].recorded_at - points[0].recorded_at).total_seconds()
    if not 0 < distance <= min(direct_distance * 1.65 + 150, seconds * 83.4):
        return None
    if not 0 <= match["duration"] <= seconds * 1.35 + 60:
        return None
    geometry = match["geometry"]
    coords = geometry["coordinates"]
    if geometry["type"] != "LineString" or not 2 <= len(coords) <= MAX_GEOMETRY_POINTS:
        return None
    return [_coordinate(coord) for coord in coords], round(distance), confidence


@sensitive_variables()
def road_match(base, points, direct_distance):
    server = urlsplit(base)
    if server.scheme not in {"http", "https"} or not server.hostname or (
        server.query or server.fragment or server.username is not None
    ):
        raise RoutingUnavailable
    positions = ";".join(f"{p.longitude:.6f},{p.latitude:.6f}" for p in points)
    options = urlencode({
        "geometries": "geojson",
        "overview": "simplified",
        "gaps": "ignore",
        "tidy": "false",
        "timestamps": ";".join(str(math.floor(p.recorded_at.timestamp())) for p in points),
        "radiuses": ";".join(f"{max(3, p.accuracy):.1f}" for p in points),
    })
    opener = build_opener(ProxyHandler({}), _NoRedirect)
    try:
        # Keep coordinates between Django and the configured server. Do not follow redirects
        # or use the system proxy. No raw request URL is written to app logs.
        with opener.open(f"{base.rstrip('/')}/match/v1/driving/{positions}?{options}", timeout=3) as response:
            payload = json.loads(response.read(MAX_REPLY_BYTES + 1))
    except HTTPError as exc:
        # OSRM returns HTTP 400 for an input it cannot match. A failed
        # deployment or a bad service endpoint should be retried.
        if exc.code != 400:
            raise RoutingUnavailable from None
        try:
            payload = json.loads(exc.read(MAX_REPLY_BYTES))
        except (ValueError, OSError):
            raise RoutingUnavailable from None
        finally:
            exc.close()
    except (ValueError, OSError, URLError):
        raise RoutingUnavailable from None
    try:
        if payload["code"] in {"NoMatch", "NoSegment"}:
            return None
        if payload["code"] != "Ok":
            raise RoutingUnavailable
        return _accepted_match(payload, points, direct_distance)
    except (ValueError, TypeError, KeyError, IndexError):
        raise RoutingUnavailable from None
