"""Identify a vehicle journey before interpreting individual GPS edges."""
from bisect import bisect_left, bisect_right
from datetime import timedelta
from itertools import pairwise

from .location_diary import _distance
from .movement_routing import MAX_DRIVE_POINTS, MAX_DRIVE_SECONDS, MAX_DRIVE_DISTANCE_M
from .parking import _window


def select_legs(size, candidates):
    """Best non-overlapping path. Each ordinary GPS edge is a zero-gain fallback.

    Vehicle identities are resolved by the paired observations before scoring.
    No path-dependent tag history or approximation of the optimum is needed.
    """
    incoming = [[] for _ in range(size)]
    for candidate in candidates:
        incoming[candidate[1]].append(candidate)
    scores = [0] * size
    chosen = [None] * size
    for right in range(1, size):
        scores[right] = scores[right - 1]
        for leg in incoming[right]:
            left, _, _, _, confidence, evidence = leg
            # Relative evidence per supported edge. A single vehicle transition
            # and its repeated samples count once, not as independent votes.
            weight = 2 if confidence == "high" else 1
            if evidence:
                weight = 3 + ("paired_audio" in evidence) + ("vehicle_activity" in evidence)
                weight += "parking_return" in evidence
            gain = scores[left] + weight * (right - left)
            if gain > scores[right]:
                scores[right], chosen[right] = gain, leg
    result = []
    cursor = size - 1
    while cursor > 0:
        if chosen[cursor] is None:
            cursor -= 1
        else:
            result.append(chosen[cursor])
            cursor = chosen[cursor][0]
    return reversed(result)


def _continued_motion(segment, times, left, right):
    # A second entry alone cannot distinguish an errand from an erroneous
    # exit at a traffic light. Look for actual travel during the interruption.
    first = bisect_left(times, left - timedelta(seconds=5))
    last = bisect_right(times, right + timedelta(seconds=5))
    for a, b in pairwise(segment[first:last]):
        seconds = (b.recorded_at - a.recorded_at).total_seconds()
        if _distance(a, b) - a.accuracy - b.accuracy >= max(100, 4 * seconds):
            return True
    return False


def _windows(events, segment, times):
    start = exit_at = walking = None
    for when, kind in events:
        if start is not None and exit_at and (
            when - exit_at > timedelta(minutes=4) or
            (walking and when - walking >= timedelta(minutes=1)) or
            kind in {"bt_connected", "bt_disconnected", "run_enter", "bike_enter"} or
            (kind == "vehicle_enter" and not _continued_motion(segment, times, exit_at, when))
        ):
            yield start, exit_at
            start = exit_at = walking = None
        if kind == "vehicle_enter":
            start = start or when
            exit_at = walking = None
        elif start is not None:
            if kind == "bt_disconnected":
                yield start, when
                start = exit_at = walking = None
            elif kind == "vehicle_exit":
                exit_at = exit_at or when
            elif kind == "walk_enter":
                walking = when
            elif kind == "walk_exit":
                walking = None
            elif kind in {"run_enter", "bike_enter"}:
                start = exit_at = walking = None
    if start and exit_at:
        yield start, exit_at


def journeys(segment, events, bridge):
    """Keep diary breaks hard. A confirmed Doze edge can finish a journey."""
    times = [p.recorded_at for p in segment]
    relevant = _window(events, times[0] - timedelta(seconds=60),
                       (bridge or segment[-1]).recorded_at + timedelta(seconds=60))
    vehicles = getattr(events, "vehicles", None)
    windows = [(a, b, None) for a, b in _windows(relevant, segment, times)]
    if vehicles:
        windows.extend((a, b, tag) for a, b, tag in vehicles.rides
                       if times[0] - timedelta(seconds=45) <= a <= times[-1])
    for start, end, tag in windows:
        if not 10 <= (end - start).total_seconds() <= MAX_DRIVE_SECONDS:
            continue
        left = bisect_left(times, start - timedelta(seconds=15))
        right = bisect_right(times, end + timedelta(seconds=30)) - 1
        if right <= left or times[left] > start + timedelta(seconds=45):
            continue
        vehicle_activity = not tag or any(k in {"vehicle_enter", "vehicle"}
                                         for _, k in _window(relevant, start - timedelta(seconds=30), end))
        if right - left == 1 and not (tag and vehicle_activity):
            continue
        # Use the first precise moving fix instead of a nearby, less precise
        # pre-entry sample in a parking lot. Never remove the raw observation.
        if (right - left >= 3 and times[left] < start and times[left + 1] <= start + timedelta(seconds=15)
                and segment[left].accuracy > 2 * segment[left + 1].accuracy
                and _distance(segment[left], segment[left + 1]) <= 20):
            left += 1
        if end - times[right] > timedelta(seconds=60):
            if not (bridge and right == len(times) - 1
                    and abs((bridge.recorded_at - end).total_seconds()) <= 60):
                continue
        support = segment[left:right + 1]
        if len(support) > MAX_DRIVE_POINTS or any(p.accuracy > 35 for p in support):
            continue
        active = _window(relevant, start, end - timedelta(seconds=5))
        if any(kind in {"bike_enter", "run_enter", "other"} for _, kind in active):
            continue
        # A connected stereo cannot turn a sustained walk into a drive.
        if any(not any(k == "vehicle_exit" for _, k in _window(
                relevant, when - timedelta(seconds=5), when + timedelta(seconds=5)))
                or (end - when >= timedelta(minutes=1) and not any(
                    k == "walk_exit" for _, k in _window(relevant, when, when + timedelta(seconds=60))))
                for when, kind in active if kind == "walk_enter"):
            continue
        elapsed = (times[right] - times[left]).total_seconds()
        if elapsed > MAX_DRIVE_SECONDS:
            continue
        length = 0
        moving = False
        for a, b in pairwise(support):
            seconds = (b.recorded_at - a.recorded_at).total_seconds()
            if not 1 <= seconds <= 300:
                break
            distance = _distance(a, b)
            length += distance
            moving |= distance - a.accuracy - b.accuracy >= max(100, 4 * seconds)
        else:
            if moving and 180 <= length <= MAX_DRIVE_DISTANCE_M:
                origin = vehicles.origin(start, tag, segment, left) if tag else None
                evidence = ["gps_motion"]
                if tag:
                    evidence.append("paired_audio")
                if vehicle_activity:
                    evidence.append("vehicle_activity")
                if origin:
                    evidence.append("parking_return")
                yield left, right, support, origin, "high", evidence
