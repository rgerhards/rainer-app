"""Use activity timing only inside uninterrupted Android diary segments."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from copy import copy
from datetime import timedelta

from django.apps import apps

from .location_diary import _distance
from .vehicle_context import VehicleContext


class ActivityEvents(list):
    def __init__(self):
        super().__init__()
        self.vehicles = VehicleContext()


def activity_index(owner, start, end, fingerprint):
    event = apps.get_model("lunch", "PowerEvent")
    rows = event.objects.filter(
        account__user=owner, recorded_at__gte=start, recorded_at__lt=end,
        kind__in=event.ACTIVITY_KINDS | {"activity_sample", "bt_connected", "bt_disconnected"},
    ).order_by("recorded_at", "pk").values_list(
        "account_id", "session_id", "recorded_at", "kind", "elapsed_ms", "activity_elapsed_ms", "confidences", "bt_type", "bt_tag",
    )
    index = defaultdict(ActivityEvents)
    for account, session, timestamp, kind, elapsed, activity, scores, bt_type, tag in rows.iterator():
        if kind in event.BLUETOOTH_KINDS and bt_type != "car_audio":
            continue
        if activity is not None:
            lag = elapsed - activity
            if not 0 <= lag <= 120_000:
                continue
            timestamp -= timedelta(milliseconds=lag)
        if kind == "activity_sample":
            scores = scores or {}
            if scores.get("vehicle", 0) >= 75:
                kind = "vehicle"
            elif any(scores.get(key, 0) >= 75 for key in ("foot", "walk", "bike", "run", "still")):
                kind = "other"
            else:
                continue
        if kind in event.BLUETOOTH_KINDS:
            index[account, session].vehicles.add(timestamp, kind, tag)
            fingerprint.update(f"audio/{tag}|".encode())
        fingerprint.update(f"{account}/{session}/{timestamp.isoformat()}/{kind}|".encode())
        index[account, session].append((timestamp, kind))
    for events in index.values():
        events.sort()
    return index


def _window(events, start, end):
    return events[bisect_left(events, (start,)):bisect_right(events, (end, "~"))]


def _at(point, timestamp, parking=None):
    anchor = copy(point)
    anchor.recorded_at = timestamp
    if parking is not None:
        anchor.latitude, anchor.longitude, anchor.accuracy = parking.latitude, parking.longitude, parking.accuracy
    return anchor


def parking_legs(segment, events, classify, parked):
    """Yield disjoint index ranges with temporary routing anchors, never change measured fixes."""
    stops = {"vehicle_exit", "walk_enter", "bike_enter", "run_enter", "still_enter", "other"}
    key = segment[0].account_id, segment[0].session_id
    covered = -1
    for i, (a, b) in enumerate(zip(segment, segment[1:])):
        if i < covered or a.recorded_at >= b.recorded_at:
            continue
        if b.recorded_at - a.recorded_at > timedelta(minutes=5):
            continue
        interval = _window(events, a.recorded_at, b.recorded_at)
        enters = [t for t, kind in interval if kind == "vehicle_enter"]
        if enters:
            start = enters[-1]
            # An imprecise first fix can support a turn but cannot end the leg.
            j = i + 1 if b.accuracy <= 30 else i + 2
            prior = parked.pop(key, None)
            if j >= len(segment) or a.accuracy > 30 or b.recorded_at <= start:
                continue
            last = segment[j]
            if last.accuracy > 30 or not timedelta(seconds=10) <= last.recorded_at - start <= timedelta(minutes=5):
                continue
            if last.recorded_at < b.recorded_at or start - a.recorded_at > timedelta(seconds=150):
                continue
            driving = _window(events, start, last.recorded_at)
            if any(k in stops for _, k in driving):
                continue
            # A walk may contain a recording pause. Reuse only the position,
            # never draw or infer a driving interval across that pause.
            if prior and any(k == "vehicle_enter" and t < start for t, k in
                             _window(events, prior.recorded_at, start)):
                prior = None
            if prior and (_distance(prior, a) > min(60, prior.accuracy + a.accuracy + 20)
                          or start - prior.recorded_at > timedelta(hours=12)):
                prior = None
            if prior and getattr(events, "vehicles", None) and events.vehicles.conflicting_devices(
                    prior.recorded_at - timedelta(seconds=30), start):
                prior = None
            if prior is None and start - a.recorded_at > timedelta(seconds=30):
                continue
            anchor = _at(a, start, prior)
            if _distance(anchor, last) < 100:
                continue
            if not any(k == "vehicle" for _, k in driving) and not (
                j + 1 < len(segment) and classify(last, segment[j + 1])[0] == "car"
            ):
                continue
            covered = j
            yield i, j, [anchor, *segment[i + 1:j + 1]]
            continue

        # The last urban leg can be slow even after a clear high-speed section.
        if not i or max(a.accuracy, b.accuracy) > 30 or _distance(a, b) < 100:
            continue
        if classify(segment[i - 1], a)[0] != "car":
            continue
        if any(k in stops for _, k in interval):
            continue
        until = min(b.recorded_at + timedelta(seconds=100), segment[-1].recorded_at)
        if not any(k == "vehicle_exit" for _, k in _window(events, b.recorded_at, until)):
            continue
        if not any(k == "vehicle" and b.recorded_at - t <= timedelta(seconds=90) for t, k in interval):
            continue
        parked[key] = b
        if classify(a, b)[0] != "car":
            covered = i + 1
            yield i, covered, [a, b]
