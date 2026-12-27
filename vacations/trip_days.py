"""Small, bounded day index built from data already visible on the trip."""
from collections import Counter, defaultdict
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone


def trip_days(vacation, params, comments, tracks, flights, history, *, timeline_enabled=None):
    start = vacation.start_date
    if not start or (vacation.end_date and vacation.end_date < start):
        return {}
    count = ((vacation.end_date or start) - start).days + 1
    requested = params.get("woche")
    page = int(requested) if requested and requested.isascii() and requested.isdigit() and len(requested) <= 7 else 1
    if params.get("tag"):
        try:
            page = (date.fromisoformat(params["tag"]) - start).days // 7 + 1
        except ValueError:
            pass
    pages = (count + 6) // 7
    page = min(max(page, 1), pages)
    first = (page - 1) * 7
    notes = {}
    events = defaultdict(list)
    for comment in comments:
        if comment.day:
            notes.setdefault(comment.day, comment.text)
    for flight in flights:
        events[flight.day].append(f"{flight.origin} → {flight.destination}")
    for assignment in tracks:
        track = assignment.track
        if track.started_at:
            events[timezone.localdate(track.started_at)].append(track.title or "Tour")
    for visit in history.get("restaurant_visits", ()):
        events[visit["day"]].append(visit["name"])
    purchases = Counter(item.purchase_date for item in history.get("receipts", ()))
    days = []
    for index in range(first, min(count, first + 7)):
        day = start + timedelta(days=index)
        labels = events[day]
        if purchases[day]:
            labels.append(f"{purchases[day]} " + ("Einkauf" if purchases[day] == 1 else "Einkäufe"))
        if index == 0:
            fallback = "Reisebeginn"
        elif index == count - 1:
            fallback = "Reiseende"
        else:
            fallback = f"Reisetag {index + 1}"
        heading = notes.get(day) or (labels.pop(0) if labels else fallback)
        days.append({"date": day, "heading": heading, "info": " · ".join(labels[:3]),
                     "selected": day.isoformat() == params.get("tag")})
    return {
        "trip_days": days, "trip_page": page, "trip_pages": pages,
        "trip_timeline": "timeline" in settings.APP_MODULES if timeline_enabled is None else timeline_enabled,
    }
