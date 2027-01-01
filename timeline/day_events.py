from datetime import datetime

from core.modules import module_active
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


EVENT_LIMIT = 100


@sensitive_variables()
def day_events(owner, day, segments, sources, rests, flights):
    events = []
    offset = 0
    flight_points = {}
    for source in sources:
        group = segments[offset:offset + source["segments"]]
        offset += source["segments"]
        events.extend({**event, "detail": source["label"], "source_key": source["key"]}
                      for event in source.get("events", []))
        if source["key"] == "aircraft":
            flight_points = source["flightPoints"]
        if source["key"] != "diary":
            continue
        events.extend({"source_key": "diary", "at": stay["at"], "point": stay["coordinates"], "title": "Vermuteter Aufenthalt",
                       "detail": f'{stay["start"]} – {stay["end"]}', "url": "#aufzeichnung"}
                      for stay in source["stays"])
        for at, segment in zip(source["starts"], group):
            events.append({"source_key": "diary", "at": at, "point": segment[0], "title": "Standortspur",
                           "detail": source["label"], "url": "#diary-track"})
        for waypoints in source["segmentWaypoints"].values():
            events.extend({
                "at": waypoint["recorded_at"], "point": [waypoint["latitude"], waypoint["longitude"]],
                "source_key": "diary", "title": "Manuell eingefügt", "detail": "Standorttagebuch", "url": "#diary-track",
            } for waypoint in waypoints if waypoint.get("manual"))
        for section in source["movement"]:
            if section.get("doze_bridge"):
                continue  # A display-only estimate does not start a new trip.
            title = {"foot": "Zu Fuß", "car": "Autofahrt"}.get(section["mode"])
            if title:
                at = datetime.fromtimestamp(section["start"] / 1000, timezone.get_current_timezone())
                events.append({"source_key": "diary", "at": at.isoformat(), "title": title, "detail": "Geschätzte Fortbewegung",
                               "point": group[section["segment"]][section["from_index"]], "url": "#aufzeichnung"})

    events.extend({"at": phase["start"].isoformat(), "title": phase["place"] or "WLAN-Aufenthalt",
                   "source_key": "wifi", "point": phase["poi_coordinates"], "detail": "WLAN-Aufenthalt", "url": "#ruhephasen"}
                  for phase in rests if phase["wifi"])
    events.extend({"at": flight.started_at.isoformat(), "title": f"{flight.number} · {flight.origin} → {flight.destination}",
                   "source_key": "aircraft", "point": flight_points.get(str(flight.pk)), "detail": "Importierte Flugspur",
                   "url": f"#flug-{flight.pk}"} for flight in flights)
    if module_active(owner, "purchases"):
        from purchases.visit_history import visit_history

        visits = visit_history(owner, day=day)["restaurant_visits"]
        events.extend({"at": datetime.combine(day, visit["start"], timezone.get_current_timezone()).isoformat()
                       if visit["start"] else "", "title": visit["name"],
                       "detail": "Restaurantbesuch", "url": visit["url"]} for visit in visits)

    ordered = []
    for event in events:
        value = datetime.fromisoformat(event["at"]) if event["at"] else None
        event["clock"] = timezone.localtime(value).strftime("%H:%M") if value else ""
        ordered.append((value.timestamp() if value else float("inf"), event))
    ordered.sort(key=lambda item: item[0])
    return [event for _, event in ordered[:EVENT_LIMIT]], len(ordered) > EVENT_LIMIT
