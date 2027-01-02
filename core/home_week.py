from collections import defaultdict
from datetime import date, datetime, timedelta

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


@sensitive_variables()
def home_week(request, today, selected, keys, *, pending=False, day_only=False):
    from .week_intervals import reconcile
    from .week_local import local_intervals

    monday = selected - timedelta(days=selected.weekday())
    sunday = monday + timedelta(days=6)
    first = selected if day_only else monday
    last = min(today, selected if day_only else sunday)
    rain = {}
    recent_rain = []
    show_rain = "rain" in keys and not day_only
    if show_rain:
        from rain.daily import daily_totals

        rain_first = monday
        if monday <= today <= sunday:
            rain_first = min(monday, today - 2 * ONE_DAY)
        rain_first = max(rain_first, FIRST_HOME_DAY)
        rain_last = min(sunday, today - ONE_DAY, LAST_HOME_DAY)
        if rain_first <= rain_last:
            rain = daily_totals(request.user, rain_first, rain_last)
            recent_rain = [(day, amount) for day, amount in sorted(rain.items()) if day < monday]

    totals = defaultdict(dict)
    limited = False
    sources = set()
    duplicates = 0
    if not pending and first <= last and keys.intersection({"tracks", "timeline", "health"}):
        observations, limited = local_intervals(request.user, first, last, keys)
        if "timeline" in keys:
            from .week_google import google_intervals
            google, partial = google_intervals(request.user, first, last)
            observations.extend(google)
            limited |= partial
        if "health" in keys:
            from .week_health import health_intervals
            health, partial = health_intervals(request.user, first, last)
            observations.extend(health)
            limited |= partial
        sources = {item.source for item in observations}
        accepted, duplicates, uncertain = reconcile(observations)
        limited |= uncertain
        zone = timezone.get_current_timezone()
        for item in accepted:
            day = datetime.fromtimestamp(item.start / 1000, zone).date()
            if first <= day <= last:
                _add_distance(totals[day], item.meters, walking=item.mode == "walk" or item.is_tour,
                              hike=item.is_tour)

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
            "rain": rain.get(day),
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
        "tracks": bool(keys.intersection({"tracks", "health", "timeline"})),
        "show_rain": show_rain,
        "recent_rain": recent_rain,
        "pending": pending,
        "sources": sources,
        "duplicates": duplicates,
        "timeline": "timeline" in keys,
        "hike_missing": limited,
        "past_days": sum(day["date"] <= today and day["available"] for day in days),
        "recorded_days": sum(day["total"] is not None for day in days),
    }
