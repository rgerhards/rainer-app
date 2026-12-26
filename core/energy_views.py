from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from .electricity import electricity_dashboard, electricity_price_history
from .gas_storage import storage_dashboard


def overview_data(today=None):
    return {
        "gas": storage_dashboard(today),
        "electricity": electricity_dashboard(include_outlook=True),
    }


def _gas_home_chart(data):
    latest = data["latest"]
    if not latest:
        return None

    end = latest["date"]
    start = end - timedelta(days=6)
    values = {}
    for row in data["series"]:
        try:
            day, value = date.fromisoformat(row["date"]), row["value"]
        except (KeyError, TypeError, ValueError):
            continue
        if start <= day <= end and isinstance(value, (int, float)) and 0 <= value <= 110:
            values[day] = value
    values[end] = latest["value"]

    lowest, highest = min(values.values()), max(values.values())
    # Show the measured range, but never magnify noise below half a percentage point.
    span = max(0.5, highest - lowest)
    lower = max(0, (highest + lowest - span) / 2)
    path = []
    markers = []
    previous = None
    for day, value in sorted(values.items()):
        x = f"{3 + 194 * (day - start).days / 6:.2f}"
        y = f"{44 - 40 * (value - lower) / span:.2f}"
        command = "L" if previous and day - previous == timedelta(days=1) else "M"
        path.append(f"{command}{x} {y}")
        markers.append((x, y, day, value))
        previous = day
    return {
        "start": start, "end": end, "path": " ".join(path), "markers": markers,
        "minimum": lowest, "maximum": highest,
    }


def _price_home_chart(outlook):
    if not outlook or not outlook["points"]:
        return None

    points = outlook["points"]
    start, end = datetime.fromisoformat(outlook["start"]), datetime.fromisoformat(outlook["end"])
    minimum = Decimal(str(min(point["value"] for point in points)))
    maximum = Decimal(str(max(point["value"] for point in points)))

    def x_at(time):
        return f"{200 * (time - start) / (end - start):.2f}"

    # Position local clock hours on the elapsed-time axis, including DST changes.
    ticks = []
    day = timezone.localdate(start)
    while day <= timezone.localdate(end):
        for hour in (0, 6, 18):
            instant = timezone.make_aware(datetime.combine(day, time(hour)))
            if start < instant < end:
                ticks.append((x_at(instant), hour))
        day += timedelta(days=1)

    def y_at(value):
        fraction = (value - minimum) / (maximum - minimum) if maximum != minimum else Decimal("0.5")
        return f"{44 - 40 * fraction:.2f}"

    path = []
    previous_end = None
    for point in points:
        begin, finish = datetime.fromisoformat(point["start"]), datetime.fromisoformat(point["end"])
        y = y_at(Decimal(str(point["value"])))
        command = "L" if previous_end == begin else "M"
        path.append(f"{command}{x_at(begin)} {y} H{x_at(finish)}")
        previous_end = finish

    return {
        "start": start, "end": end, "path": " ".join(path), "has_gaps": outlook["has_gaps"],
        "current": points[0]["value"] if datetime.fromisoformat(points[0]["start"]) == start else None,
        "ticks": ticks,
        "minimum": minimum, "maximum": maximum, "zero": y_at(0) if minimum < 0 < maximum else None,
    }


def _home_data(today):
    data = overview_data(today)
    return {
        "gas": data["gas"],
        "gas_chart": _gas_home_chart(data["gas"]),
        "price_chart": _price_home_chart(data["electricity"].get("outlook")),
        "electricity_configured": data["electricity"]["configured"],
    }


def dashboard_sections(request):
    yield {"type": "section", "template": "energy/home.html", "load": _home_data}


@login_required
@require_safe
def overview(request):
    return render(request, "energy/overview.html", {"energy": overview_data()})


@login_required
@require_safe
def price_history(request):
    return render(request, "electricity/price_history.html", electricity_price_history())
