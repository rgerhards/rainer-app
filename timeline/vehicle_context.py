"""Use matching car-audio observations to validate a return to a measured parking spot."""

from bisect import bisect_left, bisect_right
from copy import copy
from datetime import timedelta
from itertools import pairwise
from math import ceil

from .location_diary import MAX_GAP, _distance


DISCONNECT_CHATTER = timedelta(seconds=20)
PARKING_FIX_WINDOW = timedelta(seconds=20)
MAX_PARKING_TIME = timedelta(hours=2)
MAX_APPROACH_SECONDS = 180
MAX_FIRST_FIX_SECONDS = 30


class VehicleContext:
    """Track ordered car-audio edges for one recording session."""

    def __init__(self):
        self.rides = []
        self._active = {}
        self._events = []

    def add(self, timestamp, kind, tag):
        if not tag or kind not in {"bt_connected", "bt_disconnected"}:
            return
        if kind == "bt_connected" and tag in self._active:
            return
        if self._events and self._events[-1] == (timestamp, kind, tag):
            return
        if kind == "bt_connected":
            start = timestamp
            if self.rides and not self._active:
                previous_start, end, previous_tag = self.rides[-1]
                following = bisect_left(self._events, (end,))
                if (previous_tag == tag and timestamp - end <= DISCONNECT_CHATTER
                        and all(event_tag == tag for _, _, event_tag in self._events[following:])):
                    start = previous_start
                    self.rides.pop()
            conflicted = bool(self._active)
            for other, (other_start, _) in self._active.items():
                self._active[other] = other_start, True
            self._active[tag] = start, conflicted
        else:
            active = self._active.pop(tag, None)
            if active and not active[1] and active[0] < timestamp:
                self.rides.append((active[0], timestamp, tag))
        self._events.append((timestamp, kind, tag))

    def conflicting_devices(self, first, last):
        i = bisect_left(self._events, (first,))
        tags = set()
        for j in range(i, len(self._events)):
            when, _, tag = self._events[j]
            if when > last + timedelta(seconds=5):
                break
            tags.add(tag)
            if len(tags) > 1:
                return True
        return False

    def origin(self, start, tag, segment, left):
        """Return a routing anchor for the first fix at index left, when evidence agrees."""
        if not tag or not 1 <= left < len(segment):
            return None
        if self._active.get(tag) != (start, False) and not any(
                entered == start and ride_tag == tag for entered, _, ride_tag in self.rides):
            return None
        first, approach = segment[left], segment[left - 1]
        delay = (first.recorded_at - start).total_seconds()
        walking = (start - approach.recorded_at).total_seconds()
        if not 1 <= delay <= MAX_FIRST_FIX_SECONDS or not 1 <= walking <= MAX_APPROACH_SECONDS:
            return None
        previous = next((ride for ride in reversed(self.rides) if ride[1] < start), None)
        if previous is None:
            return None
        _, parked_at, parked_tag = previous
        if parked_tag != tag or not timedelta(minutes=3) <= start - parked_at <= MAX_PARKING_TIME:
            return None
        event_index = bisect_left(self._events, (parked_at,))
        for timestamp, kind, event_tag in self._events[event_index:]:
            if timestamp > start:
                break
            if event_tag != tag or (parked_at < timestamp < start and kind == "bt_connected"):
                return None

        lo = bisect_left(segment, parked_at - PARKING_FIX_WINDOW, 0, left, key=lambda p: p.recorded_at)
        hi = bisect_right(segment, parked_at + PARKING_FIX_WINDOW, lo, left, key=lambda p: p.recorded_at)
        nearby = [i for i in range(lo, hi) if 0 < segment[i].accuracy <= 15]
        if not nearby:
            return None
        parked_index = min(nearby, key=lambda i: abs(segment[i].recorded_at - parked_at))
        parked = segment[parked_index]
        walk = segment[parked_index:left]
        if (len(walk) < 3 or approach.accuracy > 25 or first.accuracy > 25
                or any(p.account_id != parked.account_id or p.session_id != parked.session_id
                       or not 0 < p.accuracy <= 35 or p.missed or p.after_exclusion
                       for p in [*walk, first])):
            return None
        for a, b in pairwise(walk):
            elapsed = b.recorded_at - a.recorded_at
            if (not timedelta(0) < elapsed <= MAX_GAP
                    or _distance(a, b) > elapsed.total_seconds() * 3 + a.accuracy + b.accuracy):
                return None
        if _distance(parked, approach) > min(80, 2 * walking + approach.accuracy):
            return None
        if not any(_distance(parked, p) - parked.accuracy - p.accuracy >= 120 for p in walk[1:-1]):
            return None
        if not 30 <= _distance(parked, first) <= min(600, 36 * delay + first.accuracy):
            return None
        anchor = copy(parked)
        anchor.recorded_at = start
        hours = (start - parked.recorded_at).total_seconds() / 3600
        anchor.accuracy = parked.accuracy + ceil(8 * hours)
        anchor.parking_return = True
        return anchor
