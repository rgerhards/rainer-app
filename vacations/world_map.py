import json
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from django.apps import apps
from django.db import connection, transaction
from PIL import Image, ImageDraw

from .models import Vacation, VacationStop, VacationWorldMap


WIDTH, HEIGHT = 960, 500
PADDING = 12
RENDER_VERSION = 1
SUMMARY_FIELDS = ("revision", "trip_count", "manual_count", "track_count")
LAND_FILE = Path(__file__).with_name("natural-earth-110m-land.json")


def _track_points(owner, periods, manual):
    from tracks.models import TrackVacationAssignment
    from tracks.vacation_links import track_dates

    dated_periods = [
        (trip_id, start, end or start) for trip_id, (start, end) in periods.items() if start
    ]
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
            if track_start is None:
                continue
            start, end = track_dates(track_start, track_end)
            matches = [(key, first, last) for key, first, last in dated_periods if first <= end and last >= start]
            if len(matches) != 1:
                continue
            key, first, last = matches[0]
            if key != trip_id or not (first <= start and end <= last):
                continue
        if len(route_fields) == 1:
            route = route[0]
        points[trip_id].update(tuple(point) for point in (route[0], route[-1]))
    return points


def _map_data(owner):
    trips = Vacation.objects.filter(
        source__owner=owner, status__in=(Vacation.Status.PENDING, Vacation.Status.CONFIRMED),
    )
    periods = {pk: (start, end) for pk, start, end in trips.order_by().values_list("pk", "start_date", "end_date")}
    manual = defaultdict(set)
    stops = VacationStop.objects.filter(vacation__in=trips).order_by()
    for trip_id, lat, lon in stops.values_list("vacation_id", "latitude", "longitude"):
        manual[trip_id].add((float(lat), float(lon)))
    track = _track_points(owner, periods, manual) if periods and apps.is_installed("tracks") else {}
    return (
        len(periods), len(manual), len(track),
        sorted({point for points in manual.values() for point in points}),
        sorted({point for points in track.values() for point in points}),
    )


def _project(lat, lon):
    return (
        round(PADDING + (lon + 180) * (WIDTH - 2 * PADDING) / 360),
        round(PADDING + (90 - lat) * (HEIGHT - 2 * PADDING) / 180),
    )


@lru_cache(maxsize=1)
def _base_map():
    water, grid, land, shore = "#eaf3f6", "#d9e8ed", "#d1dfd3", "#9eb6ab"
    image = Image.new("RGB", (WIDTH, HEIGHT), water)
    draw = ImageDraw.Draw(image)
    # Meridians and parallels at 30-degree intervals.
    for lon in range(-150, 151, 30):
        draw.line([_project(-90, lon), _project(90, lon)], fill=grid)
    for lat in range(-60, 61, 30):
        draw.line([_project(lat, -180), _project(lat, 180)], fill=grid)
    for outer, *holes in json.loads(LAND_FILE.read_text(encoding="utf-8")):
        draw.polygon([_project(lat, lon) for lon, lat in outer], fill=land, outline=shore)
        for hole in holes:
            draw.polygon([_project(lat, lon) for lon, lat in hole], fill=water, outline=shore)
    return image


def _render(manual, track):
    image = _base_map().copy()
    draw = ImageDraw.Draw(image)
    for points, color in ((track, "#145c72"), (manual, "#943d22")):
        # Combine neighboring track endpoints at the scale of this overview.
        cells = {}
        for lat, lon in points:
            x, y = _project(lat, lon)
            cells.setdefault((x // 10, y // 10), (x, y))
        for x, y in cells.values():
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color, outline="white", width=2)
    output = BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()


def _revision(data):
    return sha256(json.dumps((RENDER_VERSION, data), separators=(",", ":")).encode()).hexdigest()


def map_for_owner(owner):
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
            current.trip_count, current.manual_count, current.track_count, manual, track = data
            current.image = _render(manual, track) if current.trip_count else b""
            current.revision = revision
            current.save(update_fields=[*SUMMARY_FIELDS, "image"])
    return current
