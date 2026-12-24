package net.gerhards.rainer.lunch;

import android.content.Context;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class WifiPlaces {
    static final int DEFAULT_RADIUS = 150;

    static final class Place {
        final String id, name, ssid;
        final double lat, lon;
        final int radius;
        final boolean home;

        Place(String id, String name, String ssid, double lat, double lon, int radius, boolean home) {
            this.id = id;
            this.name = name;
            this.ssid = ssid;
            this.lat = lat;
            this.lon = lon;
            this.radius = radius;
            this.home = home;
        }

        boolean valid() {
            return !id.isEmpty() && !name.isEmpty() && name.length() <= 80 && name.chars().noneMatch(ch -> ch < 32)
                && ssid != null && !displaySsid(ssid).isEmpty()
                && displaySsid(ssid).getBytes(StandardCharsets.UTF_8).length <= 64
                && Double.isFinite(lat) && lat >= -90 && lat <= 90
                && Double.isFinite(lon) && lon >= -180 && lon <= 180
                && radius >= 25 && radius <= 1000;
        }

        private JSONObject json(boolean useForSync) throws JSONException {
            return new JSONObject().put("id", id).put("name", name).put("ssid", ssid)
                .put("lat", lat).put("lon", lon).put("radius", radius).put("home", useForSync);
        }
    }

    private WifiPlaces() {}

    static String displaySsid(String raw) {
        if (raw == null) return "";
        if (raw.length() >= 2 && raw.charAt(0) == '"' && raw.charAt(raw.length()-1) == '"') {
            return raw.substring(1, raw.length()-1);
        }
        return raw;
    }

    static String rawSsid(String display) {
        return '"' + display + '"';
    }

    static List<Place> list(Context context) {
        JSONArray rows = new Store(context).wifiPlaces();
        List<Place> places = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row == null) continue;
            Place place = new Place(row.optString("id"), row.optString("name"), row.optString("ssid"),
                row.optDouble("lat"), row.optDouble("lon"), row.optInt("radius"), row.optBoolean("home"));
            if (place.valid()) places.add(place);
        }
        return places;
    }

    static Place home(Context context) {
        for (Place place : list(context)) {
            if (place.home) return place;
        }
        return null;
    }

    static synchronized void save(Context context, Place entry) throws Exception {
        if (!entry.valid()) throw new IllegalArgumentException("Invalid Wi-Fi place");
        JSONArray rows = new JSONArray();
        boolean replaced = false;
        for (Place place : list(context)) {
            if (place.id.equals(entry.id)) {
                rows.put(entry.json(entry.home));
                replaced = true;
            } else {
                rows.put(place.json(place.home && !entry.home));
            }
        }
        if (!replaced) rows.put(entry.json(entry.home));
        new Store(context).saveWifiPlaces(rows);
    }

    static synchronized void remove(Context context, String id) throws Exception {
        JSONArray rows = new JSONArray();
        for (Place place : list(context)) {
            if (!place.id.equals(id)) rows.put(place.json(place.home));
        }
        new Store(context).saveWifiPlaces(rows);
    }
}
