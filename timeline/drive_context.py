"""Short car journeys bounded by Android events. Never add a diary fix."""
from bisect import bisect_left
from copy import copy
from datetime import timedelta
import json

from .location_diary import _distance
from .location_rests import _overlapping_rests
from .movement_routing import MAX_CONTEXT_SECONDS
from .parking import _window


# Activity recognition, Bluetooth and a GPS fix are delivered independently.
TRANSITION_TOLERANCE = timedelta(seconds=5)
BLUETOOTH_EXIT_WINDOW = timedelta(seconds=60)
NON_VEHICLE_ACTIVITY = {"walk_enter", "run_enter", "bike_enter", "still_enter", "other"}


def departure_index(owner, start, end, fingerprint):
    """A resumed stay can have a different session. Require its explicit next fix."""
    departures = {}
    for stay in _overlapping_rests(owner, start, end):
        if (stay.sensor != "wifi" or stay.reason != "disconnected" or not stay.after_id
                or not stay.poi_id or stay.poi_lat is None or stay.poi_lon is None
                or not 0 < (stay.poi_radius or 0) <= 150):
            continue
        key = stay.account_id, stay.after_id
        fingerprint.update(json.dumps([
            "departure", stay.account_id, str(stay.after_id), stay.started_at.isoformat(),
            stay.ended_at.isoformat(), stay.poi_lat, stay.poi_lon, stay.poi_radius,
        ]).encode())
        departures[key] = stay if key not in departures else None
    return departures


def _origin(first, entered, stay, previous):
    if not stay or entered < stay.started_at:
        return None
    if not -30 <= (stay.ended_at - entered).total_seconds() <= 120:
        return None
    if not -TRANSITION_TOLERANCE <= first.recorded_at - stay.ended_at <= timedelta(seconds=150):
        return None
    anchor = copy(first)
    anchor.recorded_at = entered
    anchor.latitude, anchor.longitude = stay.poi_lat, stay.poi_lon
    anchor.accuracy = min(35, stay.poi_radius)
    if (previous and previous.account_id == first.account_id and previous.session_id == first.session_id
            and previous.accuracy <= 15
            and -15 <= (previous.recorded_at - entered).total_seconds() <= 45
            and first.recorded_at - previous.recorded_at >= timedelta(seconds=1)
            and previous.recorded_at <= stay.ended_at and _distance(previous, anchor) <= stay.poi_radius):
        # A vehicle fix obtained during the WLAN pause is in its own segment.
        return previous
    distance = _distance(anchor, first)
    elapsed = (first.recorded_at - entered).total_seconds()
    if elapsed < 1 or not stay.poi_radius < distance <= 36 * elapsed:
        return None
    return anchor


def short_drives(segment, events, departures, classify, previous=None):
    """Only combine edges within one continuous segment and one bounded ride."""
    if len(segment) < 2:
        return
    times = [point.recorded_at for point in segment]
    relevant = _window(events, times[0] - timedelta(seconds=150), times[-1] + timedelta(seconds=60))
    entered = connected = None
    exits = [t for t, kind in relevant if kind == "vehicle_exit"]
    cursor = 0
    for when, kind in relevant:
        if kind == "bt_connected":
            connected = when
            continue
        if kind == "vehicle_enter":
            entered = when
            continue
        next_exit_index = bisect_left(exits, when)
        next_exit = exits[next_exit_index] if next_exit_index < len(exits) else None
        if kind in NON_VEHICLE_ACTIVITY:
            # Android can report the new activity just before the vehicle exit.
            if next_exit is None or next_exit - when > TRANSITION_TOLERANCE:
                entered = connected = None
            continue
        if kind == "bt_disconnected" and connected:
            if next_exit is not None and next_exit - when <= BLUETOOTH_EXIT_WINDOW:
                continue
        elif kind != "vehicle_exit" or not (entered or connected):
            continue
        start = entered or connected
        entered = connected = None
        if not 10 <= (when - start).total_seconds() <= MAX_CONTEXT_SECONDS:
            continue
        # Include a fresh fix just before the start and let the stop fix complete.
        left = bisect_left(times, start - timedelta(seconds=30))
        right = bisect_left(times, when)
        if right == len(times) or times[right] > when + timedelta(seconds=30):
            right -= 1
        if left < cursor or not 1 <= right - left <= 5:
            continue
        first, last = segment[left], segment[right]
        if abs((last.recorded_at - when).total_seconds()) > 60:
            continue
        support = segment[left:right + 1]
        if any(p.accuracy > 35 for p in support):
            continue
        if any(b - a < timedelta(seconds=1) for a, b in zip(times[left:right], times[left + 1:right + 1])):
            continue
        if not any(classify(a, b)[0] == "car" for a, b in zip(support, support[1:])):
            continue
        origin = None
        if left == 0 and len(support) < 6 and not first.missed and not first.after_exclusion:
            origin = _origin(first, start, departures.get((first.account_id, first.point_id)), previous)
        if origin is None and (first.recorded_at - start).total_seconds() > 45:
            continue
        cursor = right
        yield left, right, support, origin
