"""Compare a short pedestrian route with the existing sparse diary geometry."""
from heapq import nsmallest
from itertools import pairwise

from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between
from .foot_match import MAX_OFFSET, MAX_SAMPLE_STEP, MAX_SPARSE_STEP


MAX_WINDOW_REQUESTS = 12
MAX_WINDOW_METERS = 800


def _length(path):
    return sum(distance_between(a, b) for a, b in pairwise(path))


def _windows(summary, segments, geometry):
    drives = {(s["segment"], i) for s in summary["movement"] if not s.get("doze_bridge")
              and (s.get("map_kind") == "drive" or s.get("parking_return"))
              for i in (s["from_index"], s["to_index"])}
    manual = summary.get("segmentWaypoints", {})
    for section in summary["movement"]:
        if section["mode"] != "foot" or section.get("doze_bridge"):
            continue
        n = section["segment"]
        edges = geometry.get("footEdges", {}).get(str(n), {})
        segment = segments[n]
        lo, hi = section["from_index"], section["to_index"]
        for start in range(lo, hi - 1):
            for end in range(start + 2, min(start + 4, hi) + 1):
                missing = sum(str(i) not in edges for i in range(start, end))
                if not missing or (n, start) in drives or (n, end) in drives:
                    continue
                fixes = segment[start:end + 1]
                if any(getattr(p, "missed", False) or getattr(p, "after_exclusion", False) for p in fixes[1:]):
                    continue
                if max(p.accuracy for p in fixes[1:-1]) < 10 or max(p.accuracy for p in fixes) > 25:
                    continue
                if manual and any(summary["points"][n][i]["id"] in manual for i in range(start, end)):
                    continue
                points = [[p.latitude, p.longitude] for p in fixes]
                if any(not 30 < (b.recorded_at - a.recorded_at).total_seconds() <= 240
                       for a, b in pairwise(fixes)):
                    continue
                if any(not MAX_SAMPLE_STEP < distance_between(a, b) <= MAX_SPARSE_STEP
                       for a, b in pairwise(points)):
                    continue
                # Preserve joins with already projected neighboring edges.
                if start > lo and str(start - 1) in edges:
                    points[0] = edges[str(start - 1)][-1]
                if end < hi and str(end) in edges:
                    points[-1] = edges[str(end)][0]
                chord = distance_between(points[0], points[-1])
                raw_length = _length(points)
                if not 0.65 * raw_length <= chord <= MAX_WINDOW_METERS:
                    continue
                # Prefer well localized endpoints around an uncertain middle.
                anchors = fixes[0].accuracy + fixes[-1].accuracy
                priority = (anchors - 3 * (end - start), -missing)
                yield priority, n, start, end, fixes, points, raw_length, missing


def _candidate(fixes, points, raw_length, missing, line):
    from .foot_display import _split_pause

    if not line or len(line) < 3 or line[0] != points[0] or line[-1] != points[-1]:
        return None
    length = _length(line)
    chord = distance_between(points[0], points[-1])
    # The routed line also includes the two short connectors to the fixes.
    # Bound their allowance by the uncertainty of the two ends.
    allowance = min(25, fixes[0].accuracy + fixes[-1].accuracy)
    if not 0.94 * raw_length <= length <= min(1.55 * chord + allowance, raw_length + 190):
        return None
    offsets = [min(60, max(MAX_OFFSET, 3.5 * p.accuracy)) for p in fixes[1:-1]]
    parts = _split_pause(line, points, offsets=offsets)
    if not parts:
        return None
    for part, (a, b) in zip(parts, pairwise(fixes)):
        seconds = (b.recorded_at - a.recorded_at).total_seconds()
        if not 0.45 <= _length(part) / seconds <= 2.4:
            return None
    # A missing edge costs 1.5. A fix at the edge of its uncertainty
    # envelope costs one. Penalize detours and changing already matched edges.
    error = sum((distance_between(p, part[-1]) / radius) ** 2
                for p, part, radius in zip(points[1:-1], parts, offsets))
    cost = error + abs(length / raw_length - 1) * 0.5 + 0.05 * (len(parts) - missing)
    gain = 1.5 * missing - cost
    if gain < 0.2:
        return None
    return gain, parts


@sensitive_variables()
def improve_windows(summary, segments, geometry, route):
    """Fill sparse gaps only, preserving original measurements and section boundaries."""
    windows = nsmallest(MAX_WINDOW_REQUESTS, _windows(summary, segments, geometry), key=lambda w: w[0])
    candidates = []
    for _, n, start, end, fixes, points, raw_length, missing in windows:
        line = route([points[0], points[-1]])
        result = _candidate(fixes, points, raw_length, missing, line)
        if result:
            gain, parts = result
            candidates.append((gain, n, start, end, parts))
    occupied = set()
    for _, n, start, end, parts in sorted(candidates, key=lambda item: -item[0]):
        if any((n, i) in occupied for i in range(start, end)):
            continue
        edges = geometry.setdefault("footEdges", {}).setdefault(str(n), {})
        for i, part in enumerate(parts, start):
            edges[str(i)] = part
            occupied.add((n, i))
