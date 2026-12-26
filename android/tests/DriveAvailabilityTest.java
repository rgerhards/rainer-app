package net.gerhards.rainer.lunch;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.Instant;

public final class DriveAvailabilityTest {
    public static void main(String[] args) throws Exception {
        Instant monday = Instant.parse("2026-07-06T06:00:00Z");
        JSONObject place = new JSONObject()
                .put("publish", true).put("source", "example")
                .put("operator", new JSONObject().put("name", "DE*EWE"))
                .put("coordinates", new JSONObject().put("latitude", "49").put("longitude", "7"))
                .put("evses", new JSONArray()
                        .put(point("AVAILABLE", "PRESENT"))
                        .put(point("CHARGING", "PRESENT"))
                        .put(point("UNKNOWN", "PRESENT"))
                        .put(point("REMOVED", "PRESENT"))
                        .put(point("AVAILABLE", "MISSING")));
        String operator = DriveAvailability.operator("EWE Go GmbH");
        assert DriveAvailability.match(new JSONArray().put(place), 49, 7, operator) == place;
        assert DriveAvailability.match(new JSONArray().put(place), 49.001, 7, operator) == null;
        assert DriveAvailability.match(new JSONArray().put(place).put(place), 49, 7, operator) == null;

        JSONObject hours = new JSONObject().put("twentyfourseven", true);
        place.put("opening_times", hours);
        JSONObject source = new JSONObject().put("realtime_status", "ACTIVE")
                .put("realtime_data_updated_at", "2026-07-06T05:55:00Z")
                .put("attribution_contributor", "Example").put("attribution_license", "cc-by/4.0");
        String current = DriveAvailability.summary(place, source, monday);
        assert current.startsWith("1 frei · 1 in Benutzung · 1 unbekannt am gesamten Standort");
        assert current.contains("Stand 06.07.2026, 07:55");
        assert current.contains("rund um die Uhr (24/7)");
        assert current.endsWith("Example · cc-by/4.0 · zusammengefasst");

        String stale = DriveAvailability.summary(place, source, monday.plusSeconds(3600));
        assert stale.startsWith("Keine aktuelle Belegung verfügbar");
        assert stale.contains("rund um die Uhr (24/7)");

        hours.put("twentyfourseven", false).put("regular_hours", new JSONArray()
                .put(new JSONObject().put("weekday", 1)
                        .put("period_begin", "08:00").put("period_end", "09:00")));
        assert DriveAvailability.hours(place, monday.minusSeconds(1)).contains("aktuell geschlossen");
        assert DriveAvailability.hours(place, monday).contains("aktuell geöffnet · heute 08:00–09:00 Uhr");
        assert DriveAvailability.hours(place, monday.plusSeconds(3600)).contains("aktuell geschlossen");
        hours.put("exceptional_closings", new JSONArray().put(new JSONObject()
                .put("period_begin", "2026-07-06T06:00:00Z")
                .put("period_end", "2026-07-06T06:15:00Z")));
        assert DriveAvailability.hours(place, monday).contains("ausnahmsweise geschlossen");
        place.remove("opening_times");
        assert DriveAvailability.hours(place, monday).equals("Öffnungszeiten unbekannt");
    }

    private static JSONObject point(String status, String presence) throws Exception {
        return new JSONObject().put("status", status).put("presence", presence);
    }
}
