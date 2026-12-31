package net.gerhards.rainer.lunch;

import android.content.*;
import android.location.Location;
import android.os.BatteryManager;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.UUID;

final class Diary {
    private static volatile String version;

    // Read once per process. Never stamp records at upload time after an update.
    static String appVersion(Context c) {
        if (version == null) {
            try {
                version = c.getPackageManager().getPackageInfo(c.getPackageName(),0).versionName;
            } catch (android.content.pm.PackageManager.NameNotFoundException ignored) {
                return null;
            }
        }
        return version;
    }

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("diary" + new Store(c).scope(), Context.MODE_PRIVATE);
    }

    // All callbacks arrive on the main looper. Share the distance anchor with
    // regular samples, even if a sync has already drained the queue.
    private static Location anchor;
    private static String reusablePoint;
    private static boolean liveScreen;

    static void reset() {
        anchor = null;
        reusablePoint = null;
        liveScreen = false;
        LastAltitude.clearPreview();
    }

    static void screen(Context c, boolean active) {
        liveScreen = active;
        RestMonitor.live(active);
        if (Tracking.until(c)==0) {
            if (active) begin(c);
            else battery(c);
        }
        if (!active) flush(c);
    }

    static void flush(Context c) {
        Store store = new Store(c);
        if (store.canSync() && (store.queued()>0 || store.measurements()>0 || store.rests()>0 || store.events()>0) && !SyncJob.reachable(c)) SyncJob.schedule(c);
    }

    static boolean live(Context c, Location fix, long durationMs, boolean first) {
        if (!liveScreen) return false;
        int target=prefs(c).getInt("accuracy",20);
        boolean keep=fix.hasAccuracy() && fix.getAccuracy()>0 && fix.getAccuracy()<=target && due(fix);
        // A continuous listener is one active request. Avoid a disk write per
        // second for unchanged or inaccurate fixes. Keep the whole elapsed interval.
        if (!first && !keep) return false;
        save(c,fix,keep,durationMs,"live",first?"first_fix":"fix",1,target,null,null);
        return true;
    }

    static void drivingPoint(Context c,Location fix) {
        save(c,fix,true,0,"live","fix",2,prefs(c).getInt("accuracy",20),null,null);
    }

    static void liveEnd(Context c, long durationMs) {
        save(c,null,false,durationMs,"live","cancelled",1,prefs(c).getInt("accuracy",20),null,null);
    }

    private static boolean due(Location fix) {
        return anchor == null || LiveSampling.due(
            fix.getElapsedRealtimeNanos()-anchor.getElapsedRealtimeNanos(),
            anchor.distanceTo(fix),anchor.getAccuracy(),fix.getAccuracy());
    }

    static void begin(Context c) {
        if (new Store(c).canSync()) SyncJob.watch(c);
        anchor = null;
        reusablePoint = null;
        prefs(c).edit().putLong("session",System.currentTimeMillis())
            .remove("last_point").putString("recording",java.util.UUID.randomUUID().toString())
            .putBoolean("miss",false).apply();
        battery(c);
    }

    static void record(Context c, Location fix, long durationMs, String result,
                       int intervalSeconds, int targetMeters,
                       SampleSchedule attempt, SampleSchedule.Idle endIdle, boolean vehicle) {
        boolean keep=fix!=null && (vehicle || "timeout".equals(result) || !liveScreen || due(fix));
        save(c,fix,keep,durationMs,"periodic",result,intervalSeconds,targetMeters,attempt,endIdle,vehicle,null);
    }

    static boolean recordRecentVehicleFix(Context c,long now,long eventAt,int intervalSeconds,SampleSchedule attempt) {
        if (reusablePoint==null || anchor==null || !VehicleFix.reusable(now,eventAt,
                anchor.getElapsedRealtimeNanos()/1_000_000L,anchor.getAccuracy())) return false;
        if (!save(c,anchor,false,0,"periodic","fix",intervalSeconds,VehicleFix.TARGET_METERS,
                attempt,attempt.idle,true,reusablePoint)) return false;
        reusablePoint=null;
        return true;
    }

    private static void save(Context c, Location fix, boolean keep, long durationMs,
                             String mode, String result, int intervalSeconds, int targetMeters,
                       SampleSchedule attempt, SampleSchedule.Idle endIdle) {
        save(c,fix,keep,durationMs,mode,result,intervalSeconds,targetMeters,attempt,endIdle,false,null);
    }

    private static boolean save(Context c, Location fix, boolean keep, long durationMs,
                             String mode, String result, int intervalSeconds, int targetMeters,
                             SampleSchedule attempt, SampleSchedule.Idle endIdle, boolean vehicle,
                             String existingPoint) {
        SharedPreferences p=prefs(c);
        long now=System.currentTimeMillis();
        boolean periodic="periodic".equals(mode);
        Intent charge=readBattery(c);
        if (periodic || now-p.getLong("batteryAt",0)>=60000L) battery(c,charge);
        SharedPreferences.Editor edit=p.edit();
        try {
            String session=p.getString("recording",null);
            if (session==null) {
                session=UUID.randomUUID().toString();
                edit.putString("recording",session);
            }
            int percent=percent(charge);
            boolean valid=fix!=null && fix.hasAccuracy() && Float.isFinite(fix.getAccuracy())
                && fix.getAccuracy()>0;
            JSONObject measurement=new JSONObject()
                .put("id",UUID.randomUUID().toString()).put("session",session)
                .put("app_version",appVersion(c)).put("time",now).put("duration_ms",durationMs)
                .put("battery",percent<0?JSONObject.NULL:percent)
                .put("plugged",charge==null || !charge.hasExtra(BatteryManager.EXTRA_PLUGGED)
                    ?JSONObject.NULL:charge.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0)
                .put("mode",mode).put("result",result).put("point",existingPoint==null?JSONObject.NULL:existingPoint)
                .put("accuracy",valid?fix.getAccuracy():JSONObject.NULL)
                .put("interval_s",intervalSeconds).put("target_m",targetMeters);
            if (periodic) {
                // Both wall timestamps share one reference, even if the device
                // clock changed while GPS was running.
                long startedAt=now-durationMs;
                measurement.put("planned_at",startedAt-attempt.delayMs).put("started_at",startedAt)
                    .put("trigger",attempt.trigger).put("missed_intervals",attempt.missed)
                    .put("idle_mode",attempt.idle.wire).put("end_idle_mode",endIdle.wire);
                edit.putLong("last_delay_ms",attempt.delayMs).putLong("last_skipped",attempt.missed);
            }
            Store store=new Store(c);
            boolean gap=p.getBoolean("miss",false) || (periodic && attempt.missed>0);
            store.enqueue(keep?fix:null,gap,measurement);
            edit.remove("error");
            if (periodic) edit.putLong("attempt",now).putLong("durationMs",durationMs);
            if (keep) {
                anchor=new Location(fix);
                String point=measurement.getString("point");
                reusablePoint=vehicle?null:point;
                edit.putString("last_point",point);
                RestMonitor.after(c,point);
                edit.putLong("fix",fix.getTime()).putFloat("radius",fix.getAccuracy())
                    .putBoolean("miss",false);
            } else if (periodic && !vehicle && fix==null && !"cancelled".equals(result)) {
                edit.putBoolean("miss",true);
            }
            if (store.canSync() && now-p.getLong("job",0)>=3600000L && !SyncJob.reachable(c)) {
                SyncJob.schedule(c);
                edit.putLong("job",now);
            }
        } catch (Exception e) {
            edit.putString("error","Messdaten konnten nicht gespeichert werden.");
            if (keep) edit.putBoolean("miss",true);
            edit.apply();
            return false;
        }
        edit.apply();
        return true;
    }

    static Intent readBattery(Context c) {
        return c.registerReceiver(null,new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
    }

    static int percent(Intent b) {
        if (b==null) return -1;
        int level=b.getIntExtra(BatteryManager.EXTRA_LEVEL,-1);
        int scale=b.getIntExtra(BatteryManager.EXTRA_SCALE,0);
        return level<0 || scale<=0 || level>scale ? -1 : Math.round(level*100f/scale);
    }

    static void battery(Context c) { battery(c,readBattery(c)); }

    private static synchronized void battery(Context c, Intent b) {
        int value=percent(b);
        if (value<0) return;
        long now = System.currentTimeMillis();
        SharedPreferences p = prefs(c);
        try {
            JSONArray old = new JSONArray(p.getString("battery","[]"));
            JSONArray rows = new JSONArray();
            for (int i=0; i<old.length(); i++) {
                JSONArray row = old.getJSONArray(i);
                if (row.getLong(0) >= now-86400000L) rows.put(row);
            }
            rows.put(new JSONArray().put(now).put(value)
                .put(b.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0).put(p.getLong("session",0)));
            p.edit().putLong("batteryAt",now).putString("battery",rows.toString()).apply();
        } catch (org.json.JSONException invalid) {
            p.edit().remove("battery").apply();
        }
    }
}
