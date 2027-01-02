package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import org.json.*;
import java.io.*;
import java.math.BigDecimal;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.*;

final class Store {
    static final String PROFILE_CHANGED = "net.gerhards.rainer.lunch.PROFILE_CHANGED";
    static final String WEIGHT_CHANGED = "net.gerhards.rainer.lunch.WEIGHT_CHANGED";
    private static final String HOST = "https://rainerapp.grf.gerhards.net";
    private static final String BASE = HOST + "/mittagessen/mobil/";
    private static final String REMINDERS = HOST + "/tasks/mobile/?tasks=1&archive=1";
    private static final String VOICE_COMPOSER = "voicecomposer";
    private static final String WATER = HOST + "/wasser/mobil/";
    private static final String RECEIPTS = HOST + "/einkaeufe/mobil/belege/";
    private static final String PAIRING_REVOKED = "Kopplung ungültig oder widerrufen";
    static String webUrl(String path) { return HOST + path; }
    private static final String ALIAS = "lunch-poc-v1";
    private static final Object LOCK = new Object();
    private static final Object NETWORK = new Object();
    private static JSONObject state;
    private static volatile String message = "";
    private final Context context;
    private final AtomicFile file;
    private final String boundToken;

    Store(Context ctx) {
        this(ctx,false);
    }

    Store(Context ctx, boolean bindToPairing) {
        context = ctx.getApplicationContext();
        file = new AtomicFile(new File(context.getNoBackupFilesDir(), "lunch.enc"));
        synchronized (LOCK) {
            if (state == null) {
                try {
                    byte[] raw = file.readFully();
                    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                    cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, raw, 0, 12));
                    state = new JSONObject(new String(cipher.doFinal(raw, 12, raw.length-12), StandardCharsets.UTF_8));
                } catch (FileNotFoundException empty) {
                    state = new JSONObject();
                } catch (Exception error) {
                    throw new IllegalStateException("Lokale Daten konnten nicht entschlüsselt werden.", error);
                }
                VoiceRecording.cleanInterruptedStart(context);
                JSONArray modules = state.optJSONArray("modules");
                if (state.optString("token").isEmpty() || state.optBoolean("revoked")
                        || modules == null || !contains(modules, "tasks")) clearVoice();
            }
            boundToken = bindToPairing ? state.optString("token") : null;
        }
    }

    private static SecretKey cachedKey;
    private static synchronized SecretKey key() throws Exception {
        if (cachedKey!=null) return cachedKey;
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        if (keys.containsAlias(ALIAS)) return cachedKey=(SecretKey) keys.getKey(ALIAS, null);
        KeyGenerator generator = KeyGenerator.getInstance("AES", "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build());
        return cachedKey=generator.generateKey();
    }

    private static JSONObject object(JSONObject parent, String key) {
        JSONObject value = parent.optJSONObject(key);
        return value == null ? new JSONObject() : value;
    }

    private static JSONObject copy(JSONObject source) throws JSONException {
        JSONObject target = new JSONObject();
        for (Iterator<String> it = source.keys(); it.hasNext();) {
            String name = it.next();
            target.put(name, source.get(name));
        }
        return target;
    }

    private void commit(JSONObject next) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key());
        byte[] encrypted = cipher.doFinal(next.toString().getBytes(StandardCharsets.UTF_8));
        FileOutputStream out = file.startWrite();
        try {
            out.write(cipher.getIV());
            out.write(encrypted);
            file.finishWrite(out);
            state = next;
        } catch (IOException failure) {
            file.failWrite(out);
            throw failure;
        }
    }

    String scope() {
        synchronized (LOCK) { return state.optString("scope", "unpaired"); }
    }

    String pairing() {
        synchronized (LOCK) { return state.optString("token"); }
    }

    private boolean samePairing() {
        return boundToken == null || boundToken.equals(pairing());
    }

    String notificationScope() {
        synchronized (LOCK) { return state.optString("notification_scope"); }
    }

    boolean module(String key) {
        synchronized (LOCK) {
            JSONArray modules = state.optJSONArray("modules");
            if (!cacheAllowed() || modules == null) return false;
            return contains(modules, key);
        }
    }

    int[] departureSettings() {
        synchronized (LOCK) {
            if (!module("timeline")) return new int[]{0, 60};
            JSONObject settings = object(state, "departure_settings");
            int minutes = settings.optInt("duration_minutes", 5);
            int seconds = settings.optInt("interval_seconds", 60);
            if (minutes < 1 || minutes > 15) minutes = 5;
            if (seconds != 30 && seconds != 45 && seconds != 60 && seconds != 90 && seconds != 120) seconds = 60;
            return new int[]{settings.optBoolean("enabled", true) ? minutes : 0, seconds};
        }
    }

    private static String cacheModule(String name) {
        switch (name) {
            case "trips": return "vacations";
            case "reminders": case VOICE_COMPOSER: return "tasks";
            default: return "timeline";
        }
    }

    private static String endpointModule(String endpoint) {
        if (endpoint.startsWith("receipt")) return "purchases";
        switch (endpoint) {
            case "koppeln": case "module": return null;
            case "daten": case "speichern": case "loeschen": return "lunch";
            case "reisen": case "shared-trips": return "vacations";
            case "reminders": case "voice": case "voice-save": return "tasks";
            case "water-photo": case "water-previous": case "water-confirm": return "water";
            case "weight": case "weight-photo": return "health";
            case "tracks": return "tracks";
            default: return "timeline";
        }
    }

    private JSONObject profile(String token) throws Exception {
        return profile(token, false);
    }

    private JSONObject profile(String token, boolean newPairing) throws Exception {
        JSONObject profile = request("module", null, null, token, newPairing);
        UUID.fromString(profile.getString("account"));
        profile.getJSONArray("modules");
        return profile;
    }

    private void broadcastProfile() {
        context.sendBroadcast(new android.content.Intent(PROFILE_CHANGED).setPackage(context.getPackageName()));
    }

    private void applyProfile(JSONObject profile, String token) throws Exception {
        boolean lostTasks, lostLocation;
        String account = profile.getString("account");
        boolean accountChanged;
        synchronized (LOCK) {
            String previous = state.optString("account");
            accountChanged = token.equals(pairing()) && !previous.isEmpty() && !account.equals(previous);
        }
        if (accountChanged) {
            revokeSync(token);
            throw new IOException("Konto der Kopplung geändert.");
        }
        synchronized (CACHE) {
            synchronized (LOCK) {
                checkServerAccess(token, null);
                String previous = state.optString("account");
                if (!previous.isEmpty() && !account.equals(previous))
                    throw new IOException("Konto der Kopplung geändert.");
                JSONArray modules = profile.getJSONArray("modules");
                JSONArray old = state.optJSONArray("modules");
                JSONObject departure = contains(modules, "timeline") ? profile.optJSONObject("departure_settings") : null;
                if (!previous.isEmpty() && old != null && old.toString().equals(modules.toString())) {
                    if (!String.valueOf(state.optJSONObject("departure_settings")).equals(String.valueOf(departure))) {
                        commit(copy(state).put("departure_settings", departure));
                    }
                    return;
                }
                boolean hadTasks = module("tasks");
                boolean hadTimeline = module("timeline");
                boolean hadTracks = module("tracks");
                JSONObject next = copy(state).put("account", account).put("modules", modules)
                        .put("departure_settings", departure);
                if (hadTasks && !contains(modules, "tasks")) {
                    JSONObject reminders = readCache("reminders");
                    if (reminders.has("pending")) next.put("remindersOutbox", reminders.getJSONArray("pending"));
                }
                if (!contains(modules, "lunch")) next.remove("entries");
                if (!contains(modules, "water")) next.remove("waterLatest");
                if (!contains(modules, "health")) next.remove("weightLatest");
                if (previous.isEmpty()) {
                    // This token already existed before profiles. Its data belongs to its verified account.
                    next.put("scope", "");
                    next.put("notification_scope", UUID.randomUUID().toString());
                    cacheFile("trips").delete();
                }
                commit(next);
                lostTasks = hadTasks && !module("tasks") || old == null;
                lostLocation = hadTimeline && !module("timeline") || hadTracks && !module("tracks");
            }
            if (!module("tasks")) {
                cacheFile("reminders").delete();
                clearVoice();
            }
            if (!module("vacations")) cacheFile("trips").delete();
            if (!module("timeline")) {
                for (String name : new String[]{"drive", "drives", "today"}) cacheFile(name).delete();
                File[] files = context.getNoBackupFilesDir().listFiles();
                if (files != null) {
                    for (File entry : files) {
                        if (entry.getName().matches("mobile-road[a-z]{16}[.]enc")) new AtomicFile(entry).delete();
                    }
                }
            }
        }
        if (lostLocation) new android.os.Handler(android.os.Looper.getMainLooper())
                .post(() -> Tracking.suspend(context));
        if (lostTasks) Reminders.revoke(context);
        broadcastProfile();
    }

    private static boolean contains(JSONArray values, String key) {
        for (int i = 0; i < values.length(); i++) {
            if (key.equals(values.optString(i))) return true;
        }
        return false;
    }

    JSONObject vehicleState() throws JSONException {
        synchronized (LOCK) { return new JSONObject(object(state,"vehicles").toString()); }
    }

    void saveVehicleState(JSONObject value,long expectedGeneration) throws Exception {
        synchronized (LOCK) {
            if (object(state,"vehicles").optLong("generation")!=expectedGeneration)
                throw new IOException("Fahrzeuge inzwischen geändert. Bitte erneut öffnen.");
            commit(copy(state).put("vehicles",new JSONObject(value.toString())));
        }
    }

    JSONObject vehicleRequest(JSONObject body) throws Exception {
        String token;
        synchronized (LOCK) { token=state.getString("token"); }
        return request("fahrzeuge",body,token);
    }

    static SecretKey trackKey() throws Exception { return key(); }

    JSONArray wifiPlaces() {
        synchronized (LOCK) {
            JSONArray rows = state.optJSONArray("wifi_places");
            if (rows == null) return new JSONArray();
            try {
                return new JSONArray(rows.toString());
            } catch (JSONException failure) {
                throw new IllegalStateException("Bekannte Orte konnten nicht gelesen werden.", failure);
            }
        }
    }

    long wifiGeneration() {
        synchronized (LOCK) { return state.optLong("wifi_generation",0); }
    }

    void saveWifiPlaces(JSONArray rows,long generation) throws Exception {
        synchronized (LOCK) {
            if (rows.length()>256) throw new IllegalArgumentException();
            if (generation!=wifiGeneration()) throw new ConcurrentModificationException();
            commit(copy(state).put("wifi_places",new JSONArray(rows.toString()))
                .put("wifi_generation",generation+1));
        }
    }

    boolean wifiConflict() {
        synchronized (LOCK) { return state.has("wifi_remote"); }
    }

    boolean wifiConflictNeedsRefresh() {
        synchronized (LOCK) { return wifiConflict() && !state.optBoolean("wifi_multi_ssid"); }
    }

    JSONArray wifiRemote() throws JSONException {
        synchronized (LOCK) { return new JSONArray(state.getJSONArray("wifi_remote").toString()); }
    }

    void resolveWifi(boolean useWeb,long generation) throws Exception {
        synchronized (LOCK) {
            if (generation!=wifiGeneration() || wifiConflictNeedsRefresh()) throw new ConcurrentModificationException();
            JSONArray remote=state.getJSONArray("wifi_remote");
            JSONObject next=copy(state).put("wifi_base",remote).put("wifi_generation",generation+1);
            next.remove("wifi_remote");
            if (useWeb) next.put("wifi_places",remote);
            commit(next);
        }
    }

    private void syncPlaces(String token) throws Exception {
        long revision, generation;
        JSONArray local, base;
        boolean fullBase, pendingConflict;
        synchronized (LOCK) {
            fullBase = state.optBoolean("wifi_multi_ssid");
            pendingConflict = wifiConflict();
            if (fullBase && pendingConflict) return;
            generation=wifiGeneration();
            revision=state.optLong("wifi_revision",0);
            local=wifiPlaces();
            base=state.optJSONArray("wifi_base");
            if (base==null) base=new JSONArray();
        }
        Map<String,Map<String,String>> phone=WifiPlaces.groups(local);
        Map<String,Map<String,String>> before=WifiPlaces.groups(base);
        boolean localEdits = !phone.equals(before);
        // An older phone may have the current revision but only the first SSID of each place.
        // Pull the full state before using that revision to publish any local changes.
        boolean writing = fullBase && localEdits;
        JSONObject body=new JSONObject().put("multi_ssid", true);
        if (writing) {
            JSONArray rows = WifiPlaces.flatten(phone);
            if (rows == null) throw new IOException("Ungültige bekannte Orte");
            body.put("revision",revision).put("places",rows);
        }
        JSONObject answer;
        try { answer=request("wlan-orte",body,token); }
        catch (ApiError error) { if (error.code==404) return; throw error; }
        JSONArray remote=answer.getJSONArray("places");
        long rev=answer.getLong("revision");
        Map<String,Map<String,String>> web=WifiPlaces.groups(remote);
        if (rev<0 || WifiPlaces.flatten(web)==null) throw new IOException("Ungültige bekannte Orte");
        boolean conflict=answer.getBoolean("conflict");
        if (writing && !conflict && !phone.equals(web)) throw new IOException("Bekannte Orte nicht bestätigt");
        if (pendingConflict) {
            conflict = !phone.equals(web);
        } else if (conflict || (!fullBase && localEdits)) {
            conflict = true;
            Map<String,Map<String,String>> merged=WifiMerge.combine(before,phone,web);
            JSONArray combined=merged==null?null:WifiPlaces.flatten(merged);
            if (combined!=null) {
                if (!merged.equals(web)) {
                    synchronized (LOCK) {
                        if (generation!=wifiGeneration() || !token.equals(state.optString("token"))
                                || state.optBoolean("revoked")) return;
                    }
                    answer=request("wlan-orte",new JSONObject().put("multi_ssid",true)
                        .put("revision",rev).put("places",combined),token);
                    if (answer.getBoolean("conflict")) throw new IOException("Bekannte Orte wurden erneut geändert");
                    remote=answer.getJSONArray("places");
                    rev=answer.getLong("revision");
                    web=WifiPlaces.groups(remote);
                    if (rev<0 || !web.equals(merged)) throw new IOException("Bekannte Orte nicht bestätigt");
                    writing = true;
                }
                conflict=false;
            }
        }
        synchronized (LOCK) {
            if (!token.equals(state.optString("token")) || state.optBoolean("revoked")) return;
            if (generation!=wifiGeneration()) {
                // A concurrent edit stays local. Remember only an acknowledged phone write.
                if (writing && !conflict && phone.equals(web))
                    commit(copy(state).put("wifi_base",remote).put("wifi_revision",rev).put("wifi_multi_ssid",true));
                return;
            }
            if (fullBase && !conflict && revision==rev && phone.equals(web) && before.equals(web)) return;
            JSONObject next=copy(state).put("wifi_revision",rev).put("wifi_multi_ssid",true);
            if (conflict) {
                commit(next.put("wifi_remote",remote).put("wifi_generation",generation+1));
                return;
            }
            next.remove("wifi_remote");
            next.put("wifi_base",remote);
            if (!phone.equals(web)) next.put("wifi_places",remote);
            if (pendingConflict || !phone.equals(web)) next.put("wifi_generation",generation+1);
            commit(next);
        }
        if (!phone.equals(web)) {
            String connected=SyncJob.wifi(context);
            if (WifiPlaces.home(context)!=null) Diary.prefs(context).edit().remove("home").apply();
            if (connected!=null && !WifiPlaces.forNetwork(local,connected).equals(WifiPlaces.forNetwork(remote,connected))) {
                new android.os.Handler(android.os.Looper.getMainLooper()).post(()->WifiStay.changed(context));
            }
        }
    }

    // Each cache is separate so location updates and lunch edits never rewrite a route.
    // Bind ciphertext to its purpose and the current device pairing.
    private static final Object CACHE=new Object();

    private AtomicFile cacheFile(String name) {
        if (!name.matches("[a-z]{1,24}")) throw new IllegalArgumentException("Unbekannter Speicher");
        return new AtomicFile(new File(context.getNoBackupFilesDir(), "mobile-"+name+".enc"));
    }

    private byte[] binding(String name) throws JSONException {
        synchronized (LOCK) {
            return (name+"\n"+state.getString("token")).getBytes(StandardCharsets.UTF_8);
        }
    }

    boolean cacheAllowed() {
        return paired();
    }

    boolean canSync() {
        synchronized (LOCK) { return paired() && !state.optBoolean("revoked"); }
    }

    boolean pairingRevoked() {
        synchronized (LOCK) { return paired() && state.optBoolean("revoked"); }
    }

    JSONObject cachedWeight() {
        synchronized (LOCK) {
            return canSync() && module("health") ? object(state, "weightLatest") : new JSONObject();
        }
    }

    void queueWeightPhoto(String id, Instant measuredAt, byte[] jpeg, JSONObject analysis,
                          String confirmed) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(pairing(), "health");
            WeightPhotoQueue.prune(context);
            new WeightPhotoQueue(context, state.getString("account")).put(id, measuredAt, jpeg, analysis, confirmed);
        }
        SyncJob.schedule(context);
    }

    private void syncWeightPhotos(String token) throws Exception {
        String account;
        synchronized (LOCK) {
            checkServerAccess(token, "health");
            account = state.getString("account");
        }
        new WeightPhotoQueue(context, account).drain(body -> request("weight-photo", body, token));
    }

    JSONObject weightOutbox() {
        synchronized (LOCK) {
            return canSync() && module("health") ? object(state, "weightOutbox") : new JSONObject();
        }
    }

    void queueWeight(String id, String kilograms, int tareGrams, String measuredAt) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(pairing(), "health");
            JSONObject rows = copy(object(state, "weightOutbox"));
            if (!rows.has(id)) {
                rows.put(id, new JSONObject().put("client_id", id).put("kilograms", kilograms)
                        .put("tare_grams", Integer.toString(tareGrams))
                        .put("measured_at", measuredAt));
                commit(copy(state).put("weightOutbox", rows));
            }
        }
        SyncJob.schedule(context);
    }

    JSONObject weightTareChange() {
        synchronized (LOCK) {
            return canSync() && module("health") ? object(state, "weightTareChange") : new JSONObject();
        }
    }

    int weightTare() {
        synchronized (LOCK) {
            JSONObject change = weightTareChange();
            if (!change.optBoolean("conflict") && change.has("tare_grams")) return change.optInt("tare_grams");
            return cachedWeight().optInt("tare_grams", WeightValue.DEFAULT_TARE_GRAMS);
        }
    }

    void queueWeightTare(int grams, long version, String expectedChange) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(pairing(), "health");
            JSONObject current = weightTareChange();
            if (!current.optString("id").equals(expectedChange) || tareVersion(cachedWeight()) != version)
                throw new IOException("Die Tara wurde inzwischen geändert.");
            JSONObject change = new JSONObject().put("id", UUID.randomUUID().toString())
                    .put("tare_grams", grams).put("tare_version", version);
            commit(copy(state).put("weightTareChange", change));
        }
        weightChanged();
        SyncJob.schedule(context);
    }

    void discardWeightTare(String expectedChange) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(pairing(), "health");
            JSONObject change = weightTareChange();
            if (!change.optBoolean("conflict") || !change.optString("id").equals(expectedChange)) return;
            commit(copy(state).put("weightTareChange", (Object)null));
        }
        weightChanged();
    }

    private static long tareVersion(JSONObject latest) {
        return latest.optLong("tare_version", 0);
    }

    private void updateWeightTare(String token, JSONObject sent, JSONObject reply, boolean conflict) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(token, "health");
            JSONObject latest = copy(object(state, "weightLatest"));
            int grams = reply.getInt("tare_grams");
            long version = reply.getLong("tare_version");
            if (grams < 0 || grams > WeightValue.MAX_TARE_GRAMS || version < 0)
                throw new IOException("Ungültige Tara.");
            latest.put("tare_grams", grams).put("tare_version", version);
            JSONObject current = weightTareChange();
            if (current.has("id")) {
                if (conflict && current.optInt("tare_grams") != grams)
                    current = copy(current).put("conflict", true);
                else if (current.optInt("tare_grams") == grams || current.optString("id").equals(sent.optString("id")))
                    current = null;
                else current = copy(current).put("tare_version", version);
            }
            commit(copy(state).put("weightLatest", latest).put("weightTareChange", current));
        }
        weightChanged();
    }

    private void syncWeightTare(String token) throws Exception {
        JSONObject change = weightTareChange();
        if (!change.has("id") || change.optBoolean("conflict")) return;
        JSONObject body = new JSONObject().put("tare_grams", change.getInt("tare_grams"))
                .put("tare_version", change.getLong("tare_version"));
        try {
            updateWeightTare(token, change, request("weight", body, token), false);
        } catch (ApiError conflict) {
            if (conflict.code != 409) throw conflict;
            updateWeightTare(token, change, request("weight", null, token), true);
        }
    }

    void discardRejectedWeight(String id) throws Exception {
        synchronized (LOCK) {
            checkServerAccess(pairing(), "health");
            JSONObject rows = copy(object(state, "weightOutbox"));
            if (!object(rows, id).optBoolean("rejected")) return;
            rows.remove(id);
            commit(copy(state).put("weightOutbox", rows));
        }
        weightChanged();
    }

    void refreshWeight() throws Exception {
        synchronized (NETWORK) {
            WeightPhotoQueue.prune(context);
            if (canSync() && module("health") && SyncJob.reachable(context)) syncWeight(pairing());
        }
    }

    private void weightChanged() {
        context.sendBroadcast(new android.content.Intent(WEIGHT_CHANGED).setPackage(context.getPackageName()));
    }

    // Idempotent client IDs survive timeouts and are kept with the account when unpairing.
    private void syncWeight(String token) throws Exception {
        syncWeightTare(token);
        List<String> ids = new ArrayList<>();
        synchronized (LOCK) { object(state, "weightOutbox").keys().forEachRemaining(ids::add); }
        for (String id : ids) {
            JSONObject row;
            synchronized (LOCK) { row = object(object(state, "weightOutbox"), id); }
            if (row.optBoolean("rejected")) continue;
            boolean rejected = false;
            JSONObject reply = null;
            try {
                JSONObject body = row.has("tare_grams") ? row : copy(row).put("tare_grams", "0");
                reply = request("weight", body, token);
                reply.getBoolean("exported");
                reply.getBoolean("write_authorized");
            } catch (ApiError invalid) {
                if (invalid.code != 400 && invalid.code != 409) throw invalid;
                rejected = true;
            }
            synchronized (LOCK) {
                checkServerAccess(token, "health");
                JSONObject rows = copy(object(state, "weightOutbox"));
                JSONObject latest = object(state, "weightLatest");
                if (rejected) rows.put(id, copy(row).put("rejected", true));
                else {
                    rows.remove(id);
                    Instant old = WeightValue.time(latest.optString("measured_at"));
                    Instant measured = WeightValue.time(row.getString("measured_at"));
                    if (old == null || measured.isAfter(old)) {
                        BigDecimal raw = WeightValue.parse(row.getString("kilograms"));
                        int grams = row.optInt("tare_grams", 0);
                        latest = copy(latest).put("kilograms", WeightValue.net(raw, grams).toPlainString())
                                .put("measured_at", row.getString("measured_at"));
                    }
                    latest = copy(latest).put("write_authorized", reply.getBoolean("write_authorized"));
                    if (reply.has("connected")) latest.put("connected", reply.getBoolean("connected"));
                }
                commit(copy(state).put("weightOutbox", rows).put("weightLatest", latest));
            }
            weightChanged();
        }
        JSONObject latest = request("weight", null, token);
        latest.getBoolean("write_authorized");
        latest.getBoolean("connected");
        if (!latest.isNull("kilograms") && (WeightValue.parse(latest.getString("kilograms")) == null
                || WeightValue.time(latest.getString("measured_at")) == null)) {
            throw new IOException("Ungültiges letztes Gewicht.");
        }
        synchronized (LOCK) {
            checkServerAccess(token, "health");
            commit(copy(state).put("weightLatest", latest));
        }
        weightChanged();
    }

    private void revokeSync(String token) throws Exception {
        synchronized (CACHE) {
            synchronized (LOCK) {
                if (!token.equals(state.optString("token")) || state.optBoolean("revoked")) return;
                commit(copy(state).put("revoked", true));
            }
            clearVoice();
            SyncJob.cancel(context);
        }
        broadcastProfile();
    }

    JSONObject cache(String name) {
        synchronized (CACHE) {
            if (!module(cacheModule(name))) return new JSONObject();
            JSONObject data = readCache(name);
            if ("reminders".equals(name)) {
                synchronized (LOCK) {
                    try {
                        if (state.has("remindersOutbox"))
                            data = new JSONObject().put("pending",state.optJSONArray("remindersOutbox"));
                    }
                    catch (JSONException invalid) { throw localFailure(invalid); }
                }
            }
            return data;
        }
    }

    private JSONObject readCache(String name) {
        try {
            byte[] raw=cacheFile(name).readFully();
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,raw,0,12));
            cipher.updateAAD(binding(name));
            return new JSONObject(new String(cipher.doFinal(raw,12,raw.length-12),StandardCharsets.UTF_8));
        } catch (Exception stale) {
            // A cache is replaceable. Never show content from another pairing.
            return new JSONObject();
        }
    }

    void cache(String name, JSONObject value) throws Exception {
        synchronized (CACHE) {
            AtomicFile dest=cacheFile(name);
            if (!module(cacheModule(name))) throw new IOException("Modul derzeit nicht verfügbar.");
            if (value==null) { dest.delete(); return; }
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,key());
            cipher.updateAAD(binding(name));
            byte[] data=cipher.doFinal(value.toString().getBytes(StandardCharsets.UTF_8));
            FileOutputStream out=dest.startWrite();
            try {
                out.write(cipher.getIV());
                out.write(data);
                dest.finishWrite(out);
                if ("reminders".equals(name)) {
                    synchronized (LOCK) {
                        if (state.has("remindersOutbox")) commit(copy(state).put("remindersOutbox", (Object)null));
                    }
                }
            } catch (IOException failure) {
                dest.failWrite(out);
                throw failure;
            }
        }
    }

    JSONObject fetch(String endpoint) throws Exception {
        if (!paired()) throw new IOException("Bitte zuerst auf der Startseite koppeln.");
        if (!SyncJob.reachable(context)) throw new IOException("Heimnetz oder VPN erforderlich.");
        synchronized (NETWORK) {
            String token=pairing();
            applyProfile(profile(token), token);
            return request(endpoint,null,token);
        }
    }

    private static long waterGeneration;

    String cachedWaterLabel() {
        synchronized (LOCK) {
            JSONObject row = state.optJSONObject("waterLatest");
            if (row != null && waterClient().available()) {
                ZoneId zone = ZoneId.of("Europe/Berlin");
                ZonedDateTime now = ZonedDateTime.now(zone);
                ZonedDateTime at = Instant.parse(row.optString("measured_at")).atZone(zone);
                if (!at.isAfter(now) && (row.isNull("removed_at")
                        || now.toInstant().isBefore(Instant.parse(row.optString("removed_at"))))) {
                    boolean yesterday = at.toLocalDate().equals(now.toLocalDate().minusDays(1));
                    String date = at.format(DateTimeFormatter.ofPattern(yesterday ? "dd.MM., HH:mm" : "dd.MM.yyyy, HH:mm"));
                    return (yesterday ? "Vortag" : "Letzter Stand") + " (" + date + "): "
                            + row.optString("value").replace('.', ',') + " m³";
                }
            }
            return "Kein Vergleichsstand auf diesem Gerät";
        }
    }

    WaterClient waterClient() {
        synchronized (LOCK) {
            return new WaterClient(state.optString("token"));
        }
    }

    final class WaterClient {
        private final String token;

        private WaterClient(String token) {
            this.token = token;
        }

        boolean available() {
            synchronized (LOCK) {
                return !token.isEmpty() && token.equals(state.optString("token"))
                        && module("water");
            }
        }

        JSONObject recognize(byte[] jpeg, String capture) throws Exception {
            return send("water-photo", new JSONObject().put("capture",capture), jpeg);
        }

        String previousReading() throws Exception {
            long generation;
            synchronized (LOCK) { generation = waterGeneration; }
            JSONObject reply = send("water-previous", new JSONObject(), null);
            synchronized (LOCK) {
                if (!available()) throw new IOException("Kopplung aufgehoben.");
                if (generation == waterGeneration) remember(reply);
            }
            return reply.getString("label");
        }

        // Called under LOCK. A late refresh must not overwrite a newer confirmation.
        private void remember(JSONObject reply) throws Exception {
            if (!reply.has("latest") || !available()) return;
            JSONObject row = reply.optJSONObject("latest");
            if (row != null) {
                Instant.parse(row.getString("measured_at"));
                if (!row.isNull("removed_at")) Instant.parse(row.getString("removed_at"));
                row.getString("value");
            }
            waterGeneration++;
            commit(copy(state).put("waterLatest", row));
        }

        JSONObject confirm(String ticket, String value, boolean pool, boolean cistern,
                           boolean watering, String note) throws Exception {
            JSONObject reply = send("water-confirm", new JSONObject().put("ticket", ticket).put("value", value)
                    .put("pool", pool).put("cistern", cistern).put("watering", watering)
                    .put("note", note), null);
            synchronized (LOCK) {
                try { remember(reply); }
                catch (Exception ignored) { /* Already saved on server. Retry cache on sync. */ }
            }
            return reply;
        }

        private JSONObject send(String endpoint, JSONObject body, byte[] jpeg) throws Exception {
            if (!available()) throw new IOException("Bitte zuerst auf der Startseite koppeln.");
            if (!SyncJob.reachable(context)) throw new IOException("Heimnetz oder VPN erforderlich.");
            return request(endpoint, body, jpeg, token);
        }
    }

    JSONArray localPoints(long from,long to) throws Exception {
        DiaryQueue queue;
        JSONObject old;
        synchronized (LOCK) {
            if (!module("timeline")) return new JSONArray();
            queue=DiaryQueue.get(context);
            old=object(state,"diary");
        }
        JSONArray points=queue.points(key(),from,to);
        for (Iterator<String> ids=old.keys();ids.hasNext();) {
            JSONObject row=old.optJSONObject(ids.next());
            if (row!=null && row.optLong("time")>=from && row.optLong("time")<to)
                points.put(copy(row));
        }
        return points;
    }

    JSONArray travelPending() {
        synchronized (LOCK) {
            if (!module("vacations")) return new JSONArray();
            JSONArray rows=state.optJSONArray("travel");
            try { return rows==null?new JSONArray():new JSONArray(rows.toString()); }
            catch (JSONException failure) { throw localFailure(failure); }
        }
    }

    void saveTravel(JSONObject entry) throws Exception {
        synchronized (LOCK) {
            if (!module("vacations")) throw new IOException("Reisen derzeit nicht verfügbar.");
            JSONObject request=copy(entry).put("request_id",UUID.randomUUID().toString());
            commit(copy(state).put("travel",travelPending().put(request)));
        }
        SyncJob.requestNow(context);
    }

    void removeRejectedTrip(String id) throws Exception {
        synchronized (LOCK) {
            JSONArray pending=travelPending();
            for (int i=0;i<pending.length();i++) {
                JSONObject row=pending.getJSONObject(i);
                if (row.optBoolean("rejected") && id.equals(row.optString("request_id"))) {
                    pending.remove(i);
                    commit(copy(state).put("travel",pending));
                    return;
                }
            }
        }
    }

    // The local trip UUID also identifies any notes entered before the first upload.
    // Store the server ID and remove the parent in one commit so a retry never
    // creates a duplicate trip or loses the association with an open editor.
    private void sendTrips(String token) throws Exception {
        JSONArray queued=travelPending();
        for (int i=0;i<queued.length();i++) {
            JSONObject row=queued.getJSONObject(i);
            if (row.optBoolean("rejected")) continue;
            String requestId=row.getString("request_id");
            String parent=row.optString("local_trip");
            boolean rejected=false;
            long created=0;
            if (!parent.isEmpty()) {
                long id;
                synchronized (LOCK) { id=object(state,"trip_ids").optLong(parent); }
                if (id==0) rejected=true;
                else {
                    row.remove("local_trip");
                    row.remove("caption");
                    row.put("id",id);
                }
            }
            if (!rejected) try {
                JSONObject ack=request("reisen",row,token);
                if (!ack.getBoolean("ok")) throw new IOException("Reise nicht bestätigt.");
                if (row.has("title")) created=ack.getLong("id");
            } catch (ApiError e) {
                if (e.code!=400 && e.code!=404 && e.code!=409 && e.code!=413) throw e;
                rejected=true;
            }
            synchronized (LOCK) {
                JSONArray pending=travelPending();
                for (int j=0;j<pending.length();j++) {
                    if (!pending.getJSONObject(j).getString("request_id").equals(requestId))
                        continue;
                    if (rejected) pending.getJSONObject(j).put("rejected",true);
                    else pending.remove(j);
                    JSONObject next=copy(state).put("travel",pending);
                    if (created>0) {
                        next.put("trip_ids",copy(object(state,"trip_ids")).put(requestId,created));
                    }
                    commit(next);
                    break;
                }
            }
        }
    }

    boolean paired() { synchronized (LOCK) { return samePairing() && !state.optString("token").isEmpty(); } }
    boolean pending() { synchronized (LOCK) { return module("lunch") && object(state,"pending").length()>0 || travelPending().length()>0; } }
    boolean conflict(String date) {
        synchronized (LOCK) { return module("lunch") && object(object(state,"pending"),date).optBoolean("conflict"); }
    }

    String status() {
        synchronized (LOCK) {
            int n = (module("lunch") ? object(state,"pending").length() : 0) + travelPending().length();
            String last = state.optString("last");
            String info = message.isEmpty() ? (last.isEmpty() ? "Noch kein Abgleich" : "Stand " + last) : message;
            return n == 0 ? info : info + " · " + n + " ausstehend";
        }
    }

    List<JSONObject> entries() {
        synchronized (LOCK) {
            if (!module("lunch")) return Collections.emptyList();
            TreeMap<String,JSONObject> result = new TreeMap<>(Collections.reverseOrder());
            String first = LocalDate.now(ZoneId.of("Europe/Berlin")).minusDays(13).toString();
            for (String section : new String[]{"entries","pending"}) {
                JSONObject rows = object(state,section);
                for (Iterator<String> it = rows.keys(); it.hasNext();) {
                    String date = it.next();
                    JSONObject row = object(rows,date);
                    if (section.equals("entries") && date.compareTo(first)<0) continue;
                    if (row.optBoolean("delete") && !row.optBoolean("conflict")) result.remove(date);
                    else result.put(date,row);
                }
            }
            return new ArrayList<>(result.values());
        }
    }

    void save(String date,String meal,String comment,String photo,String expected) { edit(date,meal,comment,photo,false,expected); }
    void delete(String date,String expected) { edit(date,"","","",true,expected); }
    void discard(String date) {
        synchronized (LOCK) {
            if (!conflict(date)) return;
            try {
                JSONObject rows = copy(object(state,"pending"));
                rows.remove(date);
                commit(copy(state).put("pending",rows));
                message = "";
            } catch (Exception e) { throw localFailure(e); }
        }
    }

    private IllegalStateException localFailure(Exception e) {
        return new IllegalStateException("Änderung konnte nicht lokal gespeichert werden.", e);
    }

    private void edit(String date,String meal,String comment,String photo,boolean delete,String expected) {
        synchronized (LOCK) {
            if (!module("lunch")) throw new IllegalStateException("Mittagessen derzeit nicht verfügbar.");
            if (conflict(date)) throw new IllegalStateException("Bitte zuerst den Konflikt klären.");
            try {
                JSONObject rows = copy(object(state,"pending"));
                JSONObject previous = rows.optJSONObject(date);
                JSONObject saved = object(object(state,"entries"),date);
                if (previous != null && previous.optBoolean("sent")) {
                    throw new IllegalStateException("Zuerst den begonnenen Abgleich abschließen.");
                }
                String version = previous == null ? saved.optString("version") : previous.optString("version");
                if (!version.equals(expected)) {
                    throw new IllegalStateException("Der Eintrag hat sich geändert. Bitte erneut öffnen.");
                }
                if (delete && version.isEmpty()) rows.remove(date);
                else {
                    String label = previous == null ? saved.optString("meal") : previous.optString("meal");
                    rows.put(date,new JSONObject().put("request_id",UUID.randomUUID().toString())
                        .put("version",version).put("date",date).put("delete",delete)
                        .put("meal",delete ? label : meal).put("comment",comment).put("photo",photo));
                }
                JSONObject cached = copy(object(state,"entries"));
                if (delete) cached.remove(date);
                commit(copy(state).put("entries",cached).put("pending",rows));
                message = "Lokal gespeichert";
            } catch (IllegalStateException e) { throw e; }
            catch (Exception e) { throw localFailure(e); }
        }
        SyncJob.schedule(context);
    }

    void pair(String code) throws Exception {
        synchronized (NETWORK) {
            if (canSync()) return;
            try {
                JSONObject reply = request("koppeln",new JSONObject().put("code",code),"");
                String token = reply.getString("token");
                JSONObject profile = profile(token, true);
                synchronized (CACHE) {
                    synchronized (LOCK) {
                        String account = profile.getString("account");
                        String currentAccount = state.optString("account");
                        if (!currentAccount.isEmpty() && !account.equals(currentAccount)) {
                            throw new ApiError(409, "Der Kopplungscode gehört zu einem anderen Konto. Verwende einen Code für das bisherige Konto.");
                        }
                        JSONArray modules = profile.getJSONArray("modules");
                        JSONObject departure = contains(modules, "timeline") ? profile.optJSONObject("departure_settings") : null;
                        JSONObject parked = parkCurrentPairing();
                        JSONObject restored = copy(object(parked, account));
                        parked.remove(account);
                        // Keep the last offline readings until the first successful refresh.
                        // A new pairing may have a smaller set of modules.
                        if (account.equals(currentAccount)) {
                            if (contains(modules, "water") && state.has("waterLatest"))
                                restored.put("waterLatest", state.getJSONObject("waterLatest"));
                            if (contains(modules, "health") && state.has("weightLatest"))
                                restored.put("weightLatest", state.getJSONObject("weightLatest"));
                            if (contains(modules, "lunch") && state.has("entries"))
                                restored.put("entries", state.getJSONObject("entries"));
                        }
                        commit(restored.put("parked", parked).put("token", token).put("account", account)
                                .put("scope", restored.optString("scope", "-" + account))
                                .put("notification_scope", UUID.randomUUID().toString())
                                .put("modules", modules).put("departure_settings", departure));
                        clearVoice();
                    }
                }
                message = "";
                SyncJob.schedule(context);
                broadcastProfile();
            } catch (Exception e) {
                message = e instanceof ApiError ? e.getMessage() : "Kopplung fehlgeschlagen. Verbindung zum Heimnetz prüfen.";
                throw e;
            }
        }
    }

    // Called under CACHE and LOCK. Read the reminder outbox before replacing the token
    // that binds its encrypted cache, and keep each account's other outboxes in its own scope.
    private JSONObject parkCurrentPairing() throws Exception {
        JSONObject parked = copy(object(state, "parked"));
        String account = state.optString("account");
        if (!account.isEmpty()) {
            JSONObject local = new JSONObject().put("scope", scope());
            for (String key : new String[]{"pending", "travel", "trip_ids", "diary", "wifi_places",
                    "wifi_base", "wifi_remote", "wifi_generation", "wifi_revision", "wifi_multi_ssid", "vehicles",
                    "remindersOutbox", "weightOutbox", "weightTareChange", "restDraft", "dozeDraft", "restNetwork"}) {
                if (state.has(key)) local.put(key, state.get(key));
            }
            JSONObject reminders = readCache("reminders");
            if (!local.has("remindersOutbox") && reminders.has("pending"))
                local.put("remindersOutbox", reminders.getJSONArray("pending"));
            parked.put(account, local);
        } else if (paired()) {
            // Keep unverified legacy data sealed, with nothing available to the next account.
            parked.put("legacy", copy(state).put("parked", (Object)null));
        }
        return parked;
    }

    void unpair() throws Exception {
        synchronized (NETWORK) {
            synchronized (CACHE) {
                synchronized (LOCK) {
                    commit(new JSONObject().put("parked", parkCurrentPairing()));
                    clearVoice();
                    message = "";
                }
            }
            Reminders.revoke(context);
            SyncJob.cancel(context);
        }
        broadcastProfile();
    }

    int queued() {
        synchronized (LOCK) {
            return object(state,"diary").length()+DiaryQueue.get(context).count("diary");
        }
    }

    int rests() { return DiaryQueue.get(context).count("rests"); }

    JSONObject restDraft() throws JSONException { return restDraft(false); }

    JSONObject restDraft(boolean doze) throws JSONException {
        String field=doze?"dozeDraft":"restDraft";
        synchronized (LOCK) {
            return state.has(field) ? copy(state.getJSONObject(field)) : null;
        }
    }

    String restNetwork() {
        synchronized (LOCK) { return state.optString("restNetwork",null); }
    }

    void checkpointWifiStay(String id, WifiPlaces.Place place, boolean exact, String currentNetwork, long now) {
        synchronized (LOCK) {
            JSONObject row = state.optJSONObject("restDraft");
            String savedNetwork = state.optString("restNetwork", null);
            if (!module("timeline") || row == null || row.has("end") || !"wifi".equals(row.optString("sensor"))
                    || !id.equals(row.optString("id")) || !place.poi.equals(row.optString("poi_id"))
                    || !place.matchesNetwork(savedNetwork) || !place.matchesNetwork(currentNetwork)) return;
            if (row.has("poi_lat")) {
                WifiResume saved = new WifiResume(row.optString("poi_id"), row.optString("poi_area"),
                    row.optDouble("poi_lat"), row.optDouble("poi_lon"), row.optInt("poi_radius"), savedNetwork);
                if (!saved.accepts(exact, place.poi, place.area, place.lat, place.lon, place.radius,
                        place.ssids, currentNetwork)) return;
            }
            SharedPreferences prefs = Diary.prefs(context);
            if (id.equals(prefs.getString(RestMonitor.WIFI_CONFIRMED_ID, ""))
                    && WifiHeartbeat.advances(now, prefs.getLong(RestMonitor.WIFI_CONFIRMED_TIME, 0))) {
                prefs.edit().putLong(RestMonitor.WIFI_CONFIRMED_TIME, now).apply();
            }
        }
    }

    void saveRest(JSONObject draft, boolean complete) throws Exception {
        saveRest(draft,complete,null);
    }

    void saveRest(JSONObject draft, boolean complete,String network) throws Exception {
        synchronized (LOCK) {
            if (!module("timeline")) return;
            // A retry after a process interruption is safe: the server deduplicates by ID.
            if (complete) DiaryQueue.get(context).addRest(key(),draft);
            JSONObject next=copy(state);
            String sensor=draft.getString("sensor");
            String field=("doze".equals(sensor) || sensor.endsWith("_doze"))?"dozeDraft":"restDraft";
            // Local encrypted metadata only, never included in the wire payload.
            if (field.equals("restDraft")) next.put("restNetwork",complete?null:network);
            if (complete) next.remove(field);
            else next.put(field,draft);
            commit(next);
        }
        if (complete) DiaryUpload.offer(context);
    }

    static void addEvent(Context c, JSONObject event) throws Exception {
        if (!new Store(c).module("timeline")) return;
        DiaryQueue.get(c).addEvent(key(),event);
        // Wait for the measurement and its point to be committed together.
        if (!event.optString("kind").startsWith("sample_")) DiaryUpload.offer(c);
    }

    int events() { return DiaryQueue.get(context).count("events"); }

    int measurements() { return DiaryQueue.get(context).count("measurements"); }

    void enqueue(android.location.Location fix, boolean missed, JSONObject measurement) throws Exception {
        if (!module("timeline")) return;
        JSONObject point=null;
        if (fix!=null) {
            String id=UUID.randomUUID().toString();
            measurement.put("point",id);
            point=new JSONObject().put("id",id).put("time",fix.getTime())
                .put("app_version",Diary.appVersion(context)).put("lat",fix.getLatitude()).put("lon",fix.getLongitude())
                .put("accuracy",fix.getAccuracy()).put("session",measurement.getString("session"))
                .put("missed",missed);
            PointAltitude.capture(point,fix);
        }
        DiaryQueue.get(context).add(key(),point,measurement);
        DiaryUpload.offer(context);
    }

    // Drain points written by version 0.2 before sending newer rows.
    private void uploadDiary(String token) throws Exception {
        while (true) {
            JSONArray batch = new JSONArray();
            Set<String> ids = new HashSet<>();
            synchronized (LOCK) {
                JSONObject queue = object(state,"diary");
                Iterator<String> keys = queue.keys();
                while (keys.hasNext() && ids.size()<100) {
                    String id = keys.next();
                    ids.add(id);
                    batch.put(queue.getJSONObject(id));
                }
            }
            if (ids.isEmpty()) return;
            JSONArray ack = request("tagebuch",new JSONObject().put("diary",batch),token)
                .getJSONArray("diary_ids");
            Set<String> confirmed = new HashSet<>();
            for (int i=0; i<ack.length(); i++) confirmed.add(ack.getString(i));
            if (!confirmed.equals(ids)) throw new IOException("Standorte nicht bestätigt");
            synchronized (LOCK) {
                JSONObject remaining = copy(object(state,"diary"));
                for (String id : ids) remaining.remove(id);
                commit(copy(state).put("diary",remaining));
            }
        }
    }

    long lastFullSync() {
        return Diary.prefs(context).getLong(DiaryUpload.FULL,0);
    }

    void syncIfStale(long maxAgeMs) throws Exception {
        synchronized (NETWORK) {
            if (SyncTiming.due(System.currentTimeMillis(),lastFullSync(),maxAgeMs)
                    && canSync() && SyncJob.reachable(context)) sync();
        }
    }

    void syncDiaryIfDue() throws Exception {
        synchronized (NETWORK) {
            if (!canSync() || !module("timeline") || (queued()==0 && rests()==0 && measurements()==0 && events()==0
                    && overnightReceipt(restDraft(),System.currentTimeMillis())==null)
                    || !DiaryUpload.begin(context)) return;
            String token = pairing();
            applyProfile(profile(token), token);
            if (module("timeline")) uploadTracking(token,true);
        }
    }

    private String overnightReceipt(JSONObject row,long now) throws JSONException {
        if (row==null || row.has("end") || !"wifi".equals(row.optString("sensor"))
                || !row.has("poi_lat") || !row.has("poi_lon")) return null;
        return OvernightStay.due(row.getString("id"),row.getLong("start"),now,
            Diary.prefs(context).getString("overnight_receipt",""));
    }

    // Send a copy only. The original draft remains open until the real departure.
    private void uploadOvernightStay(String token, boolean quick) throws Exception {
        JSONObject row=restDraft();
        long now=System.currentTimeMillis();
        String receipt=overnightReceipt(row,now);
        if (receipt==null || !RestMonitor.confirmed(row.getString("id")) || !WifiStay.stillAt(context,row.optString("poi_id"))) return;
        String id=row.getString("id");
        row.put("end",now).put("reason","ongoing")
            .put("battery_end",JSONObject.NULL).put("plugged_end",JSONObject.NULL);
        try {
            JSONArray ids=trackingRequest(quick,"ruhephasen",
                new JSONObject().put("rests",new JSONArray().put(row)),token).getJSONArray("rest_ids");
            if (ids.length()==1 && id.equals(ids.optString(0))) {
                synchronized (LOCK) {
                    SharedPreferences prefs=Diary.prefs(context);
                    SharedPreferences.Editor edit=prefs.edit().putString("overnight_receipt",receipt);
                    if (RestMonitor.confirmed(id) && id.equals(prefs.getString(RestMonitor.WIFI_CONFIRMED_ID,"")))
                        edit.putLong(RestMonitor.WIFI_CONFIRMED_TIME,Math.max(now,prefs.getLong(RestMonitor.WIFI_CONFIRMED_TIME,0)));
                    edit.apply();
                }
            }
        } catch (ApiError error) {
            // Older servers only understand completed stays. Keep normal uploads working.
            if (error.code!=400) throw error;
        }
    }

    private void uploadTracking(String token, boolean quick) throws Exception {
        if (!quick) uploadDiary(token);
        DiaryQueue queue=DiaryQueue.get(context);
        queue.drain(key(),"diary", rows -> {
            PointAltitude.prepareUpload(context,rows);
            return trackingRequest(quick,"tagebuch",new JSONObject().put("diary",rows),token).getJSONArray("diary_ids");
        });
        queue.drain(key(),"rests", rows -> trackingRequest(quick,"ruhephasen",
            new JSONObject().put("rests",rows),token).getJSONArray("rest_ids"));
        uploadOvernightStay(token,quick);
        queue.drain(key(),"measurements", rows -> trackingRequest(quick,"messungen",
            new JSONObject().put("measurements",rows),token).getJSONArray("measurement_ids"));
        try {
            queue.drain(key(),"events", rows -> trackingRequest(quick,"diagnose",
                new JSONObject().put("events",rows),token).getJSONArray("event_ids"));
        } catch (ApiError error) {
            // A previous server may not yet have the diagnostic endpoint.
            if (error.code != 404) throw error;
        }
    }

    private JSONObject trackingRequest(boolean quick,String endpoint,JSONObject body,String token) throws Exception {
        if (quick && (!Diary.prefs(context).getBoolean(DiaryUpload.ENABLED,false)
                || !DiaryUpload.allowed(context))) throw new IOException("Upload pausiert");
        return request(endpoint,body,token);
    }

    boolean canOpenReceipts() {
        synchronized (LOCK) {
            return samePairing() && module("purchases") && !state.optString("account").isEmpty();
        }
    }

    ReceiptQueue receiptQueue() throws IOException {
        synchronized (LOCK) {
            if (!canOpenReceipts()) throw new IOException("Belege derzeit nicht verfügbar.");
            return new ReceiptQueue(context, state.optString("account"));
        }
    }

    void addReceiptPage(byte[] jpeg) throws Exception {
        synchronized (LOCK) {
            try (ReceiptQueue queue = receiptQueue()) {
                queue.addPage(jpeg);
            }
        }
    }

    JSONObject receiptInbox(long before, boolean sendPending) throws Exception {
        synchronized (NETWORK) {
            if (!canOpenReceipts()) throw new IOException("Belege derzeit nicht verfügbar.");
            String token = pairing();
            if (!SyncJob.reachable(context)) throw new IOException("Heimnetz oder VPN erforderlich.");
            if (sendPending) syncReceipts(token);
            String endpoint = before > 0 ? "receipt?before=" + before : "receipt";
            return request(endpoint, null, token);
        }
    }

    byte[] receiptPage(long scan, int page) throws Exception {
        if (scan < 1 || page < 1 || page > ReceiptQueue.MAX_PAGES) throw new IOException("Ungültige Seite.");
        synchronized (NETWORK) {
            if (!canOpenReceipts()) throw new IOException("Belege derzeit nicht verfügbar.");
            if (!SyncJob.reachable(context)) throw new IOException("Heimnetz oder VPN erforderlich.");
            return requestBytes("receipt/" + scan + "/seiten/" + page + "/", null, null, pairing(),
                    1024 * 1024, true, false);
        }
    }

    private void clearVoice() {
        VoiceRecording.clear(context);
        cacheFile(VOICE_COMPOSER).delete();
    }

    JSONObject voiceComposer() {
        synchronized (CACHE) {
            return canSync() ? cache(VOICE_COMPOSER) : new JSONObject();
        }
    }

    void voiceComposer(JSONObject value) throws Exception {
        synchronized (CACHE) {
            checkServerAccess(pairing(), "tasks");
            cache(VOICE_COMPOSER, value);
        }
    }

    List<VoiceRecording> voiceRecordings() {
        synchronized (CACHE) {
            return canSync() && module("tasks") ? VoiceRecording.pending(context) : Collections.emptyList();
        }
    }

    void addVoiceRecording(VoiceRecording recording, byte[] audio) throws Exception {
        if (audio.length == 0 || audio.length > VoiceRecording.MAX_BYTES)
            throw new IOException("Aufnahme ist leer oder zu groß.");
        synchronized (CACHE) {
            checkServerAccess(pairing(), "tasks");
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key());
            cipher.updateAAD(binding(recording.filename()));
            byte[] encrypted = cipher.doFinal(audio);
            AtomicFile dest = recording.file(context);
            FileOutputStream out = dest.startWrite();
            try {
                out.write(cipher.getIV());
                out.write(encrypted);
                dest.finishWrite(out);
            } catch (IOException failure) {
                dest.failWrite(out);
                throw failure;
            }
            if (!dest.getBaseFile().isFile()) {
                dest.delete();
                throw new IOException("Aufnahme konnte nicht lokal gespeichert werden.");
            }
        }
    }

    boolean deleteVoiceRecording(VoiceRecording recording) {
        synchronized (CACHE) {
            if (!module("tasks")) return false;
            AtomicFile dest = recording.file(context);
            dest.delete();
            return !dest.getBaseFile().exists();
        }
    }

    JSONObject voiceRecording(VoiceRecording recording, boolean transcribe) throws Exception {
        synchronized (NETWORK) {
            String token = pairing();
            checkServerAccess(token, "tasks");
            if (!SyncJob.reachable(context)) throw new ApiError(0, "Verbinde dich zum Senden mit WLAN oder VPN.");
            byte[] audio;
            synchronized (CACHE) {
                byte[] raw = recording.file(context).readFully();
                if (raw.length <= 28 || raw.length > VoiceRecording.MAX_BYTES + 28)
                    throw new IOException("Aufnahme ist leer oder zu groß.");
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, raw, 0, 12));
                cipher.updateAAD(binding(recording.filename()));
                audio = cipher.doFinal(raw, 12, raw.length - 12);
            }
            return voiceRequest(token, audio, recording.recordedAt, "audio/mp4", transcribe);
        }
    }

    JSONObject analyzeVoiceText(String text, long recordedAt) throws Exception {
        synchronized (NETWORK) {
            String token = pairing();
            checkServerAccess(token, "tasks");
            if (!SyncJob.reachable(context)) throw new ApiError(0, "Verbinde dich zum Senden mit WLAN oder VPN.");
            return voiceRequest(token, text.getBytes(StandardCharsets.UTF_8), recordedAt, "text/plain; charset=UTF-8", false);
        }
    }

    private JSONObject voiceRequest(String token, byte[] payload, long recordedAt, String contentType,
                                    boolean transcribe) throws Exception {
        return new JSONObject(new String(requestBytes("voice", null, payload, token, 65536, false,
                false, recordedAt, contentType, transcribe), StandardCharsets.UTF_8));
    }

    void saveVoiceTask(UUID id, VoiceRecording recording, JSONObject draft) throws Exception {
        synchronized (NETWORK) {
            String token = pairing();
            checkServerAccess(token, "tasks");
            if (recording != null && !recording.file(context).getBaseFile().isFile())
                throw new ApiError(0, "Die Aufnahme ist nicht mehr verfügbar.");
            if (!SyncJob.reachable(context)) throw new ApiError(0, "Verbinde dich zum Speichern mit WLAN oder VPN.");
            draft.put("id", id.toString());
            JSONObject reply = new JSONObject(new String(requestBytes("voice-save", draft, null, token,
                    65536, false, false), StandardCharsets.UTF_8));
            if (!reply.optBoolean("ok")) throw new ApiError(0, reply.optString("error", "Aufgabe konnte nicht gespeichert werden."));
            if (recording != null && !deleteVoiceRecording(recording))
                throw new ApiError(0, "Aufgabe gespeichert. Die Aufnahme konnte lokal nicht gelöscht werden. Erneut speichern oder die Aufnahme löschen.");
            if (recording == null && id.toString().equals(voiceComposer().optString("id"))) voiceComposer(null);
            SyncJob.requestNow(context);
        }
    }

    private void syncReceipts(String token) throws Exception {
        try (ReceiptQueue queue = receiptQueue()) {
            queue.drain(body -> request("receipt", body, token), () -> context.sendBroadcast(
                    new android.content.Intent(ReceiptActivity.SYNCED).setPackage(context.getPackageName())));
        }
    }

    void sync() throws Exception {
        synchronized (NETWORK) {
            WeightPhotoQueue.prune(context);
            if (!canSync()) return;
            if (!SyncJob.reachable(context)) {
                SyncJob.schedule(context);
                return;
            }
            boolean checkedReminders = false;
            try {
                String token = pairing();
                applyProfile(profile(token), token);
                Exception receiptFailure = null;
                if (canOpenReceipts()) {
                    try { syncReceipts(token); }
                    catch (Exception unavailable) { receiptFailure = unavailable; }
                }
                Exception weightFailure = null;
                if (module("health")) {
                    try { syncWeight(token); }
                    catch (Exception unavailable) { weightFailure = unavailable; }
                }
                Exception remindersFailure = null;
                if (module("tasks")) {
                    try { Reminders.sync(context, this, body -> request("reminders",body,token)); }
                    catch (Exception unavailable) {
                        Reminders.syncFailed(context,this);
                        remindersFailure = unavailable;
                    }
                }
                checkedReminders = true;
                if (module("lunch")) syncLunch(token);
                if (module("vacations")) {
                    sendTrips(token);
                    cache("trips",request("reisen",null,token));
                }
                if (module("timeline") && SyncJob.locationReachable(context)) {
                    uploadTracking(token,false);
                    syncPlaces(token);
                    VehicleStore.sync(this,context);
                }
                if (module("tracks") && (SyncJob.locationReachable(context) || !module("timeline")))
                    TrackStore.upload(context,body -> request("tracks",body,token));
                if (module("water")) {
                    try { waterClient().previousReading(); }
                    catch (Exception offline) { /* Keep the last confirmed reading for this account. */ }
                }
                Exception diagnosticFailure = null;
                if (module("health")) {
                    try { syncWeightPhotos(token); }
                    catch (Exception unavailable) { diagnosticFailure = unavailable; }
                }
                if (remindersFailure != null) throw remindersFailure;
                if (receiptFailure != null) throw receiptFailure;
                if (weightFailure != null) throw weightFailure;
                if (diagnosticFailure != null) throw diagnosticFailure;
                synchronized (LOCK) {
                    if (!canSync()) return;
                    String now = ZonedDateTime.now(ZoneId.of("Europe/Berlin")).format(DateTimeFormatter.ofPattern("dd.MM. HH:mm"));
                    commit(copy(state).put("last",now));
                    message = "";
                }
                Diary.prefs(context).edit().putLong(DiaryUpload.FULL,System.currentTimeMillis()).apply();
            } catch (Exception e) {
                if (pairingRevoked()) return;
                if (!checkedReminders) Reminders.syncFailed(context,this);
                message = e instanceof ApiError && ((ApiError)e).code < 500
                    ? e.getMessage() : "Abgleich vorgemerkt";
                SyncJob.schedule(context);
                throw new IOException(message,e);
            }
        }
    }

    private void syncLunch(String token) throws Exception {
        ArrayList<String> dates = new ArrayList<>();
        synchronized (LOCK) { object(state,"pending").keys().forEachRemaining(dates::add); }
        for (String date : dates) send(date, token);
        JSONArray entries = request("daten", null, token).getJSONArray("entries");
        JSONObject snapshot = new JSONObject();
        for (int i=0; i<entries.length(); i++) {
            JSONObject row = entries.getJSONObject(i);
            snapshot.put(row.getString("date"), row);
        }
        synchronized (LOCK) { commit(copy(state).put("entries", snapshot)); }
    }

    private void send(String date,String token) throws Exception {
        JSONObject row;
        synchronized (LOCK) {
            JSONObject rows = copy(object(state,"pending"));
            if (!rows.has(date) || conflict(date)) return;
            row = rows.getJSONObject(date);
        }
        boolean delete = row.getBoolean("delete");
        JSONObject payload = new JSONObject();
        String[] fields = delete ? new String[]{"date","request_id","version"} :
            new String[]{"date","request_id","version","meal","photo","comment"};
        for (String field : fields) payload.put(field,row.get(field));
        JSONObject reply;
        try {
            reply = request(delete ? "loeschen" : "speichern",payload,token);
        } catch (ApiError e) {
            if (e.code != 409 && e.code != 400 && e.code != 413) throw e;
            synchronized (LOCK) {
                JSONObject rows = copy(object(state,"pending"));
                rows.put(date,copy(row).put("sent",false).put("conflict",e.code==409));
                commit(copy(state).put("pending",rows));
            }
            if (e.code!=409) throw e;
            return;
        }
        synchronized (LOCK) {
            JSONObject rows = copy(object(state,"pending"));
            JSONObject cached = copy(object(state,"entries"));
            rows.remove(date);
            if (delete) cached.remove(date);
            else cached.put(date,copy(payload).put("version",reply.getString("version")));
            commit(copy(state).put("pending",rows).put("entries",cached));
        }
    }

    static final class ApiError extends IOException {
        final int code;
        ApiError(int code,String message) { super(message); this.code=code; }
    }

    private JSONObject request(String endpoint,JSONObject body,String token) throws Exception {
        return request(endpoint, body, null, token);
    }

    private JSONObject request(String endpoint, JSONObject body, byte[] jpeg, String token) throws Exception {
        return request(endpoint, body, jpeg, token, false);
    }

    private JSONObject request(String endpoint, JSONObject body, byte[] jpeg, String token,
                               boolean newPairing) throws Exception {
        return new JSONObject(new String(requestBytes(endpoint, body, jpeg, token, 16 * 1024 * 1024, false, newPairing),
                StandardCharsets.UTF_8));
    }

    private void checkServerAccess(String token, String module) throws IOException {
        synchronized (LOCK) {
            if (!token.equals(pairing()) || !paired()) throw new IOException("Kopplung aufgehoben.");
            if (!canSync()) throw new ApiError(401, PAIRING_REVOKED);
            if (module != null && !module(module)) throw new IOException("Modul derzeit nicht verfügbar.");
        }
    }

    private byte[] requestBytes(String endpoint, JSONObject body, byte[] jpeg, String token,
                                int maxBytes, boolean image, boolean newPairing) throws Exception {
        return requestBytes(endpoint, body, jpeg, token, maxBytes, image, newPairing, 0, null, false);
    }

    private byte[] requestBytes(String endpoint, JSONObject body, byte[] attachment, String token,
                                int maxBytes, boolean image, boolean newPairing, long recordedAt,
                                String voiceContentType, boolean transcribe) throws Exception {
        String module = endpointModule(endpoint);
        boolean usesCurrentPairing = !newPairing && !"koppeln".equals(endpoint);
        if (usesCurrentPairing) checkServerAccess(token, module);
        KeyStore roots = KeyStore.getInstance(KeyStore.getDefaultType());
        roots.load(null);
        try (InputStream pem=context.getAssets().open("ca.pem")) {
            roots.setCertificateEntry("local", CertificateFactory.getInstance("X.509").generateCertificate(pem));
        }
        TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trust.init(roots);
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null,trust.getTrustManagers(),null);
        String address;
        if (endpoint.startsWith("receipt")) {
            String suffix = endpoint.substring("receipt".length());
            address = RECEIPTS + (suffix.startsWith("/") ? suffix.substring(1) : suffix);
        } else switch (endpoint) {
            case "reminders": address = REMINDERS; break;
            case "voice": address = HOST + "/tasks/mobile/voice/"; break;
            case "voice-save": address = HOST + "/tasks/mobile/voice/save/"; break;
            case "shared-trips": address = BASE + "reisen/?shared=1"; break;
            case "water-photo": address = WATER + "foto/"; break;
            case "water-previous": address = WATER + "vortag/"; break;
            case "water-confirm": address = WATER + "speichern/"; break;
            case "weight": address = HOST + "/gesundheit/mobil/gewicht/"; break;
            case "weight-photo": address = HOST + "/gesundheit/mobil/gewicht/foto/"; break;
            default: address = BASE + endpoint + "/";
        }
        HttpsURLConnection http=(HttpsURLConnection)new URL(address).openConnection();
        try {
            http.setSSLSocketFactory(ssl.getSocketFactory());
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(6000);
            boolean voice = "voice".equals(endpoint);
            boolean voiceSave = "voice-save".equals(endpoint);
            http.setReadTimeout(voice ? 120000 : attachment == null && !endpoint.startsWith("receipt") ? 20000 : 45000);
            http.setRequestProperty("X-Rainer-App-Version", Diary.appVersion(context));
            if (!token.isEmpty()) http.setRequestProperty("Authorization","Bearer "+token);
            if (attachment != null) {
                http.setRequestMethod("POST");
                http.setDoOutput(true);
                http.setRequestProperty("Content-Type", voice ? voiceContentType : "image/jpeg");
                if (voice) {
                    http.setRequestProperty("X-Recorded-At", Long.toString(recordedAt));
                    if (transcribe) http.setRequestProperty("X-Voice-Mode", "transcribe");
                } else http.setRequestProperty("X-Water-Capture",body.getString("capture"));
                http.setFixedLengthStreamingMode(attachment.length);
                try (OutputStream out=http.getOutputStream()) {
                    out.write(attachment);
                }
            } else if (body!=null || "wlan-orte".equals(endpoint)) {
                // WLAN reads are POST {} even when no local changes need uploading.
                if (body==null) body=new JSONObject();
                http.setRequestMethod("POST");
                http.setDoOutput(true);
                http.setRequestProperty("Content-Type","application/json");
                try (OutputStream out=http.getOutputStream()) {
                    if (body.has("request_id") && (endpoint.equals("speichern") || endpoint.equals("loeschen"))) {
                        synchronized (LOCK) {
                            String date = body.getString("date");
                            JSONObject rows = copy(object(state,"pending"));
                            JSONObject current = object(rows,date);
                            if (!body.getString("request_id").equals(current.optString("request_id"))) {
                                throw new IOException("Änderung inzwischen ersetzt.");
                            }
                            if (!current.optBoolean("sent")) {
                                rows.put(date,copy(current).put("sent",true));
                                commit(copy(state).put("pending",rows));
                            }
                        }
                    }
                    String json = body.toString();
                    if (endpoint.equals("receipt")) json = json.replace("\\/", "/");
                    out.write(json.getBytes(StandardCharsets.UTF_8));
                }
            }
            int code=http.getResponseCode();
            if (code==401 && usesCurrentPairing) revokeSync(token);
            if (code==403 && module!=null) applyProfile(profile(token), token);
            if ((voice || voiceSave) && code >= 400 && code != 401 && code != 403) {
                String error = voiceError(http);
                if (!error.isEmpty()) throw new ApiError(code, error);
            }
            if (code!=200 && !(voiceSave && code==201)) throw new ApiError(code,token.isEmpty() ? "Kopplung fehlgeschlagen. Code prüfen." :
                code==401 ? PAIRING_REVOKED :
                code==403 ? "Modul derzeit nicht verfügbar" : "Abgleich fehlgeschlagen ("+code+")");
            if (image && !"image/jpeg".equals(http.getContentType())) throw new IOException("Ungültiges Belegbild.");
            try (InputStream in=http.getInputStream(); ByteArrayOutputStream data=new ByteArrayOutputStream()) {
                byte[] buffer=new byte[16384];
                for (int n;(n=in.read(buffer))!=-1;) {
                    if (data.size()+n>maxBytes) throw new IOException("Antwort zu groß");
                    data.write(buffer,0,n);
                }
                if (usesCurrentPairing) checkServerAccess(token, module);
                return data.toByteArray();
            }
        } finally { http.disconnect(); }
    }

    private static String voiceError(HttpsURLConnection http) {
        try (InputStream in = http.getErrorStream()) {
            if (in == null) return "";
            ByteArrayOutputStream data = new ByteArrayOutputStream();
            byte[] buffer = new byte[1024];
            for (int count; (count = in.read(buffer)) != -1;) {
                if (data.size() + count > 8192) return "";
                data.write(buffer, 0, count);
            }
            return new JSONObject(new String(data.toByteArray(), StandardCharsets.UTF_8)).optString("error");
        } catch (Exception unavailable) {
            return "";
        }
    }
}
