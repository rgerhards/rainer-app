"""Conservative display-only matching against a local OSM extract."""
from collections import defaultdict
from dataclasses import dataclass
from heapq import heapify, heappop, heappush
from itertools import accumulate, pairwise
from math import ceil, cos, floor, hypot, isfinite, radians
from typing import NamedTuple

CELL_METERS = 24
METERS_PER_DEGREE = 111_195
MAX_OFFSET = 12
MAX_SAMPLE_STEP = 35
MIN_RUN_POINTS = 5
MIN_RUN_SPAN = 32
HEADING_BASELINE = 7
HEADING_WINDOW = 12
MIN_HEADING_COSINE = 0.72
AMBIGUITY_MARGIN = 4
DISTINCT_ALIGNMENT = 3
TRANSITION_CORRIDOR = 4
TAPER_METERS = 18

FOOT_HIGHWAYS = {"footway", "path", "pedestrian", "steps", "track"}
ROAD_HIGHWAYS = {
    "bridleway", "cycleway", "living_street", "primary", "primary_link",
    "residential", "secondary", "secondary_link", "service", "tertiary",
    "tertiary_link", "trunk", "trunk_link", "unclassified",
}
ALLOWED_FOOT = {"yes", "designated", "permissive"}
RESTRICTED_ACCESS = {"no", "private", "customers", "destination", "permit"}


class _Segment(NamedTuple):
    start_node: int
    end_node: int
    start: tuple[float, float]
    end: tuple[float, float]
    length: float
    foot: bool


@dataclass(frozen=True, slots=True)
class _Candidate:
    segment: _Segment
    fraction: float
    position: tuple[float, float]
    score: float


def _coordinate(point):
    if not isinstance(point, (list, tuple)) or len(point) != 2:
        return None
    lat, lon = point
    if all(isinstance(value, (int, float)) and isfinite(value) for value in (lat, lon)):
        if abs(lat) <= 85 and abs(lon) <= 180:
            return lat, lon
    return None


def _geometry(point):
    if isinstance(point, dict):
        return _coordinate((point.get("lat"), point.get("lon")))
    return None


def _cell(point):
    return floor(point[0] / CELL_METERS), floor(point[1] / CELL_METERS)


def _distance(start, end):
    return hypot(end[0] - start[0], end[1] - start[1])


def _project(point, start, end):
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length_squared = dx * dx + dy * dy
    dot = (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    fraction = min(1.0, max(0.0, dot / length_squared)) if length_squared else 0.0
    return fraction, (start[0] + fraction * dx, start[1] + fraction * dy)


def _direction_cosine(start_a, end_a, start_b, end_b):
    dot = ((end_a[0] - start_a[0]) * (end_b[0] - start_b[0])
           + (end_a[1] - start_a[1]) * (end_b[1] - start_b[1]))
    lengths = _distance(start_a, end_a) * _distance(start_b, end_b)
    return dot / lengths if lengths else 0.0


def _highway_role(tags):
    highway = tags.get("highway")
    if highway not in FOOT_HIGHWAYS | ROAD_HIGHWAYS or tags.get("area") == "yes":
        return None
    foot = tags.get("foot")
    if foot in RESTRICTED_ACCESS or tags.get("indoor") == "yes":
        return None
    if tags.get("access") in RESTRICTED_ACCESS and foot not in ALLOWED_FOOT:
        return None
    return highway in FOOT_HIGHWAYS or (
        highway in {"bridleway", "cycleway"} and foot in ALLOWED_FOOT
    )


class FootIndex:
    """Match one independently identified walking segment without I/O.

    Expected input is an Overpass response with way geometry and OSM node IDs.
    OSM node identity establishes connectivity. Regular streets can veto an
    ambiguous match when present in the extract, even though they cannot be
    selected as snap targets.
    """

    def __init__(self, data):
        self._grid = defaultdict(list)
        self._links = defaultdict(list)
        self._positions = {}
        self._origin = None
        self._longitude_scale = None
        for way in data.get("elements", ()):
            if not isinstance(way, dict) or way.get("type") != "way":
                continue
            tags = way.get("tags")
            if not isinstance(tags, dict):
                continue
            foot = _highway_role(tags)
            nodes = way.get("nodes")
            geometry = way.get("geometry")
            if foot is None or not isinstance(nodes, list) or not isinstance(geometry, list):
                continue
            if len(nodes) != len(geometry):
                continue
            vertices = zip(nodes, map(_geometry, geometry))
            for (start_id, start), (end_id, end) in pairwise(vertices):
                if start is None or end is None or type(start_id) is not int or type(end_id) is not int:
                    continue
                self._add_segment(start_id, end_id, start, end, foot)

    def _to_meters(self, point):
        return (
            (point[1] - self._origin[1]) * self._longitude_scale,
            (point[0] - self._origin[0]) * METERS_PER_DEGREE,
        )

    def _to_coordinate(self, point):
        return [
            round(self._origin[0] + point[1] / METERS_PER_DEGREE, 7),
            round(self._origin[1] + point[0] / self._longitude_scale, 7),
        ]

    def _add_segment(self, start_id, end_id, start, end, foot):
        if self._origin is None:
            self._origin = start
            self._longitude_scale = cos(radians(start[0])) * METERS_PER_DEGREE
        start = self._to_meters(start)
        end = self._to_meters(end)
        length = _distance(start, end)
        if not 0.1 <= length <= 10_000:
            return
        segment = _Segment(start_id, end_id, start, end, length, foot)
        x_step = end[0] - start[0]
        y_step = end[1] - start[1]
        steps = ceil(length / (CELL_METERS / 2))
        cells = {
            _cell((start[0] + x_step * part / steps, start[1] + y_step * part / steps))
            for part in range(steps + 1)
        }
        for cell in cells:
            self._grid[cell].append(segment)
        if foot:
            self._positions[start_id] = start
            self._positions[end_id] = end
            self._links[start_id].append((end_id, length))
            self._links[end_id].append((start_id, length))

    def _candidate(self, point, heading):
        cell_x, cell_y = _cell(point)
        nearby = {
            segment
            for x in range(cell_x - 1, cell_x + 2)
            for y in range(cell_y - 1, cell_y + 2)
            for segment in self._grid.get((x, y), ())
        }
        candidates = []
        for segment in nearby:
            fraction, position = _project(point, segment.start, segment.end)
            offset = _distance(point, position)
            if offset > MAX_OFFSET:
                continue
            alignment = abs(_direction_cosine(*heading, segment.start, segment.end))
            if alignment < MIN_HEADING_COSINE:
                continue
            score = offset + 5 * (1 - alignment)
            candidates.append(_Candidate(segment, fraction, position, score))

        foot_candidates = [candidate for candidate in candidates if candidate.segment.foot]
        if not foot_candidates:
            return None
        best = min(foot_candidates, key=lambda candidate: (candidate.score, candidate.segment))
        for candidate in candidates:
            if not candidate.segment.foot and candidate.score <= best.score:
                return None
            if candidate.score <= best.score + AMBIGUITY_MARGIN and self._distinct(best, candidate):
                return None
        return best

    @staticmethod
    def _distinct(best, candidate):
        if _distance(best.position, candidate.position) < DISTINCT_ALIGNMENT:
            return False
        # Ignore collinear endpoints of neighboring segments when testing
        # ambiguity. Connectivity is evaluated separately using OSM nodes.
        a, b = best.segment, candidate.segment
        parallel = abs(_direction_cosine(a.start, a.end, b.start, b.end)) >= 0.98
        along = _direction_cosine(a.start, a.end, best.position, candidate.position)
        cross_track = _distance(best.position, candidate.position) * (max(0.0, 1 - along * along) ** 0.5)
        return not (parallel and cross_track < 0.5)

    @staticmethod
    def _endpoints(candidate):
        segment = candidate.segment
        return (
            (segment.start_node, candidate.fraction * segment.length),
            (segment.end_node, (1 - candidate.fraction) * segment.length),
        )

    def _connected(self, before, after, raw_before, raw_after):
        raw_step = _distance(raw_before, raw_after)
        separation = _distance(before.position, after.position)
        limit = raw_step * 1.35 + 3
        if separation > limit:
            return False
        if raw_step >= 3 and separation >= 3 and _direction_cosine(
            raw_before, raw_after, before.position, after.position
        ) < 0.65:
            return False
        if before.segment == after.segment:
            return True

        # Any intermediate OSM vertex must agree with the chord that this
        # display will draw between the projected observations.
        def allowed(node):
            position = self._positions[node]
            _, projection = _project(position, before.position, after.position)
            return _distance(position, projection) <= TRANSITION_CORRIDOR

        targets = dict(self._endpoints(after))
        frontier = [
            (length, node) for node, length in self._endpoints(before)
            if length <= limit and allowed(node)
        ]
        visited = set()
        heapify(frontier)
        while frontier:
            length, node = heappop(frontier)
            if node in visited:
                continue
            visited.add(node)
            if node in targets and length + targets[node] <= limit:
                return True
            for neighbor, edge in self._links[node]:
                full_length = length + edge
                if neighbor not in visited and full_length <= limit and allowed(neighbor):
                    heappush(frontier, (full_length, neighbor))
        return False

    def _apply_run(self, result, raw_xy, run):
        if len(run) < MIN_RUN_POINTS:
            return
        first, last = run[0][0], run[-1][0]
        if _distance(raw_xy[first], raw_xy[last]) < MIN_RUN_SPAN:
            return
        if sum(_distance(raw_xy[index], candidate.position) for index, candidate in run) > 8 * len(run):
            return
        original = raw_xy[first:last + 1]
        steps = [_distance(start, end) for start, end in pairwise(original)]
        traveled = list(accumulate(steps, initial=0.0))
        length = traveled[-1]
        adjusted = []
        # Fade the displacement back to the original geometry before the
        # ends of a run instead of creating a lateral jump at either boundary.
        for distance, raw, (_, candidate) in zip(traveled, original, run):
            weight = min(distance, length - distance, TAPER_METERS) / TAPER_METERS
            adjusted.append(tuple(
                coordinate + (target - coordinate) * weight
                for coordinate, target in zip(raw, candidate.position)
            ))
        adjusted_steps = [_distance(start, end) for start, end in pairwise(adjusted)]
        if any(new > 1.4 * raw + 1.5 for raw, new in zip(steps, adjusted_steps)):
            return
        adjusted_length = sum(adjusted_steps)
        if not 0.35 * length <= adjusted_length <= max(1.12 * length, length + 3):
            return
        for index, point in enumerate(adjusted[1:-1], start=first + 1):
            result[index] = self._to_coordinate(point)

    def _heading(self, raw_xy, index, start, stop):
        point = raw_xy[index]
        left, right = index, index
        while left > max(start, index - HEADING_WINDOW) and _distance(raw_xy[left], point) < HEADING_BASELINE:
            left -= 1
        while right < min(stop - 1, index + HEADING_WINDOW) and _distance(raw_xy[right], point) < HEADING_BASELINE:
            right += 1
        return raw_xy[left], raw_xy[right]

    def _match_block(self, result, raw_xy, start, stop):
        run = []
        for index in range(start, stop):
            point = raw_xy[index]
            heading = self._heading(raw_xy, index, start, stop)
            candidate = None
            if _distance(*heading) >= HEADING_BASELINE:
                candidate = self._candidate(point, heading)
            if run and (
                candidate is None
                or not self._connected(
                    run[-1][1], candidate, raw_xy[run[-1][0]], point
                )
            ):
                self._apply_run(result, raw_xy, run)
                run = []
            if candidate is not None:
                run.append((index, candidate))
        self._apply_run(result, raw_xy, run)

    def match(self, points):
        """Return a separate list with the same observations and order."""
        result = list(points)
        if not self._grid or len(result) < MIN_RUN_POINTS:
            return result
        coordinates = [_coordinate(point) for point in result]
        raw_xy = [self._to_meters(point) if point is not None else None for point in coordinates]
        start = 0
        for index, point in enumerate(raw_xy):
            if point is None or (
                index > start and _distance(raw_xy[index - 1], point) > MAX_SAMPLE_STEP
            ):
                self._match_block(result, raw_xy, start, index)
                start = index + (point is None)
        self._match_block(result, raw_xy, start, len(raw_xy))
        return result
