from datetime import timedelta

from django.apps import apps
from django.conf import settings
from django.db import connection
from django.db.models import Exists, F, OuterRef, Prefetch, Q
from django.urls import reverse


TRACK_PLACE_RADIUS_M = 20_000
TIMELINE_RECORDS_PER_KIND = 40
TIMELINE_POINTS_PER_RECORD = 160
JOURNEY_FLIGHT_POINT_LIMIT = 50000
# A Google visit this long away from home marks arrival at (or departure from) the destination.
MIN_STAY = timedelta(hours=4)


def near_home(point):
    from tracks.gpx import distance_between

    home = settings.VACATION_HOME
    return distance_between(home["point"], point) <= home["radius_m"]


def linked_tracks(vacation, owner):
    if not apps.is_installed("tracks"):
        return []
    return vacation.track_assignments.filter(track__owner=owner).select_related("track").only(
        "automatic", "track__title", "track__started_at",
    ).order_by(F("track__started_at").desc(nulls_last=True), "-track_id")


def track_places(vacation, owner):
    """Group recorded track endpoints around the first real GPS point in each area."""
    if not apps.is_installed("tracks"):
        return []

    from tracks.gpx import distance_between

    # Use the exact endpoints, including for tracks without a stored route sample.
    endpoints_in_sql = connection.vendor == "postgresql"
    geometry = ("track__segments__0__0", "track__segments__-1__-1") if endpoints_in_sql else ("track__segments",)
    assignments = vacation.track_assignments.filter(track__owner=owner, track__valid_point_count__gt=0)
    rows = assignments.order_by(F("track__started_at").asc(nulls_last=True), "track_id").values_list(
        "track_id", "automatic", "track__title", "track__quality_issues", *geometry,
    )
    places = []
    for track_id, automatic, title, quality, *route in rows.iterator(chunk_size=20):
        if endpoints_in_sql:
            start, end = route
            if start is None or end is None:
                continue
        else:
            segments = route[0]
            if not segments:
                continue
            start, end = segments[0][0], segments[-1][-1]
        for endpoint, point in (("Start", start), ("Ende", end)):
            if near_home(point):
                continue
            closest = min(places, key=lambda place: distance_between(place["point"], point), default=None)
            if closest is None or distance_between(closest["point"], point) > TRACK_PLACE_RADIUS_M:
                label = f"Track-Umgebung {len(places) + 1}"
                closest = {"point": point, "label": label, "sources": {}}
                places.append(closest)
            source = closest["sources"].setdefault(track_id, {
                "title": title or "Track ohne Titel",
                "automatic": automatic,
                "quality": bool(quality),
                "endpoints": [],
            })
            source["endpoints"].append(endpoint)
    return places


def _stay_window(records):
    """Return when the first long stay away from home began and the last one ended."""
    from timeline.models import TimelinePoint

    visits = records.alias(duration=F("ended_at") - F("started_at")).filter(kind="visit", duration__gte=MIN_STAY)
    rows = TimelinePoint.objects.filter(record__in=visits, ordinal=0).values_list(
        "record__started_at", "record__ended_at", "latitude", "longitude",
    )
    stays = [
        (began, ended) for began, ended, latitude, longitude in rows.iterator()
        if not near_home((latitude, longitude))
    ]
    if not stays:
        return None
    return min(began for began, _ in stays), max(ended for _, ended in stays)


def _during_stay(points, window):
    if window is None:
        return points
    arrival, departure = window
    return [
        point for point in points
        if point.observed_at is None or arrival <= point.observed_at <= departure
    ]


def _journey_points(record, points, window):
    arrival, departure = window
    if ((record.ended_at and record.ended_at <= arrival)
            or (record.started_at and record.started_at >= departure)):
        return points
    # Keep one shared endpoint at each cut without bridging the stay.
    outside = {i for i, p in enumerate(points)
               if p.observed_at and not arrival <= p.observed_at <= departure}
    return [p for i, p in enumerate(points) if i in outside or (
        record.kind == "timelinePath" and p.observed_at and
        (i - 1 in outside or i + 1 in outside)
    )]


def timeline_places(vacation, owner, *, journey=False):
    """Return destination records or the complementary travel legs."""
    if not (vacation.start_date and vacation.end_date and apps.is_installed("timeline")):
        return [], False, False, False, False

    from timeline.forms import KIND_LABELS
    from timeline.maps import map_segments
    from timeline.models import TimelinePoint
    from timeline.queries import MAP_KINDS, locations_for_period

    points = TimelinePoint.objects.order_by("ordinal")
    records = locations_for_period(owner, vacation.start_date, vacation.end_date)
    window = _stay_window(records)
    records = records.filter(Exists(points.filter(record=OuterRef("pk"))))
    if window is not None:
        arrival, departure = window
        if journey:
            records = records.exclude(started_at__gte=arrival, ended_at__lte=departure,
                                      started_at__lt=departure, ended_at__gt=arrival)
        else:
            records = records.filter(
                Q(ended_at__isnull=True) | Q(ended_at__gt=arrival),
                Q(started_at__isnull=True) | Q(started_at__lt=departure),
            )
    # Keep the query and browser payload bounded before loading any coordinates.
    bounded_points = Prefetch("points", queryset=points[:TIMELINE_POINTS_PER_RECORD + 1], to_attr="map_points")
    bounded_records = records.only(
        "kind", "local_start", "local_end", "started_at", "ended_at",
    ).prefetch_related(None).prefetch_related(bounded_points)
    hidden = window is not None
    entries = []
    limited = False
    paths = records.exclude(kind="visit")
    boundary_paths = paths.exclude(
        local_start__gte=vacation.start_date, local_end__lte=vacation.end_date,
    ).exists()
    for kind in MAP_KINDS:
        selected = bounded_records.filter(kind=kind)
        if kind != "visit":
            selected = selected.filter(local_start__gte=vacation.start_date, local_end__lte=vacation.end_date)
        batch = list(selected[:TIMELINE_RECORDS_PER_KIND + 1])
        limited |= len(batch) > TIMELINE_RECORDS_PER_KIND
        for record in batch[:TIMELINE_RECORDS_PER_KIND]:
            if not record.map_points:
                continue
            limited |= len(record.map_points) > TIMELINE_POINTS_PER_RECORD
            # Without a recognizable stay, at least leave out what was recorded around home.
            shown = record.map_points[:TIMELINE_POINTS_PER_RECORD]
            if window is None:
                home = any(near_home((p.latitude, p.longitude)) for p in shown)
                hidden |= home
                if home != journey:
                    continue
            elif journey:
                shown = _journey_points(record, shown, window)
            else:
                shown = _during_stay(shown, window)
            if not shown:
                continue
            entries.append({
                "kind": record.kind,
                "label": KIND_LABELS[record.kind],
                "start": record.local_start,
                "end": record.local_end,
                "segments": map_segments(record.kind, shown),
                "url": reverse("timeline:detail", args=[record.pk]),
            })
    entries.sort(key=lambda entry: entry["start"])
    return entries, limited, boundary_paths, window is not None, hidden


def journey_flights(vacation, owner):
    from timeline.flight_geometry import split_samples

    flights = vacation.flights.filter(owner=owner).only(
        "vacation_id", "number", "origin", "destination", "day", "started_at", "ended_at", "samples",
    ).order_by("started_at", "pk")
    result = []
    pair = []
    remaining = JOURNEY_FLIGHT_POINT_LIMIT
    for flight in flights.iterator(chunk_size=1):
        remaining -= len(flight.samples)
        if remaining < 0:
            return result, True
        if len(pair) < 2:
            pair.append((
                flight.origin.strip().upper(), flight.destination.strip().upper(), flight.started_at, flight.ended_at,
            ))
        parts = [[p[1:3] for p in part] for part in split_samples(flight.samples)]
        result.append({
            "label": f"{flight.number} · {flight.origin} → {flight.destination}",
            "url": reverse("timeline:overview") + f"?tag={flight.day.isoformat()}#flight-archive",
            "segments": parts,
            "gaps": [[a[-1], b[0]] for a, b in zip(parts, parts[1:])],
            "direction": "",
        })
    if len(result) == 2:
        origin, destination, _, outbound_end = pair[0]
        return_origin, return_destination, return_start, _ = pair[1]
        if (
            origin and destination and origin != destination
            and (return_origin, return_destination) == (destination, origin)
            and outbound_end <= return_start
        ):
            result[0]["direction"] = "outbound"
            result[1]["direction"] = "return"
    return result, False
