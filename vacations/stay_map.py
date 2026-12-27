from datetime import datetime, timedelta

from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from core.week_intervals import Interval, reconcile
from core.modules import module_active
from tracks.gpx import distance_between


TOUR_LIMIT = 12
SEGMENT_LIMIT = 24
POINTS_PER_SEGMENT = 100
LOCAL_RADIUS_METERS = 30_000
MULTI_STAY_RADIUS_METERS = 12_000
HEALTH_WEEK_LIMIT = 4
HEALTH_TOUR_LIMIT = 24
BOOKING_LIMIT = 12


def _point(latitude, longitude):
    return [float(latitude), float(longitude)] if latitude is not None and longitude is not None else None


@sensitive_variables()
def _stay_scope(stay, owner):
    trip = stay.vacation
    today = timezone.localdate()
    bookings = list(stay.invoices.order_by("arrival", "pk").values_list("arrival", "departure")[:BOOKING_LIMIT + 1])
    dates = []
    for arrival, departure in bookings[:BOOKING_LIMIT]:
        begin = max(arrival, trip.start_date or arrival)
        end = min(departure, trip.end_date or today, today)
        if begin <= end:
            dates.append((begin, end))
    dated_booking = bool(dates)
    if not dates and trip.start_date and trip.end_date and trip.start_date <= today:
        dates = [(trip.start_date, min(trip.end_date, today))]
    siblings = list(trip.stays.filter(accommodation__owner=owner).exclude(
        accommodation_id=stay.accommodation_id,
    ).order_by("accommodation_id").values_list(
        "accommodation_id", "accommodation__latitude", "accommodation__longitude",
    ).distinct()[:BOOKING_LIMIT + 1])
    require_location = bool(siblings) and not dated_booking
    markers = [_point(lat, lng) for _, lat, lng in siblings[:BOOKING_LIMIT]]
    limited = len(bookings) > BOOKING_LIMIT or len(siblings) > BOOKING_LIMIT or require_location
    return dates, dated_booking, require_location, [point for point in markers if point], limited


def _day_allowed(day, dates):
    return any(first <= day <= last for first, last in dates)


@sensitive_variables()
def _near_lodging(point, segments, alternatives, require_location):
    if point is None:
        return not require_location
    radius = MULTI_STAY_RADIUS_METERS if require_location else LOCAL_RADIUS_METERS
    if any(distance_between(point, coordinate) > radius for segment in segments for coordinate in segment):
        return False
    if require_location and alternatives:
        endpoints = [p for segment in segments for p in (segment[0], segment[-1])]
        ours = min(distance_between(point, p) for p in endpoints)
        other = min(distance_between(marker, p) for marker in alternatives for p in endpoints)
        return ours < other
    return True


@sensitive_variables()
def _map_tracks(stay, owner, scope):
    dates, dated_booking, require_location, alternatives, limited = scope
    house = stay.accommodation
    point = _point(house.latitude, house.longitude)
    results = {"point": point, "label": house.name, "tours": [], "limited": limited}
    references = []
    if not module_active(owner, "tracks") or (require_location and point is None):
        return results, references

    tracks = stay.vacation.track_assignments.filter(track__owner=owner, track__valid_point_count__gte=2).order_by(
        F("track__started_at").asc(nulls_last=True), "track_id",
    ).values_list("track_id", "track__title", "track__distance_m", "track__segments",
                  "track__started_at", "track__ended_at")
    for index, (pk, title, distance, segments, started, ended) in enumerate(tracks[:TOUR_LIMIT + 1].iterator(chunk_size=1)):
        if index == TOUR_LIMIT:
            results["limited"] = True
            break
        matching = [segment for segment in segments if len(segment) > 1]
        if not matching or not _near_lodging(point, matching, alternatives, require_location):
            continue
        if dated_booking and (started is None or not _day_allowed(timezone.localdate(started), dates)):
            results["limited"] |= started is None
            continue
        lines = []
        for segment in matching[:SEGMENT_LIMIT]:
            if len(segment) > POINTS_PER_SEGMENT:
                segment = [segment[i * (len(segment) - 1) // (POINTS_PER_SEGMENT - 1)]
                           for i in range(POINTS_PER_SEGMENT)]
            lines.append(segment)
        results["limited"] |= len(matching) > SEGMENT_LIMIT
        if lines:
            activity_id = f"track:{pk}"
            results["tours"].append({
                "title": title or "Track ohne Titel", "distance": distance / 1000,
                "segments": lines, "url": reverse("tracks:detail", args=[pk]), "id": activity_id,
            })
            if started and ended and started < ended:
                # Present original segment boundaries. The longest contiguous
                # section is enough evidence for comparing a single GPX route.
                waypoints = max(lines, key=len)
                references.append(Interval(
                    round(started.timestamp() * 1000), round(ended.timestamp() * 1000), distance, "walk", "track",
                    tuple(tuple(p) for p in waypoints), activity_id,
                ))
    return results, references


@sensitive_variables()
def stay_map(stay, owner):
    result, _ = _map_tracks(stay, owner, _stay_scope(stay, owner))
    result["distance"] = sum(tour["distance"] for tour in result["tours"])
    return result


@sensitive_variables()
def stay_map_with_health(stay, owner):
    from core.week_health import MAX_DAYS, health_intervals

    scope = _stay_scope(stay, owner)
    dates, _, require_location, alternatives, _ = scope
    result, track_references = _map_tracks(stay, owner, scope)
    result["distance"] = sum(tour["distance"] for tour in result["tours"])
    if not dates or (require_location and result["point"] is None):
        result["limited"] = True
        return result

    first, last = min(begin for begin, _ in dates), max(end for _, end in dates)
    if (last - first).days >= MAX_DAYS * HEALTH_WEEK_LIMIT:
        last = first + timedelta(days=MAX_DAYS * HEALTH_WEEK_LIMIT - 1)
        result["limited"] = True
        following = min(max(begin, last + timedelta(days=1)) for begin, end in dates if end > last)
        result["more_url"] = reverse("health:training") + f"?monat={following:%Y-%m}"
    zone = timezone.get_current_timezone()
    intervals = []
    for offset in range(0, (last - first).days + 1, MAX_DAYS):
        begin = first + timedelta(days=offset)
        end = begin + timedelta(days=min(MAX_DAYS - 1, (last - begin).days))
        if not any(start <= end and finish >= begin for start, finish in dates):
            continue
        week, limited = health_intervals(owner, begin, end)
        intervals.extend(item for item in week if begin <= datetime.fromtimestamp(item.start / 1000, tz=zone).date() <= end)
        result["limited"] |= limited
    health = []
    for interval in intervals:
        if interval.mode not in {"hike", "walk"}:
            continue
        day = datetime.fromtimestamp(interval.start / 1000, tz=zone).date()
        if not first <= day <= last or not _day_allowed(day, dates):
            continue
        if interval.source != "health_gps" or len(interval.points) < 2:
            result["limited"] = True
            continue
        if _near_lodging(result["point"], [interval.points], alternatives, require_location):
            health.append(interval)
    if len(health) > HEALTH_TOUR_LIMIT:
        health = sorted(health, key=lambda item: -item.meters)[:HEALTH_TOUR_LIMIT]
        result["limited"] = True
    accepted, _, uncertain = reconcile(track_references + health)
    result["limited"] |= uncertain
    visible_tracks = {item.activity_id: item.meters / 1000 for item in accepted if item.source == "track"}
    comparable_tracks = {item.activity_id for item in track_references}
    track_tours = []
    for tour in result["tours"]:
        if tour["id"] in visible_tracks:
            tour["distance"] = visible_tracks[tour["id"]]
            track_tours.append(tour)
        elif tour["id"] not in comparable_tracks:
            track_tours.append(tour)
    result["tours"] = track_tours
    grouped = {}
    for item in sorted((item for item in accepted if item.source == "health_gps"), key=lambda item: item.start):
        date = datetime.fromtimestamp(item.start / 1000, tz=zone).date()
        date_label = date.strftime("%d.%m.%Y")
        kind = "Wanderung" if item.mode == "hike" else "Fußtour"
        tour = grouped.setdefault(item.activity_id or str(item.start), {
            "title": f"{kind} · {date_label}", "distance": 0, "segments": [], "health": True,
            "url": reverse("health:training") + f"?monat={date:%Y-%m}",
        })
        tour["segments"].append(item.points)
        tour["distance"] += item.meters / 1000
    result["tours"].extend(grouped.values())
    result["distance"] = sum(tour["distance"] for tour in result["tours"])
    return result
