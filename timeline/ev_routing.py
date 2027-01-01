"""Private route planning with road distances rather than circles around the car."""

from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timezone
from itertools import pairwise
import json
from math import cos, floor, hypot, isfinite, radians
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler

from django.conf import settings
from django.db.models import Avg, Max, Min
from django.views.decorators.debug import sensitive_variables

from core.valhalla import ValhallaUnavailable
from .ev_models import ChargingSite


# These bounds also cap the work triggered by a single request.
CORRIDOR_M = 1500
MAX_SITES = 8000
MAX_STOPS = 4500
MAX_ROUTE_POINTS = 100_000
MAX_PLAN_BYTES = 6_000_000
MAX_DETOUR_M = 8000
MAX_DETOUR_S = 15 * 60


class PlanningError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def resolve(value):
    """No third-party address search. Place names resolve to an approximate centre."""
    parts = value.split(",")
    if len(parts) == 2:
        try:
            lat, lon = map(float, parts)
        except ValueError:
            pass
        else:
            if 35 <= lat <= 72 and -25 <= lon <= 45:
                return lat, lon
            raise PlanningError("Bitte Koordinaten innerhalb Europas eintragen.")
    sites = ChargingSite.objects.filter(postcode=value) if value.isdigit() else ChargingSite.objects.filter(city__iexact=value)
    area = sites.aggregate(lat=Avg("latitude"), lon=Avg("longitude"),
                           north=Max("latitude"), south=Min("latitude"),
                           west=Min("longitude"), east=Max("longitude"))
    if area["lat"] is None:
        raise PlanningError("Ort im Laderegister nicht gefunden. Bitte PLZ eingeben oder den Punkt auf der Karte wählen.")
    if area["north"] - area["south"] > .5 or area["east"] - area["west"] > .8:
        raise PlanningError("Mehrdeutiger Ort. Bitte PLZ angeben oder einen Punkt auf der Karte setzen.")
    return area["lat"], area["lon"]


@sensitive_variables()
def request_osrm(method, locations, options, timeout, *, root=None):
    root = settings.OSRM_URL if root is None else root
    if not root or urlsplit(root).scheme not in {"http", "https"}:
        raise PlanningError("Der lokale Routenplaner ist noch nicht eingerichtet.")
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in locations)
    url = f"{root}/{method}/v1/driving/{coords}?{options}&generate_hints=false"
    # The configured local service is the only recipient of route coordinates.
    with build_opener(ProxyHandler({}), NoRedirect()).open(url, timeout=timeout) as response:
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise PlanningError("Die Route ist zu lang. Bitte in Etappen aufteilen.")
    answer = json.loads(raw)
    if answer.get("code") != "Ok":
        raise PlanningError("Keine befahrbare Route für diese Auswahl gefunden.")
    return answer


def meters(a, b):
    return hypot((a[0] - b[0]) * 111195,
                 (a[1] - b[1]) * 111195 * cos(radians((a[0] + b[0]) / 2)))


def along_route(route, length):
    along = [0.0]
    for a, b in pairwise(route):
        along.append(along[-1] + meters(a, b))
    if along[-1] < 100:
        raise PlanningError("Bitte weiter voneinander entfernte Punkte wählen.")
    return [v * length / along[-1] for v in along]


class Corridor:
    """Grid of route segments for fast nearest-leg projection, in local metres."""

    def __init__(self, route, along):
        self.xscale = 111195 * cos(radians(sum(p[0] for p in route) / len(route)))
        self.cells = defaultdict(list)
        self.along = along
        for index, (a, b) in enumerate(pairwise(route)):
            ax, ay = self.xy(*a)
            bx, by = self.xy(*b)
            dx, dy = bx - ax, by - ay
            norm = dx * dx + dy * dy
            if norm == 0:
                continue
            segment = (index, ax, ay, dx, dy, norm)
            for x in range(floor(min(ax, bx) / CORRIDOR_M), floor(max(ax, bx) / CORRIDOR_M) + 1):
                for y in range(floor(min(ay, by) / CORRIDOR_M), floor(max(ay, by) / CORRIDOR_M) + 1):
                    self.cells[x, y].append(segment)

    def xy(self, lat, lon):
        return lon * self.xscale, lat * 111195

    def project(self, lat, lon):
        x, y = self.xy(lat, lon)
        i, j = floor(x / CORRIDOR_M), floor(y / CORRIDOR_M)
        best = CORRIDOR_M ** 2
        at = None
        for u in range(i - 1, i + 2):
            for v in range(j - 1, j + 2):
                for n, ax, ay, dx, dy, norm in self.cells.get((u, v), ()):
                    t = min(1., max(0., ((x-ax)*dx + (y-ay)*dy) / norm))
                    distance = (x - ax - t*dx)**2 + (y - ay - t*dy)**2
                    if distance < best:
                        best = distance
                        at = self.along[n] + t * (self.along[n+1] - self.along[n])
        return at


def candidates(route, along):
    corridor = Corridor(route, along)
    lats, lons = zip(*route)
    nearby = ChargingSite.objects.filter(
        latitude__range=(min(lats) - .02, max(lats) + .02),
        longitude__range=(min(lons) - .035, max(lons) + .035),
    ).order_by("source_id")
    grouped = defaultdict(list)
    result = []
    for site in nearby.iterator(chunk_size=1000):
        at = corridor.project(site.latitude, site.longitude)
        if at is None or not 0 < at < along[-1]:
            continue
        key = (site.operator, site.postcode, site.city, site.street)
        # Keep distinct locations separate even if an operator reused the address.
        parking = next((stop for stop in grouped[key] if
                        meters((site.latitude, site.longitude), (stop["lat"], stop["lon"])) <= 45), None)
        if parking is None:
            parking = {
                "operator": site.operator, "lat": site.latitude, "lon": site.longitude,
                "name": ", ".join(filter(None, (site.street, site.city))),
                "at_m": round(at), "points": [],
            }
            grouped[key].append(parking)
            result.append(parking)
            if len(result) > MAX_SITES:
                raise PlanningError("Zu viele Ladeorte entlang der Route. Bitte eine kürzere Etappe wählen.")
        parking["points"].extend(site.points)
    return sorted(result, key=lambda x: x["at_m"])


def reachable(route, along, stops, deadline, *, router=None):
    router = router or request_osrm
    # Compare travel via each station with the direct journey between two
    # route anchors. A station across a divided motorway may be kilometres away.
    groups = defaultdict(list)
    for stop in stops:
        band = stop["at_m"] // 10_000
        before = bisect_left(along, max(0, band * 10_000 - 3000))
        after = bisect_left(along, min(along[-1], (band + 1) * 10_000 + 3000))
        groups[before, after].append(stop)
    for (before, after), group in groups.items():
        for offset in range(0, len(group), 72):
            batch = group[offset:offset+72]
            locations = [route[before], route[after], *((s["lat"], s["lon"]) for s in batch)]
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise PlanningError("Die Berechnung dauert zu lange. Bitte eine kürzere Etappe wählen.")
            table = router("table", locations, "annotations=distance,duration", min(3, remaining))
            dist, times = table["distances"], table["durations"]
            for i, stop in enumerate(batch, 2):
                if table["sources"][i]["distance"] > 120:
                    continue
                parts = (dist[0][i], dist[i][1], dist[0][1], times[0][i], times[i][1], times[0][1])
                if any(x is None or not isfinite(x) or x < 0 for x in parts):
                    continue
                extra_m = max(0, round(dist[0][i] + dist[i][1] - dist[0][1]))
                extra_s = max(0, round(times[0][i] + times[i][1] - times[0][1]))
                if extra_m > MAX_DETOUR_M or extra_s > MAX_DETOUR_S:
                    continue
                stop.update(
                    access_m=max(0, round(dist[0][i] + along[before] - stop["at_m"])),
                    detour_m=extra_m, detour_s=extra_s, count=len(stop["points"]),
                    max_kw=max(p["kw"] for p in stop["points"]),
                )
                yield stop


@sensitive_variables()
def plan(start, end, *, via=None, provider=None):
    deadline = monotonic() + 18
    selected = provider or settings.EV_ROUTER
    try:
        return _plan(start, end, via, selected, deadline)
    except ValhallaUnavailable:
        # Restart the entire main plan. Never mix one engine's anchors with
        # another engine's station matrix or change an existing plan's router.
        if provider is None and selected == "valhalla" and settings.OSRM_URL:
            return _plan(start, end, via, "osrm", deadline)
        raise PlanningError("Der lokale Routendienst ist nicht verfügbar.") from None


@sensitive_variables()
def _plan(start, end, via, provider, deadline):
    if provider == "valhalla":
        from .ev_valhalla import request as router
    elif provider == "osrm":
        router = request_osrm
    else:
        raise PlanningError("Unbekannter Routendienst.")
    stamp = ChargingSite.objects.values_list("data_date", flat=True).first()
    if stamp is None:
        raise PlanningError("Das Ladesäulenregister wurde noch nicht importiert.")
    try:
        locations = [resolve(start), resolve(end)]
        if via is not None:
            waypoint = resolve(via)
            if any(meters(waypoint, endpoint) < 100 for endpoint in locations):
                raise PlanningError("Bitte einen Zwischenort mit Abstand zu Start und Ziel wählen.")
            locations.insert(1, waypoint)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise PlanningError("Die Berechnung dauert zu lange. Bitte eine kürzere Etappe wählen.")
        data = router("route", locations, "overview=full&geometries=geojson&steps=false", min(5, remaining))
        if any(w["distance"] > 1500 for w in data["waypoints"]):
            raise PlanningError("Einer der gewählten Punkte liegt außerhalb des verfügbaren Straßennetzes.")
        best = data["routes"][0]
        route = [[lat, lon] for lon, lat in best["geometry"]["coordinates"]]
        if len(route) > MAX_ROUTE_POINTS or best["distance"] > 1_500_000:
            raise PlanningError("Bitte eine kürzere Etappe wählen.")
        if len(route) < 2 or not all(30 <= lat <= 75 and -30 <= lon <= 50 for lat, lon in route):
            raise PlanningError("Keine passende Route ermittelt.")
        along = along_route(route, best["distance"])
        stops = list(reachable(route, along, candidates(route, along), deadline, router=router))
        result = {
            "version": 1, "router": provider, "created_at": datetime.now(timezone.utc).isoformat(),
            "name": f"{start} → {end}", "start": start, "end": end, "data_date": stamp.isoformat(),
            "distance_m": round(best["distance"]), "duration_s": round(best["duration"]),
            "route": route, "stops": stops,
        }
        if via is not None:
            result.update(name=f"{start} → {via} → {end}", via=via)
        if len(stops) > MAX_STOPS or len(json.dumps(result, allow_nan=False)) > MAX_PLAN_BYTES:
            raise PlanningError("Zu viele Ladeorte für den Fahrtmodus. Bitte eine kürzere Etappe wählen.")
        return result
    except HTTPError as exc:
        if exc.code == 400:
            raise PlanningError("Keine befahrbare Verbindung im vorhandenen Straßennetz gefunden.") from None
        raise PlanningError("Der lokale Routendienst ist nicht verfügbar.") from None
    except (OSError, ValueError, IndexError, KeyError, TypeError, AttributeError, OverflowError):
        raise PlanningError("Der lokale Routendienst ist nicht erreichbar oder liefert unvollständige Daten.") from None
