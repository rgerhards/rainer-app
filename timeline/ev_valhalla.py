"""Private Valhalla adapter for EV itineraries and station access costs."""

from math import isfinite
from time import monotonic

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from core.valhalla import ValhallaUnavailable, decode_shape, request_valhalla
from .ev_routing import MAX_ROUTE_POINTS, PlanningError, meters


STATION_SNAP_M = 120
PLAN_SNAP_M = 1500
MAX_VIA_RETRIES = 12


def _locations(points):
    return [{"lat": lat, "lon": lon} for lat, lon in points]


def _number(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError
    return value


def _cost(km, seconds):
    distance = 1000 * _number(km)
    duration = _number(seconds)
    if not 0 <= distance <= 1_500_000 or duration < 0 or (distance > 30 and duration == 0):
        raise ValueError
    return {"distance": distance, "duration": duration}


@sensitive_variables()
def _query(action, payload, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise PlanningError("Die Berechnung dauert zu lange. Bitte eine kürzere Etappe wählen.")
    return request_valhalla(
        settings.VALHALLA_URL, action, {"units": "kilometers", **payload}, timeout=remaining,
        max_bytes=8_000_000 if action == "route" else 1_000_000,
    )


@sensitive_variables()
def _route(points, limit, deadline):
    data = _query("route", {
        "locations": _locations(points),
        "directions_type": "none", "shape_format": "polyline6",
    }, deadline)
    if data is None:
        return None
    trip = data["trip"]
    legs = trip["legs"]
    if trip.get("units", "kilometers") != "kilometers" or len(legs) != len(points) - 1:
        raise ValueError
    costs, line = [], []
    snaps = [0.0] * len(points)
    for i, leg in enumerate(legs):
        summary = leg["summary"]
        costs.append(_cost(summary["length"], summary["time"]))
        path = decode_shape(leg["shape"], MAX_ROUTE_POINTS - len(line) + int(bool(line)))
        if len(path) < 2 or (line and meters(line[-1], path[0]) > 1):
            raise ValueError
        snaps[i] = max(snaps[i], meters(points[i], path[0]))
        snaps[i + 1] = meters(points[i + 1], path[-1])
        line.extend(path[1:] if line else path)
    if max(snaps) > limit:
        return None
    total = {key: sum(c[key] for c in costs) for key in ("distance", "duration")}
    if total["distance"] > 1_500_000 or not isfinite(total["duration"]):
        raise PlanningError("Bitte eine kürzere Etappe wählen.")
    return {
        "code": "Ok", "waypoints": [{"distance": d} for d in snaps],
        "routes": [{**total, "legs": costs,
                    "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in line]}}],
    }


@sensitive_variables()
def _matrix(sources, targets, deadline):
    data = _query("sources_to_targets", {
        "sources": sources, "targets": targets, "verbose": True,
    }, deadline)
    if data is None:
        return [[None] * len(targets) for _ in sources]
    rows = data["sources_to_targets"]
    if (data.get("units") != "kilometers" or len(rows) != len(sources)
            or any(len(row) != len(targets) for row in rows)):
        raise ValueError
    return rows


def _snap(cell, prefix, point):
    lat, lon = _number(cell[prefix + "_lat"]), _number(cell[prefix + "_lon"])
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError
    return meters(point, (lat, lon))


@sensitive_variables()
def _table(points, deadline):
    size = len(points)
    locations = _locations(points)
    # Only the first row and second column are consumed by reachable().
    inbound = _matrix(locations[:1], locations[1:], deadline)[0]
    outbound = _matrix(locations[2:], locations[1:2], deadline)
    distances = [[None] * size for _ in points]
    durations = [[None] * size for _ in points]
    snaps = [0.0] * size

    def put(i, j, cost):
        distances[i][j], durations[i][j] = cost["distance"], cost["duration"]

    def read(i, j, cell):
        if cell is None or any(cell.get(key) is None for key in (
            "distance", "time", "begin_lat", "begin_lon", "end_lat", "end_lon",
        )):
            return
        cost = _cost(cell["distance"], cell["time"])
        begin, end = _snap(cell, "begin", points[i]), _snap(cell, "end", points[j])
        snaps[i], snaps[j] = max(snaps[i], begin), max(snaps[j], end)
        if max(begin, end) <= STATION_SNAP_M:
            put(i, j, cost)

    read(0, 1, inbound[0])
    if distances[0][1] is None:
        direct = _route(points[:2], STATION_SNAP_M, deadline)
        if direct is None:
            # Both anchors came from the main route of this router.
            raise ValhallaUnavailable
        put(0, 1, direct["routes"][0])
    retries = 0
    for i in range(2, size):
        read(0, i, inbound[i - 1])
        read(i, 1, outbound[i - 2][0])
        if snaps[i] > STATION_SNAP_M or (distances[0][i] is not None and distances[i][1] is not None):
            continue
        # A missing matrix pair can still be routable. Keep the two
        # directions together so they refer to the same station access.
        if retries >= MAX_VIA_RETRIES:
            raise ValhallaUnavailable
        retries += 1
        via = _route([points[0], points[i], points[1]], STATION_SNAP_M, deadline)
        if via is not None:
            snaps[i] = via["waypoints"][1]["distance"]
            for (a, b), leg in zip(((0, i), (i, 1)), via["routes"][0]["legs"], strict=True):
                put(a, b, leg)
    return {"code": "Ok", "distances": distances, "durations": durations,
            "sources": [{"distance": d} for d in snaps]}


@sensitive_variables()
def request(method, locations, options, timeout):
    """Provide only the two OSRM response subsets used by EV planning."""
    if not settings.VALHALLA_URL:
        raise PlanningError("Der lokale Routenplaner ist noch nicht eingerichtet.")
    if not ((method == "route" and 2 <= len(locations) <= 3)
            or (method == "table" and 3 <= len(locations) <= 74)):
        raise PlanningError("Ungültige Anfrage an den Routenplaner.")
    if any(not (30 <= lat <= 75 and -30 <= lon <= 50) for lat, lon in locations):
        raise PlanningError("Bitte Koordinaten innerhalb Europas eintragen.")
    deadline = monotonic() + timeout
    try:
        if method == "route":
            answer = _route(locations, PLAN_SNAP_M, deadline)
            if answer is None:
                raise PlanningError("Keine befahrbare Route für diese Auswahl gefunden.")
            return answer
        return _table(locations, deadline)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        raise ValhallaUnavailable from None
