"""Temporary pedestrian display layer for the owner's Android diary only."""
from itertools import pairwise
from math import isfinite
from time import monotonic

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from core.valhalla import ValhallaUnavailable, decode_shape, request_valhalla, route_locations
from tracks.gpx import distance_between
from .foot_cache import _fingerprint, SHAPES
from .foot_display import _runs, add_pause_paths
from .foot_match import MAX_OFFSET, MAX_SPARSE_STEP, SPARSE_OFFSET
from .location_diary import _diary_data
from .movement_routing import RoutingUnavailable


def _length(points):
    return sum(distance_between(a, b) for a, b in pairwise(points))


def _timeout(deadline):
    remaining = 2 if deadline is None else min(2, deadline - monotonic())
    if remaining <= 0:
        raise RoutingUnavailable
    return remaining


@sensitive_variables()
def walk_shape(points, deadline, *, window=False):
    """Keep exact anchors and reject excessive detours or ambiguous single gaps."""
    if not 2 <= len(points) <= 50 or any(
        distance_between(a, b) > (800 if window else MAX_SPARSE_STEP) for a, b in pairwise(points)
    ):
        return None
    try:
        data = request_valhalla(settings.VALHALLA_URL, "route", {
            "costing": "pedestrian", "directions_type": "none", "shape_format": "polyline6",
            "locations": route_locations(points, [SPARSE_OFFSET] * len(points)),
            "alternates": 1 if len(points) == 2 else 0,
        }, timeout=_timeout(deadline))
        if data is None or data.get("alternates"):
            return None
        legs = data["trip"]["legs"]
        if len(legs) != len(points) - 1:
            return None
        line = [points[0]]
        for (start, end), leg in zip(pairwise(points), legs):
            path = decode_shape(leg["shape"], 4000)
            if (len(path) < 2 or distance_between(start, path[0]) > SPARSE_OFFSET
                    or distance_between(end, path[-1]) > SPARSE_OFFSET
                    or _length([start, *path, end]) > distance_between(start, end) * 1.65 + 25):
                return None
            line.extend(path)
            line.append(end)
            if len(line) > 4000:
                return None
        return line
    except (ValhallaUnavailable, ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise RoutingUnavailable from None


@sensitive_variables()
def _dense(points, deadline):
    try:
        data = request_valhalla(settings.VALHALLA_URL, "trace_attributes", {
            "costing": "pedestrian", "shape_match": "map_snap",
            "shape": [{"lat": lat, "lon": lon} for lat, lon in points],
            "trace_options": {"search_radius": MAX_OFFSET},
            "filters": {"action": "include", "attributes": [
                "matched.point", "matched.type", "matched.begin_route_discontinuity",
                "matched.end_route_discontinuity",
            ]},
        }, timeout=_timeout(deadline))
        if data is None or len(data["matched_points"]) != len(points):
            return None
        matched = []
        for sample, fix in zip(data["matched_points"], points):
            if (sample["type"] not in {"matched", "interpolated"}
                    or sample.get("begin_route_discontinuity") or sample.get("end_route_discontinuity")):
                return None
            xy = [sample["lat"], sample["lon"]]
            if (not all(isfinite(x) for x in xy) or not -90 <= xy[0] <= 90 or not -180 <= xy[1] <= 180
                    or distance_between(fix, xy) > MAX_OFFSET):
                return None
            matched.append(xy)
        matched[0], matched[-1] = points[0], points[-1]
        return matched
    except (ValhallaUnavailable, ValueError, TypeError, KeyError, IndexError, OverflowError):
        raise RoutingUnavailable from None


@sensitive_variables()
def compare_walks(owner, day, flights_enabled, sections, deadline):
    segments, _, summary = _diary_data(
        owner, day, flights_enabled=flights_enabled, walks_only=True, movement_sections=sections,
    )
    if not summary:
        return {}, False
    geometry = {}
    returns = {(s["segment"], s["from_index"]) for s in summary["movement"]
               if s.get("parking_return") and not s.get("doze_bridge")}
    try:
        for s in summary["movement"]:
            if s["mode"] != "foot" or s.get("doze_bridge"):
                continue
            n, start, end = s["segment"], s["from_index"], s["to_index"]
            if (n, end) in returns:
                end -= 1
            segment = segments[n]
            if end - start < 2:
                continue
            raw = [[p.latitude, p.longitude] for p in segment]
            part = [(p.recorded_at, raw[i]) for i, p in enumerate(segment[start:end + 1], start)]
            anchors = {i for i in range(start, end)
                       if summary["points"][n][i]["id"] in summary["segmentWaypoints"]}
            accepted = {}
            for i in range(start, end):
                a, b = segment[i:i + 2]
                seconds = (b.recorded_at - a.recorded_at).total_seconds()
                if (i in anchors or not 30 < seconds <= 240 or max(a.accuracy, b.accuracy) > 25
                        or not 35 < distance_between(*raw[i:i + 2]) <= MAX_SPARSE_STEP):
                    continue
                shape = walk_shape(raw[i:i + 2], deadline)
                if shape and 0.45 <= _length(shape) / seconds <= 2.4:
                    # walk_shape wraps each routed leg in its two raw fixes.
                    # Only remove the shared fix when both legs already meet
                    # at exactly the same projected vertex. Keep the vertex
                    # even on a U-turn and never span a gap or manual edge.
                    previous = accepted.get(i - 1)
                    if previous and previous[-2] == shape[1]:
                        previous.pop()
                        shape = shape[1:]
                    accepted[i] = shape
            if accepted:
                geometry.setdefault("footEdges", {}).setdefault(str(n), {}).update(
                    {str(i): path for i, path in accepted.items()}
                )
            for lo, hi in _runs(part):
                if hi - lo < 6 or any(i in anchors for i in range(start + lo, start + hi - 1)):
                    continue
                left, right = start + lo, start + hi
                length = _length(raw[left:right])
                duration = (part[hi - 1][0] - part[lo][0]).total_seconds()
                if (length < 35 or not 0.45 <= length / duration <= 2.25
                        or any(p.accuracy > 15 for p in segment[left:right])):
                    continue
                for pos in range(left, right - 1, 499):
                    fixes = raw[pos:min(pos + 500, right)]
                    if len(fixes) >= 6 and (path := _dense(fixes, deadline)):
                        display = geometry.setdefault("footSegments", {}).setdefault(str(n), raw.copy())
                        display[pos:pos + len(path)] = path
        add_pause_paths(geometry, summary, segments, lambda pair: walk_shape(pair, deadline))
        from .walk_window import improve_windows

        improve_windows(summary, segments, geometry, lambda pair: walk_shape(pair, deadline, window=True))
    except RoutingUnavailable:
        return {}, True
    return {_fingerprint(summary, segments): geometry}, False


def apply_valhalla_walks(summary, segments, walks):
    geometry = walks.get(_fingerprint(summary, segments), {})
    summary.update({key: geometry[key] for key in SHAPES if key in geometry})
