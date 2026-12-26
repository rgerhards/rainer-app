"""Reconcile local movement observations without adding parallel recordings."""
from collections import defaultdict
from dataclasses import dataclass, replace
from math import cos, hypot, radians

from django.views.decorators.debug import sensitive_variables


@dataclass(frozen=True)
class Interval:
    start: int  # UTC milliseconds
    end: int
    meters: float
    mode: str
    source: str
    points: tuple = ()
    activity_id: str = ""

    @property
    def is_tour(self):
        # A recorded walk is a tour too. Passive everyday walking is not.
        return self.mode in ("hike", "tour") or (
            self.mode == "walk" and self.source in {"health_gps", "health", "track"}
        )

    @property
    def duration(self):
        return self.end - self.start


# The normalized GPS exercise takes precedence over passive estimates.
PRIORITY = {"health_gps": 0, "track": 1, "diary": 2, "google": 3, "health": 4}
BUCKET = 15 * 60_000
MAX_SHIFT = 10 * 60_000


def _buckets(item):
    return range(item.start // BUCKET, (item.end - 1) // BUCKET + 1)


@sensitive_variables()
def _project(points, origin):
    lat, lon = origin
    scale = cos(radians(lat)) * 111195
    return [(((x - lon + 180) % 360 - 180) * scale, (y - lat) * 111195) for y, x in points]


@sensitive_variables()
def _aligned(part, route):
    """Match ordered waypoints against the reference polyline, allowing different sampling rates."""
    origin = route.points[0]
    line = _project(route.points, origin)
    edges = []
    distance = 0
    for (x, y), (u, v) in zip(line, line[1:]):
        dx, dy = u - x, v - y
        length = hypot(dx, dy)
        if length:
            edges.append((x, y, dx / length, dy / length, length, distance))
            distance += length
    if not edges:
        return None

    # Compare interior points too: an identical start and finish can describe
    # completely different loops. Avoid treating a single crossing as a match.
    tolerance = min(90, max(20, part.meters * .08))
    progress = None
    hits = 0
    for px, py in _project(part.points, origin):
        best = None
        for x, y, dx, dy, length, offset in edges:
            along = min(length, max(0, (px - x) * dx + (py - y) * dy))
            position = offset + along
            if progress is not None and position < progress - 10:
                continue
            gap = hypot(px - x - along * dx, py - y - along * dy)
            if gap <= tolerance and (best is None or gap < best[0]):
                best = (gap, position)
        if best is not None:
            if progress is None:
                first = best[1]
            progress = best[1] if progress is None else max(progress, best[1])
            hits += 1
    if hits < .75 * len(part.points) or progress is None or progress - first < min(part.meters, distance) * .5:
        return None
    return first / distance, progress / distance


def _coverage(item, reference):
    """Fractional span covered by an earlier observation, and whether it is estimated."""
    start = max(item.start, reference.start)
    end = min(item.end, reference.end)
    overlap = end - start
    if overlap <= 0 or (item.activity_id and item.activity_id == reference.activity_id):
        return None
    shorter = min(item.duration, reference.duration)
    shift = max(abs(item.start - reference.start), abs(item.end - reference.end))
    if overlap < .5 * shorter and shift > MAX_SHIFT:
        return None
    conflict = "car" in (item.mode, reference.mode) and bool({"walk", "hike"} & {item.mode, reference.mode})
    if min(len(item.points), len(reference.points)) < 2:
        # Keep a time-only estimate separate from confirmed spatial matches.
        if conflict or overlap < .8 * shorter:
            return None
        return (start - item.start) / item.duration, (end - item.start) / item.duration, True

    part, route = sorted((item, reference), key=lambda r: r.meters)
    span = _aligned(part, route)
    if span is None:
        return None
    sparse = len(part.points) == 2 and part.meters > 500
    if sparse and overlap < .8 * shorter:
        return None
    if part.meters >= .8 * route.meters:
        if not sparse and not _aligned(route, part):
            return None
        return 0, 1, sparse or conflict
    if part is item:
        return 0, 1, sparse
    return *span, sparse or conflict


def _covered(spans):
    """Union, since two references can cover the same part of a longer track."""
    total = right = 0
    for start, end in sorted(spans):
        total += max(0, end - max(right, start))
        right = max(right, end)
    return min(total, 1)


@sensitive_variables()
def reconcile(intervals):
    """Count only unmatched portions, keeping full paths for subsequent comparisons."""
    accepted, references = [], []
    index = defaultdict(list)
    uncertain = False
    duplicates = 0
    ordered = sorted(intervals, key=lambda x: (PRIORITY[x.source], x.mode != "hike", -x.meters, x.start))
    comparisons = 0
    for item in ordered:
        if item.duration <= 0 or item.duration > 7 * 86400000:
            uncertain = True
            continue
        candidates = sorted({i for bucket in _buckets(item) for i in index[bucket]})
        spans = []
        matched = False
        for i in candidates:
            comparisons += 1
            if comparisons > 5000:
                return accepted, duplicates, True
            coverage = _coverage(item, references[i])
            if coverage is None:
                continue
            start, end, estimated = coverage
            # Preserve the exercise label when a passive source supplies the
            # distance. A short workout cannot turn a whole day into a tour.
            ref = references[i]
            overlap = min(item.end, ref.end) - max(item.start, ref.start)
            if item.is_tour and ref.mode == "walk" and not ref.is_tour and overlap >= .8 * ref.duration:
                accepted[i] = replace(accepted[i], mode="tour")
            uncertain |= estimated
            matched |= not estimated
            spans.append((start, end))
            if end - start >= .8:
                break
        duplicates += int(matched)
        covered = _covered(spans)
        if covered >= .8:
            continue
        for bucket in _buckets(item):
            index[bucket].append(len(references))
        references.append(item)
        uncertain |= covered > 0
        accepted.append(replace(item, meters=item.meters * (1 - covered)))
    return accepted, duplicates, uncertain
