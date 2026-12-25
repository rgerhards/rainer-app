package net.gerhards.rainer.lunch;

import android.content.Context;
import java.nio.charset.StandardCharsets;
import java.util.*;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class WifiPlaces {
    static final int DEFAULT_RADIUS = 150;

    static final class Place {
        final String id, poi, area, name, ssid;
        final double lat, lon;
        final int radius;
        final boolean home, pause;

        Place(String id, String poi, String area, String name, String ssid,
              double lat, double lon, int radius, boolean home, boolean pause) {
            this.pause = pause;
            this.poi = poi;
            this.area = area;
            this.id = id;
            this.name = name;
            this.ssid = ssid;
            this.lat = lat;
            this.lon = lon;
            this.radius = radius;
            this.home = home;
        }

        boolean valid() {
            return !poi.isEmpty() && area.length()<=60 && area.chars().noneMatch(ch -> ch<32)
                && !id.isEmpty() && !name.isEmpty() && name.length() <= 80 && name.chars().noneMatch(ch -> ch < 32)
                && ssid != null && !displaySsid(ssid).isEmpty()
                && displaySsid(ssid).getBytes(StandardCharsets.UTF_8).length <= 64
                && Double.isFinite(lat) && lat >= -90 && lat <= 90
                && Double.isFinite(lon) && lon >= -180 && lon <= 180
                && radius >= 25 && radius <= 1000;
        }

        String label() { return area.isEmpty() ? name : name+" · "+area; }

        void describeVisit(JSONObject row, boolean exact) throws JSONException {
            row.put("place",name).put("poi_id",poi);
            if (!exact) return;
            row.put("poi_lat",lat).put("poi_lon",lon).put("poi_radius",radius);
            if (!area.isEmpty()) row.put("poi_area",area);
        }

        private JSONObject json(boolean useForSync) throws JSONException {
            return new JSONObject().put("poi",poi).put("area",area).put("id", id).put("name", name).put("ssid", ssid)
                .put("lat", lat).put("lon", lon).put("radius", radius).put("pause",pause).put("home", useForSync);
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
        return parse(new Store(context).wifiPlaces());
    }

    static List<Place> parse(JSONArray rows) {
        List<Place> places = new ArrayList<>();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.optJSONObject(i);
            if (row == null) continue;
            Place place = new Place(row.optString("id"), row.optString("poi",row.optString("id")),
                row.optString("area"), row.optString("name"), row.optString("ssid"),
                row.optDouble("lat"), row.optDouble("lon"), row.optInt("radius"), row.optBoolean("home"),row.optBoolean("pause",true));
            if (place.valid()) places.add(place);
        }
        return places;
    }

    // Canonical form ignores JSON field order, normalizes legacy entries from 0.6.x
    // and preserves a whole POI when combining independent offline edits.
    static Map<String,Map<String,String>> groups(JSONArray rows) throws JSONException {
        Map<String,Map<String,String>> groups=new LinkedHashMap<>();
        List<Place> all=parse(rows);
        if (all.size()!=rows.length()) throw new JSONException("Ungültige WLAN-Orte");
        Set<String> ids=new HashSet<>();
        for (Place p:all) {
            if (!ids.add(p.id)) throw new JSONException("Doppelter Bereich");
            groups.computeIfAbsent(p.poi,k->new LinkedHashMap<>()).put(p.id,p.json(p.home).toString());
        }
        return groups;
    }

    static JSONArray flatten(Map<String,Map<String,String>> groups) throws JSONException {
        JSONArray result=new JSONArray();
        String home=null;
        for (Map<String,String> group:groups.values()) for (String value:group.values()) {
            JSONObject row=new JSONObject(value);
            if (row.getBoolean("home")) {
                if (home!=null && !home.equals(row.getString("poi"))) return null;
                home=row.getString("poi");
            }
            result.put(row);
        }
        return result.length()>256?null:result;
    }

    static Map<String,String> forNetwork(JSONArray rows,String ssid) throws JSONException {
        Map<String,String> matches=new HashMap<>();
        for (Place p:parse(rows)) if (p.ssid.equals(ssid)) matches.put(p.id,p.json(p.home).toString());
        return matches;
    }

    static Place home(Context context) {
        for (Place place : list(context)) {
            if (place.home) return place;
        }
        return null;
    }

    static synchronized void save(Context context, Place entry, long generation) throws Exception {
        if (!entry.valid()) throw new IllegalArgumentException("Invalid Wi-Fi place");
        JSONArray rows = new JSONArray();
        boolean replaced = false;
        for (Place place : list(context)) {
            if (place.id.equals(entry.id)) {
                rows.put(entry.json(entry.home));
                replaced = true;
            } else if (place.poi.equals(entry.poi)) {
                // Shared POI identity and network, independent geographic circles.
                rows.put(new Place(place.id,place.poi,place.area,entry.name,entry.ssid,
                    place.lat,place.lon,place.radius,entry.home,entry.pause).json(entry.home));
            } else {
                rows.put(place.json(place.home && !entry.home));
            }
        }
        if (!replaced) rows.put(entry.json(entry.home));
        new Store(context).saveWifiPlaces(rows,generation);
    }

    static synchronized void remove(Context context, String id, long generation) throws Exception {
        JSONArray rows = new JSONArray();
        for (Place place : list(context)) {
            if (!place.id.equals(id)) rows.put(place.json(place.home));
        }
        new Store(context).saveWifiPlaces(rows,generation);
    }
}
