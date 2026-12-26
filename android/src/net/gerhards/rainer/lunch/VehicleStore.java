package net.gerhards.rainer.lunch;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import java.io.IOException;
import java.util.HashSet;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Account-wide vehicle list with an encrypted local copy and a revision-checked sync. */
final class VehicleStore {
    static final int LIMIT = 64;
    static final int NAME_LENGTH = 80;

    final long revision, generation;
    final Map<String,String> local, base, remote;

    private VehicleStore(JSONObject state) throws JSONException {
        generation = state.optLong("generation");
        revision = state.optLong("revision");
        local = rows(state.optJSONArray("local"));
        base = rows(state.optJSONArray("base"));
        remote = state.has("remote") ? rows(state.getJSONArray("remote")) : null;
    }

    static VehicleStore read(Store store) throws JSONException {
        return new VehicleStore(store.vehicleState());
    }

    static boolean validName(String name) {
        return !name.isEmpty() && name.length() <= NAME_LENGTH
            && name.equals(name.trim()) && name.codePoints().noneMatch(c -> c < 32)
            && name.codePoints().anyMatch(c -> !Character.isWhitespace(c) && !Character.isSpaceChar(c));
    }

    private static Map<String,String> rows(JSONArray source) throws JSONException {
        Map<String,String> rows = new TreeMap<>();
        if (source == null) return rows;
        if (source.length() > LIMIT) throw new JSONException("Zu viele Fahrzeuge");
        for (int i = 0; i < source.length(); i++) {
            JSONObject row = source.getJSONObject(i);
            Object tag = row.get("tag"), name = row.get("name");
            if (row.length() != 2 || !(tag instanceof String) || !((String) tag).matches("[0-9a-f]{16}")
                    || !(name instanceof String) || !validName((String) name)
                    || rows.put((String) tag, (String) name) != null)
                throw new JSONException("Ungültiges Fahrzeug");
        }
        return rows;
    }

    private static JSONArray json(Map<String,String> source) throws JSONException {
        JSONArray result = new JSONArray();
        for (Map.Entry<String,String> entry : source.entrySet())
            result.put(new JSONObject().put("tag", entry.getKey()).put("name", entry.getValue()));
        return result;
    }

    private void save(Store store, long revision, Map<String,String> local, Map<String,String> base,
                      Map<String,String> remote) throws Exception {
        JSONObject next = new JSONObject().put("generation", generation + 1).put("revision", revision)
            .put("local", json(local)).put("base", json(base));
        if (remote != null) next.put("remote", json(remote));
        store.saveVehicleState(next, generation);
    }

    static synchronized void edit(Store store, VehicleStore shown, Map<String,String> vehicles) throws Exception {
        if (shown.remote != null || read(store).generation != shown.generation)
            throw new IOException("Fahrzeuge inzwischen geändert. Bitte erneut öffnen.");
        if (vehicles.size() > LIMIT) throw new IOException("Bis zu " + LIMIT + " Fahrzeuge sind möglich.");
        if (!vehicles.equals(shown.local)) shown.save(store, shown.revision, vehicles, shown.base, null);
    }

    static synchronized void resolve(Store store, VehicleStore shown, boolean useWeb) throws Exception {
        if (shown.remote == null || read(store).generation != shown.generation)
            throw new IOException("Fahrzeuge inzwischen geändert. Bitte erneut öffnen.");
        Map<String,String> phone = new TreeMap<>(shown.local), web = new TreeMap<>(shown.remote);
        Map<String,String> target = useWeb ? phone : web;
        Set<String> tags = new HashSet<>(phone.keySet());
        tags.addAll(web.keySet());
        for (String tag : tags) {
            String before = shown.base.get(tag), here = phone.get(tag), there = web.get(tag);
            if (Objects.equals(here, there) || Objects.equals(before, here)
                    || Objects.equals(before, there)) continue;
            String preferred = useWeb ? there : here;
            if (preferred == null) target.remove(tag);
            else target.put(tag, preferred);
        }
        Map<String,String> combined = WifiMerge.combine(shown.base, phone, web);
        // Two independent sets of additions may exceed the server's maximum.
        if (combined.size() > LIMIT) combined = useWeb ? shown.remote : shown.local;
        shown.save(store, shown.revision, combined, shown.remote, null);
    }

    static void sync(Store store, Context context) throws Exception {
        VehicleStore before = read(store);
        if (before.remote != null || !store.cacheAllowed()) return;
        JSONObject reply;
        try {
            reply = store.vehicleRequest(new JSONObject());
        } catch (Store.ApiError unavailable) {
            if (unavailable.code == 404) return;
            throw unavailable;
        }
        Map<String,String> web = rows(reply.getJSONArray("vehicles"));
        long revision = reply.getLong("revision");
        if (revision < before.revision) throw new IOException("Ungültiger Fahrzeugstand");
        Map<String,String> merged = WifiMerge.combine(before.base, before.local, web);
        boolean write = merged != null && merged.size() <= LIMIT && !merged.equals(web);
        if (write) {
            if (read(store).generation != before.generation)
                throw new IOException("Fahrzeuge inzwischen geändert");
            reply = store.vehicleRequest(new JSONObject().put("revision", revision).put("vehicles", json(merged)));
            if (reply.getBoolean("conflict")) throw new IOException("Fahrzeuge inzwischen geändert");
            web = rows(reply.getJSONArray("vehicles"));
            revision = reply.getLong("revision");
            if (!web.equals(merged)) throw new IOException("Fahrzeugabgleich nicht bestätigt");
        }
        synchronized (VehicleStore.class) {
            if (!store.cacheAllowed()) return;
            VehicleStore current = read(store);
            boolean concurrent = before.generation != current.generation;
            if (concurrent && !write) throw new IOException("Fahrzeuge inzwischen geändert");
            // If an edit landed during the POST, merge it with the acknowledged write.
            Map<String,String> mergeBase = concurrent ? before.local : current.base;
            if (concurrent) merged = WifiMerge.combine(mergeBase, current.local, web);
            boolean conflict = merged == null || merged.size() > LIMIT;
            if (conflict) current.save(store, revision, current.local, mergeBase, web);
            else if (revision != current.revision || !merged.equals(current.local) || !web.equals(current.base))
                current.save(store, revision, merged, web, null);
            if (!conflict && !merged.equals(current.local))
                new Handler(Looper.getMainLooper()).post(() -> Vehicles.changed(context, current.local.keySet()));
            if (concurrent && !conflict && !merged.equals(web))
                throw new IOException("Weitere Fahrzeugänderungen vorgemerkt");
        }
    }
}
