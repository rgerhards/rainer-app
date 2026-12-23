package net.gerhards.rainer.lunch;

import android.content.*;
import android.location.Location;
import android.os.BatteryManager;
import org.json.JSONArray;

final class Diary {
    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("diary", Context.MODE_PRIVATE);
    }

    // All callbacks arrive on the main looper. Share the distance anchor with
    // regular samples, even if a sync has already drained the queue.
    private static Location anchor;
    private static boolean liveScreen;

    static void screen(Context c, boolean active) {
        liveScreen = active;
        if (Tracking.until(c)==0) {
            if (active) begin(c);
            else battery(c);
        }
        if (!active) flush(c);
    }

    static void flush(Context c) {
        Store store = new Store(c);
        if (store.paired() && store.queued()>0 && !SyncJob.reachable(c)) SyncJob.schedule(c);
    }

    static void live(Context c, Location fix) {
        if (!liveScreen || !fix.hasAccuracy() || fix.getAccuracy()<=0
                || fix.getAccuracy()>prefs(c).getInt("accuracy",20)) return;
        if (System.currentTimeMillis()-prefs(c).getLong("batteryAt",0)>=60000L) battery(c);
        if (due(fix)) save(c,fix);
    }

    private static boolean due(Location fix) {
        return anchor == null || LiveSampling.due(
            fix.getElapsedRealtimeNanos()-anchor.getElapsedRealtimeNanos(),
            anchor.distanceTo(fix),anchor.getAccuracy(),fix.getAccuracy());
    }

    static void begin(Context c) {
        if (new Store(c).paired()) SyncJob.watch(c);
        anchor = null;
        prefs(c).edit().putLong("session",System.currentTimeMillis())
            .putString("recording",java.util.UUID.randomUUID().toString())
            .putBoolean("miss",false).apply();
        battery(c);
    }

    static void record(Context c, Location fix) {
        battery(c);
        if (liveScreen && fix != null && !due(fix)) return;
        save(c,fix);
    }

    private static void save(Context c, Location fix) {
        SharedPreferences p = prefs(c);
        SharedPreferences.Editor edit = p.edit().putLong("attempt", System.currentTimeMillis());
        if (fix != null) {
            try {
                Store store = new Store(c);
                store.enqueue(fix,p.getString("recording",null),p.getBoolean("miss",false));
                anchor = new Location(fix);
                edit.putLong("fix", fix.getTime()).putFloat("radius", fix.getAccuracy())
                    .remove("error");
                long now = System.currentTimeMillis();
                if (store.paired() && !SyncJob.reachable(c) && now - p.getLong("job", 0) >= 3600000L) {
                    SyncJob.schedule(c);
                    edit.putLong("job", now);
                }
            } catch (Exception e) {
                edit.putString("error", "Messpunkt konnte nicht gespeichert werden.")
                    .putBoolean("miss",true).apply();
                return;
            }
        }
        edit.putBoolean("miss", fix == null).apply();
    }

    // Only device charge levels are available here. Keep this history on-device.
    static synchronized void battery(Context c) {
        Intent b = c.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if (b == null) return;
        int level = b.getIntExtra(BatteryManager.EXTRA_LEVEL,-1);
        int scale = b.getIntExtra(BatteryManager.EXTRA_SCALE,0);
        if (level < 0 || scale <= 0) return;
        long now = System.currentTimeMillis();
        SharedPreferences p = prefs(c);
        try {
            JSONArray old = new JSONArray(p.getString("battery","[]"));
            JSONArray rows = new JSONArray();
            for (int i=0; i<old.length(); i++) {
                JSONArray row = old.getJSONArray(i);
                if (row.getLong(0) >= now-86400000L) rows.put(row);
            }
            rows.put(new JSONArray().put(now).put(Math.round(level*100f/scale))
                .put(b.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0).put(p.getLong("session",0)));
            p.edit().putLong("batteryAt",now).putString("battery",rows.toString()).apply();
        } catch (org.json.JSONException invalid) {
            p.edit().remove("battery").apply();
        }
    }
}
