"""Short car journeys bounded by Android events. Never add a diary fix."""
from bisect import bisect_left
from copy import copy
from datetime import timedelta
import json

from .location_diary import _distance
from .location_rests import _overlapping_rests
from .movement_routing import MAX_CONTEXT_POINTS, MAX_CONTEXT_SECONDS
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


def _return_to_car(walk, start, classify):
    """Reuse a measured parking position only after a continuous walk back to it."""
    if len(walk) < 4:
        return None
    parked, approach, first = walk[0], walk[-2], walk[-1]
    delay = (first.recorded_at - start).total_seconds()
    walking = (start - approach.recorded_at).total_seconds()
    if (not 1 <= delay <= 30 or not 1 <= walking <= 240
            or not timedelta(minutes=3) <= start - parked.recorded_at <= timedelta(hours=4)
            or max(parked.accuracy, first.accuracy) > 15 or approach.accuracy > 25
            or not 20 <= _distance(parked, first) <= min(100, 20 * delay)
            or _distance(parked, approach) > min(50, walking * 2.4)
            or not all(classify(a, b)[0] == "foot" for a, b in zip(walk, walk[1:]))
            or not any(_distance(parked, p) >= 150 for p in walk)):
        return None
    anchor = copy(parked)
    anchor.recorded_at = start
    anchor.parking_return = True
    return anchor


def _interrupted_drive(segment, times, events, resumed, cursor, classify):
    """Recover a slow departure only when fixes corroborate both vehicle transitions."""
    recent = _window(events, resumed - timedelta(seconds=300), resumed)
    exits = [t for t, k in recent if k == "vehicle_exit"]
    if not exits or resumed - exits[-1] > timedelta(minutes=4):
        return
    stopped = exits[-1]
    if not any(k == "vehicle_enter" and stopped - timedelta(seconds=60) <= t < stopped
               for t, k in recent):
        return
    walking = None
    for when, kind in recent:
        if when < stopped - TRANSITION_TOLERANCE:
            continue
        if kind in {"bt_disconnected", "bike_enter", "run_enter", "other"}:
            return
        if kind == "walk_enter":
            walking = walking or when
        if kind == "walk_exit" and walking:
            if when - walking >= timedelta(minutes=1):
                return
            walking = None
    if walking:
        return
    left = max(cursor, bisect_left(times, stopped - timedelta(seconds=5)))
    right = bisect_left(times, resumed - timedelta(seconds=5))
    if not 2 <= right - left < MAX_CONTEXT_POINTS or right >= len(times):
        return
    if times[left] > stopped + timedelta(seconds=15) or times[right] > resumed + timedelta(seconds=15):
        return
    points = segment[left:right + 1]
    if any(p.accuracy > 25 or p.missed or p.after_exclusion for p in points):
        return
    # A slow first leg is credible if even its lower speed exceeds walking
    # and the last leg is independently classified as motor traffic.
    for a, b in zip(points, points[1:]):
        seconds = (b.recorded_at - a.recorded_at).total_seconds()
        if seconds < 1 or _distance(a, b) - a.accuracy - b.accuracy < 3 * seconds:
            return
    if classify(points[-2], points[-1])[0] == "car":
        return left, right, points, None


def short_drives(segment, events, departures, classify, previous=None):
    """Only combine edges within one continuous segment and one bounded ride."""
    if len(segment) < 2:
        return
    times = [point.recorded_at for point in segment]
    relevant = _window(events, times[0] - timedelta(seconds=150), times[-1] + timedelta(seconds=60))
    entered = connected = None
    early_still = False
    exits = [t for t, kind in relevant if kind == "vehicle_exit"]
    cursor = 0
    for when, kind in relevant:
        if kind == "bt_connected":
            connected = when
            early_still = False
            continue
        if kind == "vehicle_enter":
            recovered = _interrupted_drive(segment, times, relevant, when, cursor, classify)
            if recovered:
                cursor = recovered[1]
                yield recovered
                # Keep the confirmed continuation together even if individual
                # GPS edges have different confidence levels. Stop at the next
                # activity change or a real diary boundary.
                end = cursor
                while end + 1 < len(times) and end - cursor < MAX_CONTEXT_POINTS - 1:
                    a, b = segment[end], segment[end + 1]
                    if (times[end + 1] - times[cursor] > timedelta(seconds=MAX_CONTEXT_SECONDS)
                            or max(a.accuracy, b.accuracy) > 35
                            or classify(a, b)[0] != "car"
                            or any(k in NON_VEHICLE_ACTIVITY | {"vehicle_exit", "bt_disconnected"}
                                   for _, k in _window(relevant, times[end], times[end + 1]))):
                        break
                    end += 1
                if end - cursor >= 2:
                    yield cursor, end, segment[cursor:end + 1], None
                    cursor = end
            entered = when
            continue
        next_exit_index = bisect_left(exits, when)
        next_exit = exits[next_exit_index] if next_exit_index < len(exits) else None
        if kind in NON_VEHICLE_ACTIVITY:
            # A brief stop at the house can outlast the connection to car audio.
            # Only keep this tentative start for a separately corroborated departure.
            if kind == "still_enter" and connected and when - connected <= timedelta(seconds=30):
                entered = None
                early_still = True
                continue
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
        audio_trip = connected is not None and kind == "bt_disconnected"
        needs_confirmation = early_still and not entered
        entered = connected = None
        early_still = False
        if not 10 <= (when - start).total_seconds() <= MAX_CONTEXT_SECONDS:
            continue
        # Include a fresh fix just before the start and let the stop fix complete.
        left = bisect_left(times, start - timedelta(seconds=30))
        right = bisect_left(times, when)
        if right == len(times) or times[right] > when + timedelta(seconds=30):
            right -= 1
        if left < cursor or not 1 <= right - left < MAX_CONTEXT_POINTS:
            continue
        first, last = segment[left], segment[right]
        if abs((last.recorded_at - when).total_seconds()) > 60:
            continue
        support = segment[left:right + 1]
        if any(p.accuracy > 35 for p in support):
            continue
        if any(b - a < timedelta(seconds=1) for a, b in zip(times[left:right], times[left + 1:right + 1])):
            continue
        origin = None
        if left == 0 and len(support) < MAX_CONTEXT_POINTS and not first.missed and not first.after_exclusion:
            origin = _origin(first, start, departures.get((first.account_id, first.point_id)), previous)
        if origin is None and (first.recorded_at - start).total_seconds() > 45:
            continue
        if needs_confirmation or not any(classify(a, b)[0] == "car" for a, b in zip(support, support[1:])):
            # A linked Wi-Fi exit, a fresh measured origin and matching car-audio
            # boundaries can confirm slow urban travel. Never relax GPS-only trips.
            seconds = (last.recorded_at - first.recorded_at).total_seconds()
            displacement = _distance(first, last) - first.accuracy - last.accuracy
            if not (audio_trip and previous is not None and origin is previous
                    and abs((last.recorded_at - when).total_seconds()) <= 30
                    and _distance(previous, first) <= 100 and displacement >= max(300, seconds * 4)):
                continue
        if cursor and len(support) < MAX_CONTEXT_POINTS and not (
                getattr(events, "vehicles", None) and events.vehicles.conflicting_devices(
                    segment[cursor].recorded_at - timedelta(seconds=30), start)):
            origin = _return_to_car(segment[cursor:left + 1], start, classify)
        cursor = right
        yield left, right, support, origin
