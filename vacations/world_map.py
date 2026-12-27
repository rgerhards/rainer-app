import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from math import cos, radians
from pathlib import Path

from django.db import connection, transaction
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageDraw
from core.modules import module_active

from .bases import accommodation_bases
from .models import Stay, Vacation, VacationStop, VacationWorldMap


WIDTH, HEIGHT = 960, 500
PADDING = 12
RENDER_VERSION = 3
# Cropped views: margin around the places, and the smallest width shown so a
# single place still has recognizable surroundings (the 110m land data is coarse).
MARGIN_SHARE, MIN_MARGIN, MIN_WIDTH = 0.15, 2.0, 30.0
SUMMARY_FIELDS = ("revision", "trip_count", "manual_count", "track_count")
LAND_FILE = Path(__file__).with_name("natural-earth-110m-land.json")


def _track_points(owner, periods, manual):
    from tracks.models import TrackVacationAssignment
    from tracks.vacation_links import track_dates

    dated_periods = [(start, end or start) for start, end in periods.values() if start]
    starts = sorted(start for start, _ in dated_periods)
    ends = sorted(end for _, end in dated_periods)
    # PostgreSQL supports negative JSON array indexes. Read just the endpoints
    # even when checking the revision of an already cached map.
    route_fields = (
        ("track__route_sample__0", "track__route_sample__-1")
        if connection.vendor == "postgresql" else ("track__route_sample",)
    )
    rows = TrackVacationAssignment.objects.filter(
        track__owner=owner, vacation_id__in=periods, track__valid_point_count__gt=0,
    ).exclude(vacation_id__in=manual).exclude(track__route_sample=[]).order_by().values_list(
        "vacation_id", "automatic", "track__started_at", "track__ended_at", *route_fields,
    )
    points = defaultdict(set)
    for trip_id, automatic, track_start, track_end, *route in rows.iterator():
        if automatic:
            first, last = periods[trip_id]
            if track_start is None or first is None:
                continue
            start, end = track_dates(track_start, track_end)
            # Count trips that start by the track's last day, excluding trips that already ended.
            matches = bisect_right(starts, end) - bisect_left(ends, start)
            if matches != 1 or not (first <= start and end <= (last or first)):
                continue
        if len(route_fields) == 1:
            route = route[0]
        points[trip_id].update(tuple(point) for point in (route[0], route[-1]))
    return points


def _map_locations(owner):
    today = timezone.localdate()
    trips = Vacation.objects.filter(
        source__owner=owner, status__in=(Vacation.Status.PENDING, Vacation.Status.CONFIRMED),
    ).exclude(start_date__gt=today).exclude(start_date__isnull=True, year__gt=today.year)
    details = {
        pk: (start, end, destination, year)
        for pk, start, end, destination, year in trips.order_by().values_list(
            "pk", "start_date", "end_date", "destination", "year",
        )
    }
    periods = {pk: (start, end) for pk, (start, end, _, _) in details.items()}
    manual = defaultdict(set)
    stops = VacationStop.objects.filter(vacation__in=trips).order_by()
    for trip_id, lat, lon in stops.values_list("vacation_id", "latitude", "longitude"):
        manual[trip_id].add((float(lat), float(lon)))
    stays = Stay.objects.filter(
        vacation__in=trips, accommodation__owner=owner,
    ).exclude(vacation_id__in=manual).select_related("accommodation").only(
        "vacation_id", "accommodation__latitude", "accommodation__longitude",
    )
    bases = {
        pk: {(float(base.latitude), float(base.longitude))}
        for pk, base in accommodation_bases(stays.iterator()).items()
    }
    located = manual.keys() | bases.keys()
    track = _track_points(owner, periods, located) if periods and module_active(owner, "tracks") else {}
    return details, manual, bases, track


def _snapshot_data(details, manual, bases, track):
    coordinates = [
        sorted({point for points in locations.values() for point in points})
        for locations in (manual, bases, track)
    ]
    return len(details), len(manual) + len(bases), len(track), *coordinates


def _map_data(owner):
    return _snapshot_data(*_map_locations(owner))


def overview_map(owner):
    details, manual, bases, track = _map_locations(owner)
    places = []
    for kind, locations in (("manual", manual), ("base", bases), ("track", track)):
        for pk, points in sorted(locations.items()):
            start, _, destination, year = details[pk]
            url = reverse("vacations:detail", args=[pk])
            places.extend({
                "id": pk, "title": destination or "Reise ohne Titel", "year": year or (start.year if start else None),
                "lat": lat, "lon": lon, "url": url, "kind": kind,
            } for lat, lon in sorted(points))
    return map_for_owner(owner, data=_snapshot_data(details, manual, bases, track)), places


class _View:
    """Equirectangular view onto a section of the world, filling WIDTH x HEIGHT."""

    def __init__(self, west, north, width, height, k=1.0, padding=0):
        self.west, self.north, self.width, self.height, self.k = west, north, width, height, k
        self.padding = padding
        self.scale_x = (WIDTH - 2 * padding) / width
        self.scale_y = (HEIGHT - 2 * padding) / height

    def project(self, lat, lon):
        return (
            round(self.padding + (lon * self.k - self.west) * self.scale_x),
            round(self.padding + (self.north - lat) * self.scale_y),
        )

    def lon_range(self):
        return self.west / self.k, (self.west + self.width) / self.k

    def lat_range(self):
        return self.north - self.height, self.north


WORLD = _View(-180, 90, 360, 180, padding=PADDING)


def _view(points):
    """Smallest view, at the image's aspect ratio, that shows all places with a margin."""
    if not points:
        return WORLD
    lats = [lat for lat, _ in points]
    lons = [lon for _, lon in points]
    # Shrink longitudes by the cosine of the middle latitude so shapes keep their proportions.
    k = cos(radians(max(-60.0, min(60.0, (min(lats) + max(lats)) / 2))))
    west, east = min(lons) * k, max(lons) * k
    south, north = min(lats), max(lats)
    margin = max(MARGIN_SHARE * max(east - west, north - south), MIN_MARGIN)
    width = max(east - west + 2 * margin, MIN_WIDTH)
    height = north - south + 2 * margin
    aspect = WIDTH / HEIGHT
    width, height = max(width, height * aspect), max(height, width / aspect)
    if width >= 360 * k or height >= 180:
        return WORLD
    center_x = min(max((west + east) / 2, -180 * k + width / 2), 180 * k - width / 2)
    center_y = min(max((south + north) / 2, -90 + height / 2), 90 - height / 2)
    return _View(center_x - width / 2, center_y + height / 2, width, height, k=k)


def _grid_step(view):
    span = view.width / view.k
    return next(step for step in (30, 10, 5) if span / step >= 3 or step == 5)


def _base_map(view):
    water, grid, land, shore = "#eaf3f6", "#d9e8ed", "#d1dfd3", "#9eb6ab"
    image = Image.new("RGB", (WIDTH, HEIGHT), water)
    draw = ImageDraw.Draw(image)
    step = _grid_step(view)
    for lon in range(-180 + step, 180, step):
        draw.line([view.project(-90, lon), view.project(90, lon)], fill=grid)
    for lat in range(-90 + step, 90, step):
        draw.line([view.project(lat, -180), view.project(lat, 180)], fill=grid)
    for outer, *holes in _land():
        draw.polygon([view.project(lat, lon) for lon, lat in outer], fill=land, outline=shore)
        for hole in holes:
            draw.polygon([view.project(lat, lon) for lon, lat in hole], fill=water, outline=shore)
    return image


@lru_cache(maxsize=1)
def _land():
    return json.loads(LAND_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def land_outline():
    return "".join(
        "M" + "L".join(f"{180 + lon:.2f},{90 - lat:.2f}" for lon, lat in ring) + "Z"
        for polygon in _land() for ring in polygon
    )


def _render(manual, track, bases=()):
    view = _view([*manual, *track, *bases])
    image = _base_map(view)
    draw = ImageDraw.Draw(image)
    for points, color in ((track, "#145c72"), (manual, "#943d22")):
        # Combine neighboring track endpoints at the scale of this overview.
        cells = {}
        for lat, lon in points:
            x, y = view.project(lat, lon)
            cells.setdefault((x // 10, y // 10), (x, y))
        for x, y in cells.values():
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color, outline="white", width=2)
    for lat, lon in bases:
        x, y = view.project(lat, lon)
        draw.rectangle((x - 4, y - 4, x + 4, y + 4), fill="#59377c", outline="white", width=1)
    output = BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()


def _revision(data):
    return sha256(json.dumps((RENDER_VERSION, data), separators=(",", ":")).encode()).hexdigest()


def map_for_owner(owner, *, data=None):
    if data is None:
        data = _map_data(owner)
    revision = _revision(data)
    current = VacationWorldMap.objects.filter(owner=owner).only(*SUMMARY_FIELDS).first()
    if current is None and not data[0]:
        return None
    if current is not None and current.revision == revision:
        return current

    with transaction.atomic():
        # Recheck under the row lock so concurrent requests cannot publish stale results.
        current, _ = VacationWorldMap.objects.select_for_update().get_or_create(owner=owner)
        data = _map_data(owner)
        revision = _revision(data)
        if revision != current.revision:
            current.trip_count, current.manual_count, current.track_count, manual, bases, track = data
            current.image = _render(manual, track, bases) if current.trip_count else b""
            current.revision = revision
            current.save(update_fields=[*SUMMARY_FIELDS, "image"])
    return current
