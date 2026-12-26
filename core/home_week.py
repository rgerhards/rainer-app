from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


FIRST_HOME_DAY = date(1900, 1, 1)
LAST_HOME_DAY = date(2100, 12, 31)
ONE_DAY = timedelta(days=1)
ONE_WEEK = timedelta(days=7)


def _summary(label, values):
    result = {"label": label}
    for key in ("total", "walk", "hike"):
        distances = [day[key] for day in values if key in day]
        result[key] = sum(distances) / 1000 if distances else None
    return result


def _add_distance(totals, distance, *, walking=False, hike=False):
    totals["total"] = totals.get("total", 0) + distance
    if walking:
        totals["walk"] = totals.get("walk", 0) + distance
    if hike:
        totals["hike"] = totals.get("hike", 0) + distance


def _midnight(day):
    return datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())


def _overlaps(start, end, intervals):
    return any(start < other_end and end > other_start for other_start, other_end in intervals)


@sensitive_variables()
def _hike_distances(owner, first, last, totals):
    from tracks.models import HikeVisit, Track

    visits = HikeVisit.objects.filter(
        hike__owner=owner, hike__standard_track__owner=owner, confirmed=True,
    )
    first_time, end_time = _midnight(first), _midnight(last + ONE_DAY)
    tracks = Track.objects.filter(owner=owner, started_at__lt=end_time).filter(
        Q(started_at__gte=first_time) | Q(ended_at__gt=first_time),
        Exists(visits.filter(track_id=OuterRef("pk"))),
    ).order_by("-distance_m", "started_at", "pk").values_list("started_at", "ended_at", "distance_m")
    without_distance = set(visits.filter(timeline_day__range=(first, last)).values_list("timeline_day", flat=True))
    intervals, without_end = [], []
    for started, ended, distance in tracks:
        day = timezone.localdate(started)
        if not ended or ended <= started:
            without_end.append((day, distance))
            continue
        start, end = round(started.timestamp() * 1000), round(ended.timestamp() * 1000)
        if _overlaps(start, end, intervals):
            without_distance.add(day)
            continue
        intervals.append((start, end))
        if first <= day <= last:
            _add_distance(totals[day], distance, walking=True, hike=True)
    # A track with an incomplete interval can cover any part of its start day.
    # Reserve the whole day if we use it, so that its distance is only counted once.
    for day, distance in without_end:
        start = round(_midnight(day).timestamp() * 1000)
        end = round(_midnight(day + ONE_DAY).timestamp() * 1000)
        if _overlaps(start, end, intervals):
            without_distance.add(day)
            continue
        intervals.append((start, end))
        _add_distance(totals[day], distance, walking=True, hike=True)
    return intervals, any(first <= day <= last for day in without_distance)


@sensitive_variables()
def _diary_distances(owner, first, last, totals, hike_intervals):
    from timeline.mode_models import MovementDay

    days = MovementDay.objects.filter(owner=owner, day__range=(first, last)).values_list("day", "segments")
    for day, sections in days.iterator():
        for section in sections:
            start, end, distance = (section.get(field) for field in ("start", "end", "distance_m"))
            if not all(isinstance(value, int) for value in (start, end, distance)) or start >= end or distance < 0:
                continue
            if not _overlaps(start, end, hike_intervals):
                matched = section.get("matched_distance_m")
                if section.get("map_uncertain") is False and isinstance(matched, int) and matched >= 0:
                    distance = matched
                _add_distance(totals[day], distance, walking=section.get("mode") == "foot")


@sensitive_variables()
def home_week(request, today, selected, keys):
    monday = selected - timedelta(days=selected.weekday())
    sunday = monday + timedelta(days=6)
    last_recorded_day = min(today, sunday)
    totals = defaultdict(dict)
    hike_missing = False
    if monday <= last_recorded_day:
        hike_intervals = []
        if "tracks" in keys:
            hike_intervals, hike_missing = _hike_distances(request.user, monday, last_recorded_day, totals)
        if "timeline" in keys:
            _diary_distances(request.user, monday, last_recorded_day, totals, hike_intervals)

    largest = max((value["total"] for value in totals.values()), default=0) or 1
    days = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        value = totals.get(day, {})
        total, walk = value.get("total"), value.get("walk")
        # A visible minimum keeps short walks discoverable in weeks with long journeys.
        height = max(3, round(56 * total / largest)) if total else 0
        foot_height = min(height, max(3, round(56 * walk / largest))) if walk else 0
        days.append({
            "date": day,
            "iso": day.isoformat(),
            "available": FIRST_HOME_DAY <= day <= LAST_HOME_DAY,
            "today": day == today,
            "selected": day == selected,
            "future": day > today,
            "total": total / 1000 if total is not None else None,
            "walk": walk / 1000 if walk is not None else None,
            "height": height,
            "offset": 56 - height,
            "foot_height": foot_height,
            "foot_offset": 56 - foot_height,
        })

    return {
        "first": monday,
        "last": sunday,
        "selected": selected,
        "days": days,
        "previous": (max(FIRST_HOME_DAY, selected - ONE_WEEK) if monday > FIRST_HOME_DAY else None),
        "next": (min(LAST_HOME_DAY, selected + ONE_WEEK) if sunday < LAST_HOME_DAY else None),
        "min_date": FIRST_HOME_DAY,
        "max_date": LAST_HOME_DAY,
        "summaries": [
            _summary("Woche", totals.values()),
            _summary("Ausgewählter Tag", [totals.get(selected, {})]),
        ],
        "tracks": "tracks" in keys,
        "timeline": "timeline" in keys,
        "hike_missing": hike_missing,
        "past_days": sum(day["date"] <= today and day["available"] for day in days),
        "recorded_days": sum(day["total"] is not None for day in days),
    }
