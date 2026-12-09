from django.apps import apps
from django.db.models import Exists, F, OuterRef, Prefetch
from django.urls import reverse


TRACK_PLACE_RADIUS_M = 20_000
TIMELINE_RECORDS_PER_KIND = 40
TIMELINE_POINTS_PER_RECORD = 160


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

    assignments = vacation.track_assignments.filter(track__owner=owner, track__valid_point_count__gt=0)
    assignments = assignments.select_related("track").only(
        "automatic", "track__title", "track__segments", "track__quality_issues",
    ).order_by(F("track__started_at").asc(nulls_last=True), "track_id")
    places = []
    for assignment in assignments.iterator(chunk_size=20):
        track = assignment.track
        if not track.segments:
            continue
        start, end = track.segments[0][0], track.segments[-1][-1]
        for endpoint, point in (("Start", start), ("Ende", end)):
            closest = min(places, key=lambda place: distance_between(place["point"], point), default=None)
            if closest is None or distance_between(closest["point"], point) > TRACK_PLACE_RADIUS_M:
                title = f"Track-Umgebung {len(places) + 1}"
                closest = {"point": point, "label": title, "sources": {}}
                places.append(closest)
            source = closest["sources"].setdefault(track.pk, {
                "title": track.title or "Track ohne Titel",
                "automatic": assignment.automatic,
                "quality": bool(track.quality_issues),
                "endpoints": [],
            })
            source["endpoints"].append(endpoint)
    return places


def timeline_places(vacation, owner):
    if not (vacation.start_date and vacation.end_date and apps.is_installed("timeline")):
        return [], False, False

    from timeline.forms import KIND_LABELS
    from timeline.maps import map_segments
    from timeline.models import TimelinePoint
    from timeline.queries import MAP_KINDS, locations_for_period

    points = TimelinePoint.objects.order_by("ordinal")
    records = locations_for_period(owner, vacation.start_date, vacation.end_date).filter(
        Exists(points.filter(record=OuterRef("pk"))),
    )
    # Keep the query and browser payload bounded before loading any coordinates.
    bounded_points = Prefetch("points", queryset=points[:TIMELINE_POINTS_PER_RECORD + 1], to_attr="map_points")
    bounded_records = records.prefetch_related(None).prefetch_related(bounded_points)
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
            entries.append({
                "kind": record.kind,
                "label": KIND_LABELS[record.kind],
                "start": record.local_start,
                "end": record.local_end,
                "segments": map_segments(record.kind, record.map_points[:TIMELINE_POINTS_PER_RECORD]),
                "url": reverse("timeline:detail", args=[record.pk]),
            })
    entries.sort(key=lambda entry: entry["start"])
    return entries, limited, boundary_paths
