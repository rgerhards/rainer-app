from bisect import bisect_right
from datetime import datetime, time, timedelta, timezone as datetime_timezone
from math import ceil

from django.apps import apps
from django.db.models import F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from tracks.gpx import distance_between


WIFI_FIX_SKEW = timedelta(seconds=5)


def _departure_boundary(rest, fix):
    """A fresh GPS sample can precede delivery of the Wi-Fi loss callback."""
    if (fix is None or rest.reason != "disconnected" or not rest.poi_id
            or rest.poi_lat is None or rest.poi_lon is None or not 0 < (rest.poi_radius or 0) <= 150
            or fix.missed or not 0 < fix.accuracy <= 35
            or not rest.started_at < fix.recorded_at < rest.ended_at
            or rest.ended_at - fix.recorded_at > WIFI_FIX_SKEW):
        return rest.ended_at
    distance = distance_between((rest.poi_lat, rest.poi_lon), (fix.latitude, fix.longitude))
    # A linked departure fix may already be outside the circle when Android
    # reports Wi-Fi loss. Only adjust this boundary, never arrival detection.
    margin = 0
    if (fix.session_id == rest.session_id and fix.accuracy <= 10
            and rest.ended_at - fix.recorded_at <= timedelta(seconds=1)):
        margin = 25
    return fix.recorded_at if distance <= rest.poi_radius + fix.accuracy + margin else rest.ended_at


PAUSING_DOZE_SENSORS = {"doze", "deep_doze"}
LIGHT_DOZE_SENSOR = "light_doze"
DOZE_LABELS = {
    "doze": "Android Doze",
    "deep_doze": "Android Doze (tief)",
    "light_doze": "Android Doze (leicht)",
}


REASONS = {
    "motion": "Bewegung erkannt",
    "stop": "Aufzeichnung beendet",
    "disabled": "Ruhemodus ausgeschaltet",
    "interrupted": "Aufzeichnung unterbrochen",
    "disconnected": "WLAN verlassen",
    "ongoing": "WLAN-Aufenthalt bis zum letzten Abgleich bestätigt",
    "changed": "Bekannter Ort geändert",
    "awake": "Android hat Doze beendet",
    "transition": "Android hat die Doze-Stufe gewechselt",
}


def _owned_rests(owner):
    if not apps.is_installed("lunch"):
        return None
    return apps.get_model("lunch", "LocationRest").objects.filter(
        account__user=owner, started_at__lt=F("ended_at"),
    )


def latest_rest_day(owner):
    owned = _owned_rests(owner)
    if owned is None:
        return None
    ended_at = owned.order_by("-ended_at").values_list("ended_at", flat=True).first()
    return timezone.localdate(ended_at - timedelta(microseconds=1)) if ended_at else None


def _bounds(day):
    zone = timezone.get_current_timezone()
    return (
        datetime.combine(day, time.min, tzinfo=zone).astimezone(datetime_timezone.utc),
        datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(datetime_timezone.utc),
    )


def _overlapping_rests(owner, start, end):
    owned = _owned_rests(owner)
    if owned is None:
        return ()
    return owned.filter(started_at__lt=end, ended_at__gt=start).order_by("started_at", "pk")


@sensitive_variables()
def rest_intersections(owner, day, points):
    by_session = {}
    departures = set()
    rests = list(_overlapping_rests(owner, *_bounds(day)))
    departures.update((r.account_id, r.after_id) for r in rests if r.sensor == "wifi" and r.after_id)
    fixes = {(p.account_id, p.point_id): p for p in points
             if (p.account_id, p.point_id) in departures} if departures else {}
    for rest in rests:
        if rest.sensor == LIGHT_DOZE_SENSOR:
            continue
        wifi = rest.sensor == "wifi"
        end = _departure_boundary(rest, fixes.get((rest.account_id, rest.after_id))) if wifi else rest.ended_at
        if wifi:
            kind = "wifi"
        elif rest.sensor in PAUSING_DOZE_SENSORS:
            kind = "doze" if rest.reason in {"awake", "transition"} else "doze_stop"
        else:
            kind = "motion"
        starts, ends = by_session.setdefault((rest.account_id, rest.session_id, kind), ([], []))
        if ends and rest.started_at <= ends[-1]:
            ends[-1] = max(ends[-1], end)
        else:
            starts.append(rest.started_at)
            ends.append(end)

    def intersects(before, after):
        if before.recorded_at >= after.recorded_at:
            return None
        sessions = {(before.account_id, before.session_id), (after.account_id, after.session_id)}
        for kind in ("wifi", "motion", "doze_stop", "doze"):
            for account, session in sessions:
                starts, ends = by_session.get((account, session, kind), ((), ()))
                index = bisect_right(ends, before.recorded_at)
                if index < len(starts) and starts[index] < after.recorded_at:
                    return kind
        return None

    return intersects, departures


def has_day_rests(owner, day):
    owned = _owned_rests(owner)
    if owned is None:
        return False
    start, end = _bounds(day)
    return owned.filter(started_at__lt=end, ended_at__gt=start).exists()


def _estimated_skipped(rest, start, end):
    if rest.interval_s <= 0:
        return None
    interval = timedelta(seconds=rest.interval_s)
    # First regular reading would be due one full interval after entering rest.
    first = max(1, ceil((start - rest.started_at) / interval))
    after_last = ceil((end - rest.started_at) / interval)
    return max(0, after_last - first)


def _rest_periods_without_doze(rests):
    periods = {}
    # The input is ordered by start time. Merge all intervals for each recording.
    for rest in rests:
        if rest.sensor in DOZE_LABELS:
            continue
        starts, ends = periods.setdefault((rest.account_id, rest.session_id), ([], []))
        if ends and rest.started_at <= ends[-1]:
            ends[-1] = max(ends[-1], rest.ended_at)
        else:
            starts.append(rest.started_at)
            ends.append(rest.ended_at)
    return periods


def _skipped_for_display(rest, start, end, other_periods):
    if rest.sensor == LIGHT_DOZE_SENSOR:
        return None
    skipped = _estimated_skipped(rest, start, end)
    if rest.sensor not in PAUSING_DOZE_SENSORS or skipped is None:
        return skipped
    starts, ends = other_periods.get((rest.account_id, rest.session_id), ((), ()))
    index = bisect_right(ends, start)
    while index < len(starts) and starts[index] < end:
        skipped -= _estimated_skipped(rest, max(start, starts[index]), min(end, ends[index]))
        index += 1
    return skipped


@sensitive_variables()
def _departure_points(rests, owner):
    ids = {rest.after_id for rest in rests if rest.sensor == "wifi" and rest.after_id}
    if not ids:
        return {}
    points = apps.get_model("lunch", "LocationDiaryPoint").objects.filter(
        account__user=owner, point_id__in=ids,
    ).values_list("account_id", "point_id", "recorded_at", "accuracy")
    return {(account, point): (recorded, accuracy) for account, point, recorded, accuracy in points}


@sensitive_variables()
def day_rests(owner, day):
    day_start, day_end = _bounds(day)
    day_seconds = (day_end - day_start).total_seconds()
    phases = []
    rests = list(_overlapping_rests(owner, day_start, day_end))
    overnight = [r.pk for r in rests if r.sensor == "wifi" and r.started_at < day_start]
    midnight_points = {}
    if overnight:
        midnight_points = {
            point.stay_id: [point.latitude, point.longitude]
            for point in apps.get_model("lunch", "WifiMidnightPoint").objects.filter(
                stay_id__in=overnight, recorded_at=day_start,
            )
        }
    departures = _departure_points(rests, owner)
    other_periods = _rest_periods_without_doze(rests)
    for rest in rests:
        start = max(rest.started_at, day_start)
        end = min(rest.ended_at, day_end)
        if end <= start:
            continue
        duration = end - start
        hours, remainder = divmod(int(duration.total_seconds()), 3600)
        minutes, seconds = divmod(remainder, 60)
        wifi = rest.sensor == "wifi"
        departure = departures.get((rest.account_id, rest.after_id)) if wifi and end == rest.ended_at else None
        phases.append({
            "wifi": wifi,
            "app_version": rest.app_version,
            "doze": rest.sensor in PAUSING_DOZE_SENSORS,
            "doze_label": DOZE_LABELS.get(rest.sensor),
            "light_doze": rest.sensor == LIGHT_DOZE_SENSOR,
            "place": rest.place,
            "poi_id": str(rest.poi_id) if wifi and rest.poi_id else "",
            "poi_area": rest.poi_area if wifi and rest.poi_id else "",
            "poi_coordinates": (
                midnight_points.get(rest.pk, [rest.poi_lat, rest.poi_lon])
                if wifi and rest.poi_id and rest.poi_lat is not None and rest.poi_lon is not None else None
            ),
            "starts_here": start == rest.started_at,
            "ends_here": end == rest.ended_at,
            "departure_time": timezone.localtime(departure[0]) if departure else None,
            "departure_accuracy": departure[1] if departure else None,
            "departure_id": rest.after_id if departure and timezone.localdate(departure[0]) == day else None,
            "start": timezone.localtime(start),
            "end": timezone.localtime(end),
            "duration": f"{hours:02}:{minutes:02}:{seconds:02}",
            "offset_percent": (start - day_start).total_seconds() / day_seconds * 100,
            "width_percent": duration.total_seconds() / day_seconds * 100,
            "clipped": start != rest.started_at or end != rest.ended_at,
            "reason": REASONS.get(rest.reason, "Unbekannt"),
            "interval_s": rest.interval_s,
            "skipped": _skipped_for_display(rest, start, end, other_periods),
            "battery_start": rest.battery_start,
            "battery_end": rest.battery_end,
            "battery_delta": (
                rest.battery_end - rest.battery_start
                if rest.battery_start is not None and rest.battery_end is not None else None
            ),
            "plugged_start": rest.plugged_start,
            "plugged_end": rest.plugged_end,
        })
    return phases
