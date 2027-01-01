from datetime import datetime, time, timedelta
from itertools import chain, pairwise

from django.apps import apps
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between

from .location_rests import rest_intersections
from .waypoints import add_manual_routes, chronological_waypoints, manual_waypoints


# Even a 25-hour day at one fix per second fits. Marker density is capped separately.
POINT_LIMIT = 100_000
MAX_ACCURACY_M = 100
# A stationary sample is due every 15 minutes. Allow for fix and wake-up delays.
MAX_GAP = timedelta(minutes=20)
MAX_SPEED_M_S = 300 / 3.6
MIN_FLIGHT_SPEED_M_S = 400 / 3.6
FLIGHT_ACCURACY_M = 200
FLIGHT_SAMPLE_WINDOW = timedelta(minutes=25)
MAX_FLIGHT_SPEED_M_S = 1250 / 3.6
MIN_FLIGHT_DURATION = timedelta(minutes=2)
MAX_FLIGHT_GAP = timedelta(hours=1)
MIN_FLIGHT_DISTANCE_M = 20_000
MIN_FLIGHT_DIRECTNESS = 0.85
MIN_DOZE_DISTANCE_M = 150
STAY_RADIUS_M = 60
MIN_STAY_DURATION = timedelta(minutes=10)


def _owned_points(owner):
    if not apps.is_installed("lunch"):
        return None
    return apps.get_model("lunch", "LocationDiaryPoint").objects.filter(account__user=owner)


def latest_diary_day(owner):
    owned = _owned_points(owner)
    if owned is None:
        return None
    recorded_at = owned.filter(accuracy__lte=MAX_ACCURACY_M).order_by("-recorded_at").values_list(
        "recorded_at", flat=True,
    ).first()
    return timezone.localdate(recorded_at) if recorded_at else None


def _distance(before, after):
    return distance_between((before.latitude, before.longitude), (after.latitude, after.longitude))


def _plausible_speed(before, after):
    elapsed = after.recorded_at - before.recorded_at
    # Account for the uncertainty at both ends before inferring an implausible speed.
    return _distance(before, after) <= elapsed.total_seconds() * MAX_SPEED_M_S + before.accuracy + after.accuracy


def _plausible_link(before, after):
    return (
        before.session_id == after.session_id
        and after.recorded_at - before.recorded_at <= MAX_GAP
        and _plausible_speed(before, after)
    )


def _outliers(points, intersects_rest, flight_links):
    for index in range(1, len(points) - 1):
        before, point, after = points[index - 1:index + 2]
        if (
            (before.pk, point.pk) not in flight_links and (point.pk, after.pk) not in flight_links
            and before.session_id == point.session_id == after.session_id
            and not intersects_rest(before, after)
            and _plausible_link(before, after)
            and not _plausible_link(before, point)
            and not _plausible_link(point, after)
        ):
            yield index


def _usable_points(points, flight_ids=()):
    usable = []
    skipped = False
    for point in points:
        if point.accuracy > MAX_ACCURACY_M and point.pk not in flight_ids:
            skipped = True
            continue
        point.after_exclusion = skipped
        skipped = False
        usable.append(point)
    return usable


def _flight_candidates(points, intersects_rest):
    for before, after in pairwise(points):
        elapsed = after.recorded_at - before.recorded_at
        if (
            max(before.accuracy, after.accuracy) > FLIGHT_ACCURACY_M
            or not before.session_id or before.session_id != after.session_id or before.account_id != after.account_id
            or not timedelta(0) < elapsed <= MAX_FLIGHT_GAP
        ):
            yield None
            continue
        distance = _distance(before, after)
        uncertainty = before.accuracy + after.accuracy
        seconds = elapsed.total_seconds()
        if (
            distance - uncertainty < MIN_FLIGHT_SPEED_M_S * seconds
            or distance + uncertainty > MAX_FLIGHT_SPEED_M_S * seconds
            or intersects_rest(before, after)
        ):
            yield None
            continue
        # A retry after the regular 20-minute flight interval can still yield
        # a useful observation. Its preceding gap remains dashed.
        missing = (after.missed and elapsed <= MAX_GAP) or elapsed > FLIGHT_SAMPLE_WINDOW
        yield before, after, distance, missing


def _confirmed_flight(run):
    # A round trip to a bad fix adds distance but makes little progress.
    if not run:
        return False
    before, after = run[0][0], run[-1][1]
    displacement = _distance(before, after)
    return (
        after.recorded_at - before.recorded_at >= MIN_FLIGHT_DURATION
        and displacement >= MIN_FLIGHT_DISTANCE_M
        and displacement >= MIN_FLIGHT_DIRECTNESS * sum(distance for _, _, distance, _ in run)
    )


def _flights(points, intersects_rest):
    links = set()
    gaps = []
    run = []
    for candidate in chain(_flight_candidates(points, intersects_rest), (None,)):
        if candidate and not candidate[3]:
            run.append(candidate)
            continue
        if _confirmed_flight(run):
            for before, after, _, _ in run:
                links.add((before.pk, after.pk))
                if after.recorded_at - before.recorded_at > MAX_GAP:
                    gaps.append((before, after))
        run.clear()
        if candidate:
            gaps.append(candidate[:2])

    # A missing fix is never flight evidence of its own. Both ends need measured airborne support.
    arrivals = {after for _, after in links}
    departures = {before for before, _ in links}
    bridges = {
        (before.pk, after.pk): [[before.latitude, before.longitude], [after.latitude, after.longitude]]
        for before, after in gaps
        if (before.pk, after.pk) in links or (before.pk in arrivals and after.pk in departures)
    }
    return links, bridges


def _partition(usable, intersects_rest, flight_links=()):
    rejected = set(_outliers(usable, intersects_rest, flight_links))
    segments = []
    previous = None
    for index, point in enumerate(usable):
        if index in rejected:
            previous = None
            continue
        if (
            previous is None or point.missed or point.after_exclusion
            or (
                (previous.pk, point.pk) not in flight_links
                and (not _plausible_link(previous, point) or intersects_rest(previous, point))
            )
        ):
            segments.append([])
        segments[-1].append(point)
        previous = point
    return segments, len(rejected)


def _segments(points, intersects_rest):
    usable = _usable_points(points)
    segments, rejected = _partition(usable, intersects_rest)
    return segments, len(points) - len(usable) + rejected


def _stay(candidate):
    center = min(candidate, key=lambda point: point.accuracy)
    return {
        "coordinates": [center.latitude, center.longitude],
        "start": _clock(candidate[0]), "at": candidate[0].recorded_at.isoformat(),
        "end": _clock(candidate[-1]),
    }


def _stays(segment):
    start = 0
    while start < len(segment):
        end = start + 1
        while end < len(segment) and _distance(segment[start], segment[end]) <= STAY_RADIUS_M:
            end += 1
        candidate = segment[start:end]
        if len(candidate) >= 3 and candidate[-1].recorded_at - candidate[0].recorded_at >= MIN_STAY_DURATION:
            yield _stay(candidate)
        start = end


def _journey_stays(segments, movement, intersects_rest):
    """Parking between separate journeys needs no successful street match."""
    trips = []
    for section in movement:
        if section.get("journey"):
            group = segments[section["segment"]]
            trips.append((group[section["from_index"]], group[section["to_index"]]))
        elif section.get("doze_bridge") and trips:
            i = section["gap_index"]
            if trips[-1][1] is segments[i][-1]:
                trips[-1] = trips[-1][0], segments[i + 1][0]
    points = list(chain.from_iterable(segments))
    positions = {p.pk: i for i, p in enumerate(points)}
    for (_, arrival), (departure, _) in pairwise(trips):
        if departure.recorded_at - arrival.recorded_at < timedelta(minutes=2):
            continue
        group = points[positions[arrival.pk]:positions[departure.pk] + 1]
        if len(group) < 3 or any(
            p.account_id != arrival.account_id or p.session_id != arrival.session_id
            or p.missed or p.after_exclusion or p.accuracy > 50
            or _distance(arrival, p) > STAY_RADIUS_M for p in group
        ):
            continue
        if all(b.recorded_at - a.recorded_at <= timedelta(minutes=5)
               and intersects_rest(a, b) in (None, "doze") for a, b in pairwise(group)):
            yield arrival.recorded_at, departure.recorded_at, _stay(group)


def _clock(point):
    return timezone.localtime(point.recorded_at).strftime("%H:%M:%S %Z")


def _gaps(segments, intersects_rest, flight_bridges, waypoints):
    gaps = []
    for before, after in pairwise(segments):
        a, b = before[-1], after[0]
        if (a.pk, b.pk) in flight_bridges:
            gaps.append({
                "start": _clock(a), "end": _clock(b), "rest": False, "wifi": False,
                "connected": False, "doze_bridge": False, "flight": True,
            })
            continue
        rest = intersects_rest(a, b)
        connected = bool(not rest and a.session_id and a.session_id == b.session_id and _plausible_speed(a, b))
        gap = {"start": _clock(a), "end": _clock(b), "rest": bool(rest), "wifi": rest == "wifi", "connected": connected}
        # A visual hint only. Keep pauses out of measured distances.
        gap["doze_bridge"] = bool(
            rest == "doze" and a.session_id and a.session_id == b.session_id
            and _distance(a, b) > max(MIN_DOZE_DISTANCE_M, a.accuracy + b.accuracy)
            and _plausible_speed(a, b)
        )
        gap["connected"] = connected or gap["doze_bridge"]
        if gap["connected"]:
            before_id, after_id = str(a.point_id), str(b.point_id)
            gap.update(before=before_id, after=after_id, waypoints=waypoints.get((before_id, after_id), []))
        gaps.append(gap)
    return gaps


def _map_sample(point, departures):
    sample = {
        "id": str(point.point_id), "at": timezone.localtime(point.recorded_at).isoformat(),
        "time": _clock(point), "accuracy": point.accuracy,
    }
    if (point.account_id, point.point_id) in departures:
        sample["departure"] = str(point.point_id)
    return sample


def _map_samples(segments, departures, flight_links, waypoints):
    samples = []
    saved = {}
    editable = False
    for segment in segments:
        group = [_map_sample(point, departures) for point in segment]
        for index, (before, after) in enumerate(pairwise(segment)):
            if before.recorded_at >= after.recorded_at or (before.pk, after.pk) in flight_links:
                continue
            group[index]["editableAfter"] = True
            editable = True
            before_id, after_id = group[index]["id"], group[index + 1]["id"]
            if via := waypoints.get((before_id, after_id)):
                if timed := chronological_waypoints(via):
                    saved[before_id] = timed
        samples.append(group)
    return samples, saved, editable


@sensitive_variables()
def _diary_data(
    owner, day, *, flights_enabled=True, walks_only=False, for_routing_comparison=False, movement_sections=None,
):
    owned = _owned_points(owner)
    if owned is None:
        return [], False, None
    zone = timezone.get_current_timezone()
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    points = list(owned.filter(recorded_at__gte=start, recorded_at__lt=end).order_by(
        "recorded_at", "pk",
    )[:POINT_LIMIT + 1])
    if not points:
        return [], False, None

    plotted_points = points[:POINT_LIMIT]
    intersects_rest, departures = rest_intersections(owner, day, plotted_points)
    flight_links, flight_bridges = _flights(plotted_points, intersects_rest) if flights_enabled else (set(), {})
    usable = _usable_points(plotted_points, set(chain.from_iterable(flight_links)))
    segments, rejected = _partition(usable, intersects_rest, flight_links.difference(flight_bridges))
    from .modes import doze_drive_edges, map_movement

    waypoints = manual_waypoints(owner, day)
    samples, saved, editable = _map_samples(segments, departures, flight_links, waypoints)
    doze_edges = list(doze_drive_edges(segments, plotted_points, intersects_rest))
    if for_routing_comparison:
        return segments, len(points) > POINT_LIMIT, {
            "points": samples,
            "segmentWaypoints": saved,
            "gaps": _gaps(segments, intersects_rest, flight_bridges, waypoints),
            "doze_edges": doze_edges,
        }
    summary = {
        "points": samples,
        "segmentWaypoints": saved,
        "flightDetected": bool(flight_links),
        "movement": map_movement(owner, day, segments, doze_edges, sections=movement_sections),
    }
    from .walk_context import walk_bridges

    summary["_bridges"] = sorted(walk_bridges(owner, day, summary, segments))
    if walks_only:
        return segments, len(points) > POINT_LIMIT, summary
    summary.update({
        "key": "diary",
        "label": "Android · Standorttagebuch",
        "segments": len(segments),
        "excluded": len(plotted_points) - len(usable) + rejected,
        "editableSegments": editable,
        "stays": [stay for segment in segments for stay in _stays(segment)],
        "gaps": _gaps(segments, intersects_rest, flight_bridges, waypoints),
        "flightGaps": list(flight_bridges.values()),
        "starts": [segment[0].recorded_at.isoformat() for segment in segments],
    })
    for start, end, stop in _journey_stays(segments, summary["movement"], intersects_rest):
        summary["stays"] = [s for s in summary["stays"] if not start <= datetime.fromisoformat(s["at"]) <= end]
        summary["stays"].append(stop)
    summary["stays"].sort(key=lambda s: datetime.fromisoformat(s["at"]))
    return segments, len(points) > POINT_LIMIT, summary


@sensitive_variables()
def diary_map(owner, day, *, flights_enabled=True, router="osrm", with_manual_routes=False):
    from .foot_cache import apply_walks
    from .routing_comparison import compare_day, diary_router_enabled

    if router == "valhalla" and not diary_router_enabled(owner):
        router = "osrm"
    comparison = None
    render = {}
    movement_sections = None
    road_results = None
    foot_results = None
    if router == "valhalla":
        comparison = compare_day(owner, day, flights_enabled=flights_enabled, provider_seconds=8, include_render=True)
        render = comparison["valhalla_render"] if comparison else {}
        movement_sections = render.get("sections", [])
        road_results = render.get("manual", {})
        foot_results = render.get("manual_foot", {})
    segments, limited, summary = _diary_data(
        owner, day, flights_enabled=flights_enabled, movement_sections=movement_sections,
    )
    geometry = [[[point.latitude, point.longitude] for point in segment] for segment in segments]
    if summary:
        if router == "valhalla":
            from .valhalla_walk import apply_valhalla_walks

            apply_valhalla_walks(summary, segments, render.get("walks", {}))
        else:
            apply_walks(owner, day, summary, segments)
        summary.pop("_bridges", None)
        if with_manual_routes:
            add_manual_routes(owner, geometry, summary, road_results=road_results, foot_results=foot_results)
        if comparison and (comparison["providers"]["valhalla"]["pending"] or render.get("walks_pending")):
            summary["routingPending"] = True
    return geometry, limited, summary
