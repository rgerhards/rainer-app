"""Find overlapping walks relative to a hike's reference track."""

from collections import defaultdict
from datetime import date
from math import cos, degrees, floor, radians, sin
from zoneinfo import ZoneInfo

from django.apps import apps
from core.modules import module_active

from .gpx import EARTH_RADIUS_M, distance_between
from .groups import ADJACENT_CELLS
from .models import Track
from .route_sample_v1 import SAMPLE_COUNT


MATCH_DISTANCE_M = 300
MIN_MATCHES = 23
VIENNA = ZoneInfo("Europe/Vienna")


def _day(instant):
    return instant.astimezone(VIENNA).date() if instant is not None else None


def _cell(point):
    latitude, longitude = map(radians, point)
    horizontal = EARTH_RADIUS_M * cos(latitude)
    return tuple(
        floor(coordinate / MATCH_DISTANCE_M)
        for coordinate in (horizontal * cos(longitude), horizontal * sin(longitude),
                           EARTH_RADIUS_M * sin(latitude))
    )


def _index(reference):
    # Nearby points lie in the same or adjacent Cartesian cells, even across the antimeridian.
    cells = defaultdict(list)
    for index, point in enumerate(reference):
        x, y, z = _cell(point)
        for dx, dy, dz in ADJACENT_CELLS:
            cells[x + dx, y + dy, z + dz].append((1 << index, point))
    return cells


def _covered(point, cells, covered=0):
    for bit, reference in cells.get(_cell(point), ()):
        if not covered & bit and distance_between(point, reference) <= MATCH_DISTANCE_M:
            covered |= bit
    return covered


def _track_overlap(sample, cells):
    reference_covered = 0
    candidate_covered = 0
    for point in sample:
        matched = _covered(point, cells)
        reference_covered |= matched
        candidate_covered += bool(matched)
    return min(reference_covered.bit_count(), candidate_covered)


def _timeline_points(reference, owner_id):
    if not apps.is_installed("timeline"):
        return ()
    model = apps.get_model("timeline", "TimelinePoint")
    latitudes, longitudes = zip(*reference)
    margin = degrees(MATCH_DISTANCE_M / EARTH_RADIUS_M)
    bottom, top = min(latitudes) - margin, max(latitudes) + margin
    points = model.objects.filter(record__owner_id=owner_id, latitude__range=(bottom, top))

    # A shortest path of up to 300 m stays within these latitude bounds. The
    # smallest cosine inside the bounds gives a conservative longitude margin.
    max_latitude = max(abs(bottom), abs(top))
    if max_latitude < 90:
        longitude_margin = margin / cos(radians(max_latitude))
        left, right = min(longitudes) - longitude_margin, max(longitudes) + longitude_margin
        if -180 < left < right < 180:
            points = points.filter(longitude__range=(left, right))
    return points.values_list(
        "latitude", "longitude", "observed_at", "record__started_at", "record__local_start",
    ).iterator(chunk_size=2000)


def _score(overlap):
    return round(100 * overlap / SAMPLE_COUNT)


def suggestions(track):
    """Return possible matches in descending overlap, then descending local date."""
    reference = track.route_sample
    if len(reference) != SAMPLE_COUNT:
        return []

    cells = _index(reference)
    matches = []
    track_days = set()
    tracks = Track.objects.filter(owner_id=track.owner_id).order_by().only(
        "title", "source_id", "owner_id", "started_at", "route_sample", "distance_m",
    )
    for candidate in tracks.iterator(chunk_size=200):
        day = _day(candidate.started_at)
        if day is not None:
            track_days.add(day)
        if candidate.pk == track.pk or len(candidate.route_sample) != SAMPLE_COUNT:
            continue
        overlap = _track_overlap(candidate.route_sample, cells)
        if overlap >= MIN_MATCHES:
            matches.append({"track": candidate, "day": day, "score": _score(overlap)})

    by_day = {}
    full_coverage = (1 << SAMPLE_COUNT) - 1
    timeline = _timeline_points(reference, track.owner_id) if module_active(track.owner, "timeline") else ()
    for latitude, longitude, observed_at, started_at, local_start in timeline:
        day = _day(observed_at or started_at) or local_start
        if day is None or day in track_days:
            continue
        covered = by_day.get(day, 0)
        if covered != full_coverage:
            by_day[day] = _covered((latitude, longitude), cells, covered)
    for day, covered in by_day.items():
        overlap = covered.bit_count()
        if overlap >= MIN_MATCHES:
            matches.append({"track": None, "day": day, "score": _score(overlap)})

    return sorted(matches, key=lambda match: (
        -match["score"],
        -(match["day"] or date.min).toordinal(),
        -match["track"].pk if match["track"] else 0,
    ))
