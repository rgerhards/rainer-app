"""Display-only evidence for slow intervals within one Android walk."""
from collections import defaultdict
from datetime import timedelta
from itertools import pairwise

from django.apps import apps
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between
from .health_fallback import timed_health_segments
from .location_diary import _distance


def _candidates(summary, segments):
    sections = summary["movement"]
    for left, gap, right in zip(sections, sections[1:], sections[2:]):
        if (left["mode"], gap["mode"], right["mode"]) != ("foot", "unknown", "foot"):
            continue
        n = gap.get("segment")
        if n is None or left.get("segment") != n or right.get("segment") != n:
            continue
        start, end = gap["from_index"], gap["to_index"]
        if left["to_index"] != start or right["from_index"] != end:
            continue
        points = segments[n][start:end + 1]
        first, last = points[0], points[-1]
        if not first.session_id or last.recorded_at - first.recorded_at > timedelta(minutes=10):
            continue
        if any(p.session_id != first.session_id or p.account_id != first.account_id or p.accuracy > 25
               for p in points):
            continue
        if any(p.missed or getattr(p, "after_exclusion", False) for p in points[1:]):
            continue
        if any(str(p.point_id) in summary["segmentWaypoints"] for p in points[:-1]):
            continue
        length = 0
        for a, b in pairwise(points):
            seconds = (b.recorded_at - a.recorded_at).total_seconds()
            step = _distance(a, b)
            uncertainty = a.accuracy + b.accuracy
            if not (30 < seconds <= 240 and max(35, uncertainty) < step < 0.45 * seconds + uncertainty
                    and step + uncertainty <= 2.4 * seconds):
                break
            length += step
        else:
            # Reject stationary scatter and paths doubling back on themselves.
            if length <= 200 and _distance(first, last) >= 0.65 * length:
                yield n, start, points


def _telemetry(owner, start, end):
    measurements = defaultdict(list)
    conflicts = defaultdict(list)
    # A fix can precede the end of its measurement by several seconds.
    rows = apps.get_model("lunch", "LocationMeasurement").objects.filter(
        account__user=owner, recorded_at__range=(start, end + timedelta(seconds=30)),
    ).only("account_id", "session_id", "point_id", "recorded_at", "mode", "trigger", "result",
           "missed_intervals", "idle_mode", "end_idle_mode", "interval_s")
    for row in rows.iterator():
        measurements[row.account_id, row.session_id].append(row)
    events = apps.get_model("lunch", "PowerEvent").objects.filter(
        account__user=owner, recorded_at__range=(start, end + timedelta(minutes=2)),
        kind__in=("vehicle_enter", "vehicle_exit", "bike_enter", "bike_exit", "activity_sample",
                  "bt_connected", "bt_disconnected"),
    ).only("account_id", "session_id", "recorded_at", "kind", "elapsed_ms", "activity_elapsed_ms",
           "confidences", "bt_type")
    for event in events.iterator():
        if event.kind.startswith("bt_") and event.bt_type != "car_audio":
            continue
        if event.kind == "activity_sample" and max((event.confidences or {}).get(k, 0)
                                                   for k in ("vehicle", "bike")) < 75:
            continue
        timestamp = event.recorded_at
        if event.activity_elapsed_ms is not None:
            lag = event.elapsed_ms - event.activity_elapsed_ms
            if not 0 <= lag <= 120_000:
                continue
            timestamp -= timedelta(milliseconds=lag)
        conflicts[event.account_id, event.session_id].append(timestamp)
    return measurements, conflicts


def _diary_support(points, rows):
    """False vetoes any enrichment. None means incomplete evidence."""
    ids = {p.point_id for p in points}
    regular = {}
    for row in rows:
        if row.point_id not in ids and not points[0].recorded_at <= row.recorded_at <= points[-1].recorded_at:
            continue
        if (row.result not in {"fix", "first_fix"} or row.missed_intervals
                or row.idle_mode in {"deep", "light"} or row.end_idle_mode in {"deep", "light"}
                or row.trigger in {"car_start", "car_end", "bt_start", "bt_end", "deep_drive", "resume"}):
            return False
        if (row.mode == "periodic" and row.missed_intervals == 0 and row.idle_mode == "active"
                and row.trigger in {"interval", "motion", "activity"}):
            regular[row.point_id] = row.interval_s
    intervals = [(b.recorded_at - a.recorded_at).total_seconds() for a, b in pairwise(points)]
    if any(b.point_id in regular and seconds > regular[b.point_id] + 30
           for b, seconds in zip(points[1:], intervals)):
        return False
    if all(b.point_id in regular for b in points[1:]):
        return True
    # Older devices may send just fixes. Require repeated, consistent sampling.
    if len(intervals) >= 2 and max(intervals) <= 180 and max(intervals) - min(intervals) <= 30:
        return True
    return None


def _corroborated(points, tracks):
    # One continuous track must support every diary fix in both time and space.
    # Do not feed Health coordinates into either router.
    for track in tracks:
        part = [(t, xy) for t, xy in track if points[0].recorded_at <= t <= points[-1].recorded_at]
        if len(part) < 3 or any(not 0 < (t2 - t1).total_seconds() <= 30
                                or distance_between(a, b) > 2.4 * (t2 - t1).total_seconds() + 5
                                for (t1, a), (t2, b) in pairwise(part)):
            continue
        if all(any(abs((t - p.recorded_at).total_seconds()) <= 15
                   and distance_between((p.latitude, p.longitude), xy) <= 25 for t, xy in part) for p in points):
            return True
    return False


@sensitive_variables()
def walk_bridges(owner, day, summary, segments):
    candidates = list(_candidates(summary, segments))
    if not candidates:
        return set()
    measurements, conflicts = _telemetry(owner, min(p[0].recorded_at for _, _, p in candidates),
                                         max(p[-1].recorded_at for _, _, p in candidates))
    tracks = None
    bridges = set()
    for n, start, points in candidates:
        first, last = points[0], points[-1]
        key = first.account_id, first.session_id
        if any(first.recorded_at <= t <= last.recorded_at for t in conflicts[key]):
            continue
        support = _diary_support(points, measurements[key])
        if support is None:
            if tracks is None:
                tracks, _ = timed_health_segments(owner, day)
            support = _corroborated(points, tracks)
        if support:
            bridges.update((n, i) for i in range(start, start + len(points) - 1))
    return bridges
