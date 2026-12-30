"""Identify a vehicle journey before interpreting individual GPS edges."""
from bisect import bisect_left, bisect_right
from datetime import timedelta
from itertools import pairwise

from .location_diary import _distance
from .movement_routing import MAX_DRIVE_POINTS, MAX_DRIVE_SECONDS, MAX_DRIVE_DISTANCE_M
from .parking import _window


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
    cursor = 0
    relevant = _window(events, times[0] - timedelta(seconds=60),
                       (bridge or segment[-1]).recorded_at + timedelta(seconds=60))
    for start, end in _windows(relevant, segment, times):
        if not 10 <= (end - start).total_seconds() <= MAX_DRIVE_SECONDS:
            continue
        left = max(cursor, bisect_left(times, start - timedelta(seconds=15)))
        right = bisect_right(times, end + timedelta(seconds=30)) - 1
        if right - left < 2 or times[left] > start + timedelta(seconds=45):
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
        if any(kind in {"bike_enter", "run_enter", "other"} or (
            kind == "walk_enter" and not any(abs((t - when).total_seconds()) <= 5 and k == "vehicle_exit"
                                             for t, k in relevant)
        ) for when, kind in _window(relevant, start, end - timedelta(seconds=5))):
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
                yield left, right, support, None
                cursor = right
