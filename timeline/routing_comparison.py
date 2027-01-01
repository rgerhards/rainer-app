"""Compare the drawable road shapes of two private routing services."""

import hashlib
import json
import math
from itertools import pairwise
from time import monotonic

from django.apps import apps
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between

from . import manual_routing, modes
from .location_diary import _diary_data
from .mode_models import RoutingComparisonDay
from .movement_routing import RoutingUnavailable
from .waypoints import anchor_points, anchor_shape_key


COMPARISON_VERSION = 5
MANUAL_BUDGET_SECONDS = 3
MAX_DIFFERENCES = 12


def routing_bases():
    osrm = getattr(settings, "OSRM_URL", "")
    valhalla = getattr(settings, "VALHALLA_URL", "")
    if osrm and valhalla and apps.is_installed("lunch"):
        return {"osrm": osrm, "valhalla": "valhalla+" + valhalla}
    return {}


def diary_router_enabled(owner):
    allowed_username = getattr(settings, "DIARY_ROUTER_USER", "")
    return bool(allowed_username and owner.get_username() == allowed_username and routing_bases())


def selected_diary_router(request):
    if diary_router_enabled(request.user) and request.session.get("diary_router") == "valhalla":
        return "valhalla"
    return "osrm"


@sensitive_variables()
def _anchor_jobs(segments, diary):
    for i, (segment, points) in enumerate(zip(segments, diary["points"])):
        for j, (before, after) in enumerate(pairwise(points)):
            via = diary["segmentWaypoints"].get(before["id"])
            if via:
                yield ("manual", i, j), before["time"], after["time"], segment[j], via, segment[j + 1]
    for i, gap in enumerate(diary["gaps"]):
        if gap["connected"] and gap["waypoints"]:
            yield ("manual_gap", i), gap["start"], gap["end"], segments[i][-1], gap["waypoints"], segments[i + 1][0]


@sensitive_variables()
def _automatic_lines(sections, diary):
    """Apply the same exclusions as drawSourceLines when roads are selected."""
    for section in sections:
        shape = section.get("geometry")
        kind = section.get("map_kind")
        if not shape or not (kind == "drive" or (kind == "road" and not section["map_uncertain"])):
            continue
        if section.get("doze_bridge"):
            index = section["gap_index"]
            gap = diary["gaps"][index]
            if not gap["doze_bridge"] or gap.get("waypoints"):
                continue
            key = "doze", index
        else:
            index = section["segment"]
            start, end = section["from_index"], section["to_index"]
            if section.get("from_stay") and index and diary["gaps"][index - 1].get("waypoints"):
                continue
            saved = diary["segmentWaypoints"]
            points = diary["points"][index]
            if section.get("parking_return"):
                if not start or points[start - 1]["id"] in saved:
                    continue
            if any(point["id"] in saved for point in points[start:end]):
                continue
            key = "road", index, start, end
        yield key, (section["start_label"], section["end_label"], shape)


@sensitive_variables()
def _walking_render(owner, day, flights_enabled, sections, anchors, deadline):
    from .valhalla_walk import compare_walks, walk_shape

    pending = False
    manual = {}
    for _, _, _, left, via, right in anchors:
        started = monotonic()
        if deadline is not None and started >= deadline:
            pending = True
            break
        end = started + MANUAL_BUDGET_SECONDS
        points = anchor_points([left.latitude, left.longitude], via, [right.latitude, right.longitude])
        try:
            if shape := walk_shape(points, min(end, deadline) if deadline is not None else end):
                manual[anchor_shape_key(points)] = shape
        except RoutingUnavailable:
            pending = True
            break
    walks, automatic_pending = compare_walks(owner, day, flights_enabled, sections, deadline)
    return {"manual_foot": manual, "walks": walks, "walks_pending": pending or automatic_pending}


@sensitive_variables()
def _provider_lines(owner, day, base, snapshot, segments, diary, anchors, seconds, *, flights_enabled, with_walks):
    started = monotonic()
    deadline = started + seconds if seconds is not None else None
    measured, _, events, _, departures, bridges = snapshot
    sections, pending = modes._analyze_sections(
        measured, events, departures, bridges, base, {}, deadline=deadline,
    )
    rendered = modes.map_movement(owner, day, segments, diary["doze_edges"], sections=sections)
    lines = dict(_automatic_lines(rendered, diary))
    manual = {}
    manual_deadline = min(monotonic() + MANUAL_BUDGET_SECONDS, deadline) if deadline is not None else None
    for key, start, end, left, via, right in anchors:
        anchor_started = monotonic()
        if manual_deadline is not None and anchor_started >= manual_deadline:
            pending = True
            break
        points = anchor_points([left.latitude, left.longitude], via, [right.latitude, right.longitude])
        anchor_deadline = manual_deadline if manual_deadline is not None else anchor_started + MANUAL_BUDGET_SECONDS
        try:
            routes = manual_routing.manual_shapes(
                owner.pk, points, deadline=anchor_deadline, base=base, include_foot=False, fresh=True,
            )
        except RoutingUnavailable:
            pending = True
            break
        if shape := routes.get("road"):
            lines[key] = (start, end, shape)
            manual[anchor_shape_key(points)] = shape
    elapsed_ms = round((monotonic() - started) * 1000)
    render = {"sections": sections, "manual": manual}
    if with_walks:
        render.update(_walking_render(owner, day, flights_enabled, sections, anchors, deadline))
    return lines, {
        "sections": len(lines),
        "distance_m": round(sum(_length(shape) for _, _, shape in lines.values())),
        "calculation_ms": elapsed_ms,
        "pending": pending,
        "lines": [shape for _, _, shape in lines.values()],
    }, render


@sensitive_variables()
def _length(shape):
    return sum(distance_between(a, b) for a, b in pairwise(shape))


@sensitive_variables()
def _project(shape, origin, scale):
    lat, lon = origin
    return [(((x - lon + 180) % 360 - 180) * scale, (y - lat) * 111_195) for y, x in shape]


@sensitive_variables()
def _sample(line):
    """Sample by distance so dense geometry does not dominate the score."""
    edges = [(a, b, math.dist(a, b)) for a, b in pairwise(line)]
    total = sum(length for _, _, length in edges)
    count = min(64, max(2, math.ceil(total / 25) + 1))
    result = [line[0]]
    travelled = 0
    index = 1
    for a, b, length in edges:
        while index < count - 1 and length and (target := total * index / (count - 1)) <= travelled + length:
            t = (target - travelled) / length
            result.append(tuple(x + (y - x) * t for x, y in zip(a, b)))
            index += 1
        travelled += length
    return [*result, line[-1]]


@sensitive_variables()
def _offsets(line, other):
    segments = []
    for (x, y), (ex, ey) in pairwise(other):
        dx, dy = ex - x, ey - y
        segments.append((x, y, dx, dy, dx * dx + dy * dy))
    for px, py in _sample(line):
        minimum = math.inf
        for x, y, dx, dy, length_squared in segments:
            t = min(1, max(0, ((px - x) * dx + (py - y) * dy) / length_squared)) if length_squared else 0
            minimum = min(minimum, (px - x - dx * t) ** 2 + (py - y - dy * t) ** 2)
        yield math.sqrt(minimum)


@sensitive_variables()
def _separation(left, right):
    scale = math.cos(math.radians(left[0][0])) * 111_195
    a, b = _project(left, left[0], scale), _project(right, left[0], scale)
    # A two-sided 90th percentile sees sustained deviations and ignores an
    # isolated shifted endpoint. The largest sampled offset is also reported.
    offsets = sorted([*_offsets(a, b), *_offsets(b, a)])
    return round(offsets[math.ceil(0.9 * len(offsets)) - 1]), round(offsets[-1])


def difference_rank(row):
    return max(abs(row["delta_m"]), row["separation_m"] or 0, (row["max_separation_m"] or 0) / 2)


@sensitive_variables()
def _differences(osrm, valhalla):
    rows = []
    for key in dict.fromkeys([*osrm, *valhalla]):
        o, v = osrm.get(key), valhalla.get(key)
        start, end, _ = o or v
        osrm_m = round(_length(o[2])) if o else None
        valhalla_m = round(_length(v[2])) if v else None
        separation, maximum = _separation(o[2], v[2]) if o and v else (None, None)
        delta = (valhalla_m or 0) - (osrm_m or 0)
        if delta or maximum or not (o and v):
            rows.append({
                "start": start, "end": end, "kind": key[0],
                "osrm_m": osrm_m, "valhalla_m": valhalla_m, "delta_m": delta,
                "separation_m": separation, "max_separation_m": maximum,
                "availability": "both" if o and v else "osrm_only" if o else "valhalla_only",
            })
    return sorted(rows, key=difference_rank, reverse=True)[:MAX_DIFFERENCES]


@sensitive_variables()
def compare_day(owner, day, *, flights_enabled=True, refresh=False, provider_seconds=None, include_render=False):
    bases = routing_bases()
    if not bases:
        return None
    walks_enabled = diary_router_enabled(owner)
    segments, limited, diary = _diary_data(
        owner, day, flights_enabled=flights_enabled, for_routing_comparison=True,
    )
    if diary is None:
        return None
    snapshot = modes._snapshot(owner, day, True, with_doze=True)
    anchors = list(_anchor_jobs(segments, diary))
    edits = [
        (key, left.latitude, left.longitude, via, right.latitude, right.longitude)
        for key, _, _, left, via, right in anchors
    ]
    layout = [[modes._point_ref(point) for point in segment] for segment in segments]
    doze_gaps = [(i, modes._point_ref(a), modes._point_ref(b)) for i, a, b, _ in diary["doze_edges"]]
    fingerprint = hashlib.sha256(json.dumps([
        COMPARISON_VERSION, walks_enabled, bases, snapshot[1], layout, doze_gaps, diary["gaps"], edits,
    ], sort_keys=True).encode()).hexdigest()
    identity = {"owner": owner, "day": day, "flights_enabled": flights_enabled}
    if not refresh:
        previous = RoutingComparisonDay.objects.filter(**identity, fingerprint=fingerprint).values_list(
            "result", flat=True,
        ).first()
        if previous and walks_enabled and (walks := previous["valhalla_render"].get("walks")):
            # Telemetry and permitted Health data can arrive after the fixes.
            from .foot_cache import _fingerprint
            from .walk_context import walk_bridges

            sections = previous["valhalla_render"]["sections"]
            summary = dict(diary, movement=modes.map_movement(
                owner, day, segments, diary["doze_edges"], sections=sections,
            ))
            summary["_bridges"] = sorted(walk_bridges(owner, day, summary, segments))
            if _fingerprint(summary, segments) not in walks:
                previous = None
        if previous is not None:
            if not include_render:
                previous.pop("valhalla_render")
            return previous
    lines = {}
    providers = {}
    for name, base in bases.items():
        lines[name], providers[name], render = _provider_lines(
            owner, day, base, snapshot, segments, diary, anchors, provider_seconds,
            flights_enabled=flights_enabled, with_walks=walks_enabled and name == "valhalla",
        )
        if name == "valhalla":
            valhalla_render = render
    complete = not any(provider["pending"] for provider in providers.values())
    result = {
        "providers": providers,
        "differences": _differences(lines["osrm"], lines["valhalla"]) if complete else [],
        "limited": limited,
        "valhalla_render": valhalla_render,
        "walks_pending": valhalla_render.get("walks_pending", False),
    }
    if complete and not result["walks_pending"]:
        RoutingComparisonDay.objects.update_or_create(**identity, defaults={"fingerprint": fingerprint, "result": result})
    if not include_render:
        result.pop("valhalla_render")
    return result
