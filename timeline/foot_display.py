"""Optional, local display geometry. Never write back to recorded routes."""
from functools import lru_cache
from itertools import pairwise
from math import ceil, cos, radians
import json
from pathlib import Path

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between
from .foot_match import FootIndex, MAX_SAMPLE_STEP, MAX_SPARSE_STEP, SPARSE_OFFSET, _project

MAX_EXTRACT_BYTES = 16 * 1024 * 1024


@lru_cache(maxsize=1)
def _load(path, version):
    # A regional extract is shared by all requests in this worker.
    with path.open("rb") as stream:
        raw = stream.read(MAX_EXTRACT_BYTES + 1)
    if len(raw) > MAX_EXTRACT_BYTES:
        return None
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("remark") or not isinstance(data.get("elements"), list):
        return None
    return FootIndex(data)


def _index():
    if not settings.FOOT_OSM_FILE:
        return None
    path = Path(settings.FOOT_OSM_FILE)
    try:
        stat = path.stat()
        return _load(path, (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        return None


def _runs(part):
    # No interpolation across missing timestamps, fast travel or sampling gaps.
    start = 0
    for i, ((a, p), (b, q)) in enumerate(pairwise(part), 1):
        seconds = (b - a).total_seconds()
        if not (0 < seconds <= 30 and distance_between(p, q) <= min(25, 2.5 * seconds + 2)):
            yield start, i
            start = i
    yield start, len(part)


@sensitive_variables()
def add_foot_segments(source, parts):
    index = _index()
    if index is None:
        return
    for number, part in enumerate(parts):
        original = [list(point) for _, point in part]
        display = original.copy()
        for start, end in _runs(part):
            if end - start < 6:
                continue
            points = original[start:end]
            elapsed = (part[end - 1][0] - part[start][0]).total_seconds()
            length = sum(distance_between(a, b) for a, b in pairwise(points))
            if length < 35 or not 0.45 <= length / elapsed <= 2.25:
                continue
            snapped = index.match(points)
            display[start + 1:end - 1] = snapped[1:-1]
        if display != original:
            source.setdefault("footSegments", {})[str(number)] = display


@sensitive_variables()
def add_diary_paths(source, segments):
    drives = [s for s in source["movement"] if s.get("map_kind") == "drive" and not s.get("doze_bridge")]
    arrivals = {(s["segment"], s["to_index"]) for s in drives}
    departures = {(s["segment"], s["from_index"]) for s in drives}
    returns = {(s["segment"], s["from_index"]) for s in drives if s.get("parking_return")}
    for section in source["movement"]:
        if section["mode"] != "foot" or not settings.FOOT_OSM_FILE:
            continue
        number = section["segment"]
        segment = segments[number]
        start, end = section["from_index"], section["to_index"] + 1
        # A delayed first fix after reconnecting belongs to the car. The map
        # already joins the last approach to the inferred parking position.
        if (number, end - 1) in returns:
            end -= 1
        support = segment[start:end]
        # Diary fixes can be minutes apart. Reconstruct only verified edges,
        # without touching the actual observations or crossing section boundaries.
        if len(support) >= 3 and any(
            (b.recorded_at - a.recorded_at).total_seconds() > 30 for a, b in pairwise(support)
        ):
            index = _index()
            if index is None:
                continue
            points = [[p.latitude, p.longitude] for p in support]
            intervals = []
            samples = source.get("points", [])[number] if source.get("points") else []
            for offset, (a, b) in enumerate(pairwise(support)):
                seconds = (b.recorded_at - a.recorded_at).total_seconds()
                manual = samples and source.get("segmentWaypoints", {}).get(samples[start + offset]["id"])
                intervals.append(seconds if not manual and 30 < seconds <= 240
                                 and max(a.accuracy, b.accuracy) <= 25 else None)
            for i, shape in index.sparse_edges(
                points, intervals=intervals, parked_start=(number, start) in arrivals,
                parked_end=(number, section["to_index"]) in departures,
                accuracies=[p.accuracy for p in support],
            ).items():
                a, b = support[i:i + 2]
                seconds = (b.recorded_at - a.recorded_at).total_seconds()
                if not 30 < seconds <= 240 or max(a.accuracy, b.accuracy) > 25:
                    continue
                length = sum(distance_between(x, y) for x, y in pairwise(shape))
                if 0.45 <= length / seconds <= 2.4:
                    source.setdefault("footEdges", {}).setdefault(str(number), {})[str(start + i)] = shape
        if any(point.accuracy > 15 for point in support):
            continue
        result = {}
        add_foot_segments(result, [[
            (p.recorded_at, [p.latitude, p.longitude]) for p in support
        ]])
        if result:
            paths = source.setdefault("footSegments", {})
            key = str(number)
            if key not in paths:
                paths[key] = [[p.latitude, p.longitude] for p in segment]
            paths[key][start:end] = result["footSegments"]["0"]
    if settings.FOOT_OSM_FILE and (index := _index()):
        from .walk_window import improve_windows

        add_pause_paths(source, source, segments, lambda pair: index.sparse_edges(pair).get(0))
        improve_windows(source, segments, source, index.window_path)


def _split_pause(line, points, offsets=None):
    """Keep the original edge indices. Reject shortcuts past intermediate fixes."""
    scale = cos(radians(points[0][0]))

    def xy(p):
        return p[0], p[1] * scale

    def projection(i, fix):
        a, b = line[i:i + 2]
        t, _ = _project(xy(fix), xy(a), xy(b))
        p = [x + t * (y - x) for x, y in zip(a, b)]
        return distance_between(fix, p), i + t, p

    start, position = line[0], 0
    parts = []
    for k, fix in enumerate(points[1:-1]):
        offset, end, p = min(projection(i, fix) for i in range(len(line) - 1))
        limit = SPARSE_OFFSET if offsets is None else offsets[k]
        if offset > limit or not position < end < len(line) - 1:
            return None
        parts.append([start, *line[int(position) + 1:ceil(end)], p])
        start, position = p, end
    parts.append([start, *line[int(position) + 1:]])
    return parts


@sensitive_variables()
def add_pause_paths(output, summary, segments, route):
    bridges = set(summary.get("_bridges", ()))
    for s in summary["movement"]:
        if not bridges or s["mode"] != "unknown" or s.get("doze_bridge"):
            continue
        n, a, b = s["segment"], s["from_index"], s["to_index"]
        if not all((n, i) in bridges for i in range(a, b)):
            continue
        fixes = segments[n][a:b + 1]
        points = [[p.latitude, p.longitude] for p in fixes]
        endpoints = [points[0], points[-1]]
        if not MAX_SAMPLE_STEP < distance_between(*endpoints) <= MAX_SPARSE_STEP:
            continue
        # A pause depresses average speed. Retain all upper speed limits.
        line = route(endpoints)
        if not line or not (parts := _split_pause(line, points)):
            continue
        if any(sum(distance_between(x, y) for x, y in pairwise(part)) >
               2.4 * (right.recorded_at - left.recorded_at).total_seconds()
               for part, (left, right) in zip(parts, pairwise(fixes))):
            continue
        output.setdefault("footEdges", {}).setdefault(str(n), {}).update(
            {str(i): part for i, part in enumerate(parts, a)}
        )
