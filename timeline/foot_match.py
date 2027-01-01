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
MAX_SPARSE_STEP = 400
SPARSE_OFFSET = 27
SPARSE_CORRIDOR = 48
SPARSE_ALTERNATE_SEPARATION = 3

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
        self._positions[start_id] = start
        self._positions[end_id] = end
        self._links[start_id].append((end_id, length, foot))
        self._links[end_id].append((start_id, length, foot))

    def _candidates(self, point, heading, max_offset, min_alignment):
        cell_x, cell_y = _cell(point)
        cells = ceil((max_offset + CELL_METERS / 4) / CELL_METERS)
        nearby = {
            segment
            for x in range(cell_x - cells, cell_x + cells + 1)
            for y in range(cell_y - cells, cell_y + cells + 1)
            for segment in self._grid.get((x, y), ())
        }
        for segment in nearby:
            fraction, position = _project(point, segment.start, segment.end)
            offset = _distance(point, position)
            if offset > max_offset:
                continue
            alignment = abs(_direction_cosine(*heading, segment.start, segment.end))
            if alignment < min_alignment:
                continue
            score = offset + 5 * (1 - alignment)
            yield _Candidate(segment, fraction, position, score)

    def _candidate(self, point, heading):
        candidates = list(self._candidates(point, heading, MAX_OFFSET, MIN_HEADING_COSINE))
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
            for neighbor, edge, foot in self._links[node]:
                if not foot:
                    continue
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

    def sparse_edges(self, points, *, intervals=None, parked_start=False, parked_end=False, accuracies=None):
        """Return display paths for locally unambiguous edges of a walking trace."""
        if not self._grid:
            return {}
        paths = {}
        ends = {}
        coordinates = [_coordinate(point) for point in points]

        def match_edge(index, bend=False):
            start, end = coordinates[index:index + 2]
            seconds = intervals[index] if intervals is not None else None
            if start is None or end is None or (intervals is not None and not seconds):
                return False
            raw_start, raw_end = self._to_meters(start), self._to_meters(end)
            distance = _distance(raw_start, raw_end)
            if not MAX_SAMPLE_STEP < distance <= MAX_SPARSE_STEP:
                return False
            result = self._sparse_edge(
                raw_start, raw_end, distance, seconds if bend else None,
                parked_start=parked_start and index == 0,
                parked_end=parked_end and index == len(coordinates) - 2,
            )
            if not result:
                return False
            route, first, last = result
            if seconds:
                line = [raw_start, *route, raw_end]
                if not 0.45 <= sum(_distance(a, b) for a, b in pairwise(line)) / seconds <= 2.4:
                    return False
            if bend:
                for neighbor, endpoint, side in ((index - 1, first, 1), (index + 1, last, 0)):
                    if neighbor in ends and _distance(ends[neighbor][side], endpoint) > MAX_OFFSET:
                        return False
            ends[index] = first, last
            paths[index] = [list(start), *map(self._to_coordinate, route), list(end)]
            return True

        for i in range(len(coordinates) - 1):
            match_edge(i)
        if intervals is not None:
            # Search inwards from independently verified edges around a gap.
            # Stop at an ambiguous join rather than guessing across it.
            for left, right in pairwise(sorted(paths)):
                if not 1 < right - left <= 6 or not all(intervals[left:right + 1]):
                    continue
                for order in (range(left + 1, right), range(right - 1, left, -1)):
                    for i in order:
                        if i in paths or not match_edge(i, bend=True):
                            break
        if accuracies is not None and intervals is not None and paths:
            self._join_walk(coordinates, intervals, accuracies, paths, parked_start, parked_end)
        return paths

    def _join_walk(self, points, intervals, accuracies, paths, parked_start, parked_end):
        """Fit one shared trail position per observation in a supported walk."""
        xy = [self._to_meters(p) if p else None for p in points]
        valid = [bool(seconds and a and b and MAX_SAMPLE_STEP < _distance(a, b) <= MAX_SPARSE_STEP)
                 for seconds, (a, b) in zip(intervals, pairwise(xy))]
        anchors = {}
        for i in range(1, len(points) - 1):
            if not (valid[i - 1] and valid[i]):
                continue
            # Use both headings. Only the very same OSM segment can join the
            # two sides. Nearby but unconnected crossings cannot form a turn.
            incoming = self._sparse_candidates(xy[i], (xy[i - 1], xy[i]), True)
            outgoing = self._sparse_candidates(xy[i], (xy[i], xy[i + 1]), True)
            costs = {c.segment: c.score for c in incoming if c.segment.foot}
            candidates = [c for c in outgoing if c.segment in costs
                          and _distance(xy[i], c.position) <= max(MAX_OFFSET, 1.5 * accuracies[i])]
            if candidates:
                anchors[i] = min(candidates, key=lambda c: (c.score + costs[c.segment], c.segment))

        routes = {}
        for i, allowed in enumerate(valid):
            if not allowed or not (i in anchors or i + 1 in anchors):
                continue
            a, b = xy[i:i + 2]
            result = self._sparse_edge(
                a, b, _distance(a, b), intervals[i], parked_start=parked_start and i == 0,
                parked_end=parked_end and i == len(valid) - 1,
                anchors=(anchors.get(i), anchors.get(i + 1)),
            )
            if result:
                routes[i] = result

        # A run must include an independently matched edge. A rejected edge
        # ends the run; raw positions remain fixed on both sides of any gap.
        for i in routes:
            if i - 1 in routes and i in anchors:
                continue
            last = i
            while last + 1 in routes and last + 1 in anchors:
                last += 1
            if last == i or not any(j in paths for j in range(i, last + 1)):
                continue
            joined = {}
            for j in range(i, last + 1):
                path = routes[j]
                start = xy[j] if j == i else path[0]
                end = xy[j + 1] if j == last else path[-1]
                line = [start, *self._trim_sparse(path, start, end), end]
                length = sum(_distance(a, b) for a, b in pairwise(line))
                if not 0.45 <= length / intervals[j] <= 2.4:
                    break
                joined[j] = list(map(self._to_coordinate, line))
            else:
                joined[i][0] = list(points[i])
                joined[last][-1] = list(points[last + 1])
                paths.update(joined)

    def window_path(self, pair):
        """A longer candidate for a group of fixes. The caller checks timing."""
        if self._origin is None:
            return None
        start, end = map(self._to_meters, pair)
        distance = _distance(start, end)
        if not MAX_SAMPLE_STEP < distance <= 800:
            return None
        result = self._sparse_edge(start, end, distance, window=True)
        if result:
            return [pair[0], *map(self._to_coordinate, result[0]), pair[1]]

    def _sparse_edge(self, start, end, distance, seconds=None, *, parked_start=False, parked_end=False,
                     anchors=None, window=False):
        heading = start, end
        bend = seconds is not None or window
        starts = self._sparse_candidates(start, heading, bend, parked_start)
        ends = self._sparse_candidates(end, heading, bend, parked_end)
        if not starts or not ends:
            return None

        def in_corridor(point):
            _, projection = _project(point, start, end)
            return _distance(point, projection) <= (min(150, distance) if bend else SPARSE_CORRIDOR)

        budget = min(distance * 1.23 + 14, distance + 65)
        if window:
            budget = distance * 1.55 + 55
        elif bend:
            budget = min(distance * 2.4, distance + 190, seconds * 2.4 + 30)
        first, last = anchors or (None, None)
        route = self._search_sparse([first] if first else starts, [last] if last else ends,
                                    heading, in_corridor, budget, bend=bend)
        if not route:
            return None
        score, path = route
        if bend and not window and not anchors and min(_distance(start, path[0]), _distance(end, path[-1])) > MAX_OFFSET:
            return None

        def deviates(point):
            # Nearby projections on adjacent edges can end a few metres
            # earlier or later along the same way. Compare the shared span.
            fraction, _ = _project(point, start, end)
            if min(fraction, 1 - fraction) * distance < min(25, distance / 6):
                return False
            return all(
                _distance(point, _project(point, a, b)[1]) >= SPARSE_ALTERNATE_SEPARATION
                for a, b in pairwise(path)
            )

        competitive_budget = min(budget, score + max(14, distance * 0.08))
        alternate = self._search_sparse(
            starts, ends, heading, in_corridor, competitive_budget, deviates=deviates, bend=bend,
        )
        if alternate is not None:
            return None

        if anchors:
            return path

        interior = self._trim_sparse(path, start, end)
        if not interior:
            return None
        display = [start, *interior, end]
        length = sum(_distance(a, b) for a, b in pairwise(display))
        limit = distance * 1.55 + 25 if window else distance * 1.2 + 5
        if seconds is not None:
            limit = min(distance * 2.3, seconds * 2.4)
        if length > limit:
            return None
        if not any(_distance(point, _project(point, start, end)[1]) >= 2 for point in interior):
            return None
        return interior, path[0], path[-1]

    def _sparse_candidates(self, point, heading, bend=False, parked=False):
        candidates = sorted(
            self._candidates(point, heading, SPARSE_OFFSET, 0 if bend else 0.45),
            key=lambda candidate: (candidate.score, candidate.segment),
        )
        if not candidates:
            return []
        best_score = candidates[0].score
        # A parking lane can be closer than the trailhead. Keep nearby trails
        # in contention, but retain the road as a veto in the alternative search.
        plausible = [candidate for candidate in candidates
                     if candidate.score <= best_score + 14 or (parked and candidate.segment.foot)]
        if len(plausible) > 24:
            return []
        return plausible

    def _search_sparse(self, starts, ends, heading, in_corridor, budget, *, deviates=None, bend=False):
        """Bounded search, normally forward only. False indicates search exhaustion."""
        origin, end = heading
        dx, dy = end[0] - origin[0], end[1] - origin[1]
        distance = _distance(origin, end)

        def advances(start, end):
            return bend or (dx * (end[0] - start[0]) + dy * (end[1] - start[1])) / distance >= -4

        def is_distinct(start, end):
            if deviates is None:
                return False
            midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
            return deviates(start) or deviates(midpoint) or deviates(end)

        def allowed(candidate):
            return candidate.segment.foot or deviates is not None

        ends_by_node = defaultdict(list)
        for candidate in ends:
            if allowed(candidate):
                for node, length in self._endpoints(candidate):
                    ends_by_node[node].append((length + candidate.score, candidate))

        queue = []
        costs = {}
        prior = {}
        start_positions = {}

        def enqueue(key, cost, previous, start_position=None):
            if cost <= budget and cost < costs.get(key, float("inf")):
                costs[key] = cost
                prior[key] = previous
                start_positions[key] = start_position
                heappush(queue, (cost, key))

        best = None
        best_score = budget
        for candidate in starts:
            if not allowed(candidate):
                continue
            position = candidate.position
            for other in ends:
                if candidate.segment != other.segment or not advances(position, other.position):
                    continue
                total = candidate.score + other.score + _distance(position, other.position)
                if total <= best_score and (deviates is None or is_distinct(position, other.position)):
                    best = [position, other.position]
                    best_score = total
            for node, length in self._endpoints(candidate):
                node_position = self._positions[node]
                if in_corridor(node_position) and advances(position, node_position):
                    distinct = is_distinct(position, node_position)
                    enqueue((node, distinct), length + candidate.score, None, position)

        examined = 0
        while queue:
            cost, key = heappop(queue)
            if cost > best_score:
                break
            if cost != costs[key]:
                continue
            examined += 1
            if examined > 600:
                return False
            node, distinct = key
            position = self._positions[node]
            for last_cost, last in ends_by_node[node]:
                total = cost + last_cost
                if total > best_score or not advances(position, last.position):
                    continue
                if deviates is not None and not (distinct or is_distinct(position, last.position)):
                    continue
                best_score = total
                path = [last.position, position]
                previous = key
                while prior[previous] is not None:
                    previous = prior[previous]
                    path.append(self._positions[previous[0]])
                path.append(start_positions[previous])
                best = path[::-1]
            for neighbor, length, foot in self._links[node]:
                if bend and prior[key] and neighbor == prior[key][0]:
                    continue
                if cost + length > best_score or (not foot and deviates is None):
                    continue
                target = self._positions[neighbor]
                if in_corridor(target) and advances(position, target):
                    different = distinct or is_distinct(position, target)
                    enqueue((neighbor, different), cost + length, key)

        return (best_score, best) if best is not None else None

    @staticmethod
    def _trim_sparse(path, raw_start, raw_end):
        distances = list(accumulate((_distance(a, b) for a, b in pairwise(path)), initial=0.0))
        length = distances[-1]
        lower = min(32, length / 4, 1.5 * _distance(path[0], raw_start))
        upper = length - min(32, length / 4, 1.5 * _distance(path[-1], raw_end))
        interior = []
        for index, (start, end) in enumerate(pairwise(path)):
            before, after = distances[index:index + 2]
            if after <= before or after < lower or before > upper:
                continue
            for offset in (max(before, lower), min(after, upper)):
                weight = (offset - before) / (after - before)
                point = tuple(a + weight * (b - a) for a, b in zip(start, end))
                if not interior or _distance(point, interior[-1]) >= 0.1:
                    interior.append(point)
        return [
            point for point in interior
            if _distance(point, raw_start) >= 0.5 and _distance(point, raw_end) >= 0.5
        ]
