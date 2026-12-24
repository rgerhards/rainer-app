package net.gerhards.rainer.lunch;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import javax.net.ssl.HttpsURLConnection;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.time.DateTimeException;
import java.time.Duration;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.TimeUnit;

final class DriveAvailability {
    private static final String BASE = "https://api.mobidata-bw.de/ocpdb/api/public/";
    private static final int TIMEOUT_MS = 8000;
    private static final int MAX_BYTES = 2_000_000;
    private static final ZoneId BERLIN = ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter STAND =
            DateTimeFormatter.ofPattern("dd.MM.yyyy, HH:mm z", Locale.GERMANY).withZone(BERLIN);
    private static final String NO_STATUS = "Keine aktuelle Belegung verfügbar";
    private static final String UNKNOWN_HOURS = "Öffnungszeiten unbekannt";
    private static final String[] LABELS = {
        "frei", "in Benutzung", "belegt", "reserviert", "defekt", "außer Betrieb", "blockiert", "unbekannt"
    };

    private static JSONArray sources;
    private static long sourceTime;

    private static synchronized JSONArray currentSources() throws IOException, JSONException {
        if(sources==null || System.nanoTime()-sourceTime>=TimeUnit.SECONDS.toNanos(45)) {
            sources=fetch("v1/sources").getJSONArray("items");
            sourceTime=System.nanoTime();
        }
        return sources;
    }

    static String lookup(JSONObject site) throws IOException, JSONException {
        double lat = site.getDouble("lat");
        double lon = site.getDouble("lon");
        String operator = operator(site.optString("operator"));
        if (!validCoordinates(lat, lon) || operator.isEmpty()) return NO_STATUS + "\n" + UNKNOWN_HOURS;

        // Only the stored public charging-site coordinates are sent to MobiData BW.
        JSONObject locations = fetch("ocpi/2.2/locations?lat=" + lat + "&lon=" + lon
                + "&radius=60&exclude_source_uid=bnetza_api&limit=10");
        JSONArray places = locations.getJSONArray("items");
        JSONObject match = locations.optInt("total_count", places.length()) > places.length()
                ? null : match(places, lat, lon, operator);
        if (match == null) return NO_STATUS + "\n" + UNKNOWN_HOURS + "\nQuelle MobiData BW";

        JSONObject source = null;
        try {
            JSONArray sources = currentSources();
            for (int i = 0; i < sources.length(); i++) {
                JSONObject entry = sources.getJSONObject(i);
                if (entry.getString("uid").equals(match.getString("source"))) {
                    source = entry;
                    break;
                }
            }
        } catch (IOException | JSONException ignored) {
            // Opening times are available independently of the real-time source metadata.
        }
        return summary(match, source, Instant.now());
    }

    private static JSONObject fetch(String path) throws IOException, JSONException {
        HttpsURLConnection connection =
                (HttpsURLConnection) new URL(BASE + path).openConnection(Proxy.NO_PROXY);
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout(TIMEOUT_MS);
        connection.setReadTimeout(TIMEOUT_MS);
        connection.setUseCaches(false);
        connection.setRequestProperty("Accept", "application/json");
        long start = System.nanoTime();
        try {
            if (connection.getResponseCode() != 200) throw new IOException("MobiData BW");
            try (InputStream input = connection.getInputStream()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buffer = new byte[8192];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    if (bytes.size() + count > MAX_BYTES
                            || System.nanoTime() - start > TimeUnit.MILLISECONDS.toNanos(TIMEOUT_MS))
                        throw new IOException("MobiData BW");
                    bytes.write(buffer, 0, count);
                }
                return new JSONObject(new String(bytes.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally {
            connection.disconnect();
        }
    }

    static JSONObject match(JSONArray locations, double lat, double lon, String operator) {
        JSONObject match = null;
        for (int i = 0; i < locations.length(); i++) {
            JSONObject place = locations.optJSONObject(i);
            if (place == null || !place.optBoolean("publish") || missing(place, "source")
                    || place.optString("source").equals("bnetza_api")) continue;
            JSONObject business = place.optJSONObject("operator");
            JSONObject coordinates = place.optJSONObject("coordinates");
            if (business == null || coordinates == null
                    || !operator.equals(operator(business.optString("name")))) continue;
            double placeLat = coordinates.optDouble("latitude");
            double placeLon = coordinates.optDouble("longitude");
            if (!validCoordinates(placeLat, placeLon)) continue;
            double meters = Math.hypot((lat - placeLat) * 111195,
                    (lon - placeLon) * 111195 * Math.cos(Math.toRadians((lat + placeLat) / 2)));
            if (meters > 60) continue;
            if (match != null) return null;
            match = place;
        }
        return match;
    }

    private static boolean validCoordinates(double lat, double lon) {
        return Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
    }

    static String operator(String name) {
        String compact = name.toLowerCase(Locale.ROOT).replaceAll(
                "\\b(gmbh|ag|co|kg|se|mbh)\\b|[^a-z0-9]", "");
        if (compact.equals("deewe")) return "ewego";
        if (compact.equals("deioy")) return "ionity";
        return compact;
    }

    static String summary(JSONObject place, JSONObject source, Instant now) {
        Instant stamp = source == null ? null : timestamp(source.optString("realtime_data_updated_at"));
        String occupancy = NO_STATUS;
        if (stamp != null && source.optString("realtime_status").equals("ACTIVE")) {
            Duration age = Duration.between(stamp, now);
            if (age.compareTo(Duration.ofSeconds(-60)) >= 0
                    && age.compareTo(Duration.ofMinutes(15)) <= 0) {
                int[] counts = counts(place.optJSONArray("evses"));
                List<String> statuses = new ArrayList<>();
                int known = 0;
                for (int i = 0; i < counts.length - 1; i++) known += counts[i];
                if (known > 0) {
                    statuses.add(counts[0] == 0 && counts[counts.length - 1] > 0
                            ? "0 als frei gemeldet" : counts[0] + " frei");
                    for (int i = 1; i < counts.length; i++) {
                        if (counts[i] > 0) statuses.add(counts[i] + " " + LABELS[i]);
                    }
                    occupancy = String.join(" · ", statuses) + " am gesamten Standort"
                            + "\nStand " + STAND.format(stamp);
                }
            }
        }
        String attribution = "Quelle MobiData BW";
        if (source != null) {
            String name = source.isNull("attribution_contributor")
                    ? "" : source.optString("attribution_contributor").trim();
            if (name.isEmpty() && !source.isNull("name")) name = source.optString("name").trim();
            String license = source.isNull("attribution_license")
                    ? "" : source.optString("attribution_license").trim();
            if (!name.isEmpty()) attribution += " · " + name;
            attribution += " · " + (license.isEmpty() ? "dl-de/by-2-0" : license) + " · zusammengefasst";
        }
        return occupancy + "\n" + hours(place, now) + "\n" + attribution;
    }

    private static int[] counts(JSONArray points) {
        int[] counts = new int[LABELS.length];
        if (points == null) return counts;
        for (int i = 0; i < points.length(); i++) {
            JSONObject point = points.optJSONObject(i);
            if (point == null || !point.optString("presence").equals("PRESENT")) continue;
            switch (point.optString("status")) {
                case "AVAILABLE": counts[0]++; break;
                case "CHARGING": counts[1]++; break;
                case "OCCUPIED": counts[2]++; break;
                case "RESERVED": counts[3]++; break;
                case "OUTOFORDER": counts[4]++; break;
                case "INOPERATIVE": counts[5]++; break;
                case "BLOCKED": counts[6]++; break;
                case "REMOVED": break;
                default: counts[7]++;
            }
        }
        return counts;
    }

    static String hours(JSONObject place, Instant now) {
        JSONObject hours = place.optJSONObject("opening_times");
        if (hours == null) return UNKNOWN_HOURS;
        try {
            if (containsException(hours, "exceptional_closings", now))
                return "Öffnungszeiten · aktuell ausnahmsweise geschlossen";
            if (containsException(hours, "exceptional_openings", now))
                return "Öffnungszeiten · aktuell ausnahmsweise geöffnet";
            if (hours.getBoolean("twentyfourseven")) return "Öffnungszeiten · rund um die Uhr (24/7)";
            ZoneId zone = missing(place, "time_zone") ? BERLIN : ZoneId.of(place.getString("time_zone"));
            ZonedDateTime local = now.atZone(zone);
            int weekday = local.getDayOfWeek().getValue();
            int minute = local.getHour() * 60 + local.getMinute();
            JSONArray regular = hours.getJSONArray("regular_hours");
            if (regular.length() == 0) return UNKNOWN_HOURS;
            boolean open = false;
            Map<Integer, String> today = new TreeMap<>();
            for (int i = 0; i < regular.length(); i++) {
                JSONObject row = regular.getJSONObject(i);
                int day = row.getInt("weekday");
                String begin = row.getString("period_begin");
                String end = row.getString("period_end");
                int startMinute = minutes(begin);
                int endMinute = minutes(end);
                if (day < 1 || day > 7 || startMinute >= 1440 || startMinute >= endMinute)
                    return UNKNOWN_HOURS;
                if (day != weekday) continue;
                today.put(startMinute, begin + "–" + end);
                if (minute >= startMinute && minute < endMinute) open = true;
            }
            String status = open ? "aktuell geöffnet" : "aktuell geschlossen";
            return "Öffnungszeiten · " + status + (today.isEmpty() ? ""
                    : " · heute " + String.join(", ", today.values()) + " Uhr");
        } catch (DateTimeException | IllegalArgumentException | JSONException ignored) {
            return UNKNOWN_HOURS;
        }
    }

    private static boolean containsException(JSONObject hours, String key, Instant now)
            throws JSONException {
        if (missing(hours, key)) return false;
        JSONArray entries = hours.getJSONArray(key);
        boolean applies = false;
        for (int i = 0; i < entries.length(); i++) {
            JSONObject row = entries.getJSONObject(i);
            Instant start = timestamp(row.getString("period_begin"));
            Instant stop = timestamp(row.getString("period_end"));
            if (start == null || stop == null || !start.isBefore(stop)) throw new IllegalArgumentException();
            if (!now.isBefore(start) && now.isBefore(stop)) applies = true;
        }
        return applies;
    }

    private static int minutes(String time) {
        if (time.equals("24:00")) return 1440;
        if (!time.matches("([01][0-9]|2[0-3]):[0-5][0-9]")) throw new IllegalArgumentException();
        return Integer.parseInt(time.substring(0, 2)) * 60 + Integer.parseInt(time.substring(3));
    }

    private static Instant timestamp(String time) {
        try {
            return OffsetDateTime.parse(time).toInstant();
        } catch (DateTimeException ignored) {
            return null;
        }
    }

    private static boolean missing(JSONObject object, String field) {
        return object.isNull(field) || object.optString(field).trim().isEmpty();
    }

    private DriveAvailability() {}
}
