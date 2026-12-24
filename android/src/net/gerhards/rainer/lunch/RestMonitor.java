package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.hardware.TriggerEvent;
import android.hardware.TriggerEventListener;
import android.os.BatteryManager;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import org.json.JSONObject;
import java.util.UUID;

/** Main-looper state machine. No accelerometer polling or continuously held wake lock. */
final class RestMonitor {
    private static final long QUIET_MS=120_000L;
    private static RestMonitor current;
    private static boolean liveScreen;
    private final Context context;
    private final SensorManager sensors;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable tick;
    private TriggerEventListener listener;
    private Sensor armed;
    private boolean unavailable, wake;
    private long qualifyAt, started;
    private JSONObject draft;
    private String wifi="";

    static String wifiLabel() { return current==null?"":current.wifi; }

    void arrive(WifiPlaces.Place place) {
        if (liveScreen || started!=0) return;
        disarm();
        startRest(place.name);
        if (started!=0) wifi=place.name;
    }

    boolean leave(boolean edited) {
        boolean departing=!wifi.isEmpty();
        disarm();
        finish(departing?(edited?"changed":"disconnected"):"disabled");
        settingsChanged();
        return departing;
    }

    RestMonitor(Context c,Runnable tick) {
        context=c.getApplicationContext();
        sensors=context.getSystemService(SensorManager.class);
        this.tick=tick;
        current=this;
        settingsChanged();
    }

    private static Sensor find(Context c,int type) {
        SensorManager manager=c.getSystemService(SensorManager.class);
        return manager==null?null:manager.getDefaultSensor(type,true);
    }

    private static boolean usable(Sensor sensor) {
        return sensor!=null && sensor.isWakeUpSensor() &&
            sensor.getReportingMode()==Sensor.REPORTING_MODE_ONE_SHOT && sensor.getPower()<=1f;
    }

    private static String describe(Context c,int type) {
        Sensor sensor=find(c,type);
        if (usable(sensor)) return "vorhanden · stromsparend";
        SensorManager manager=c.getSystemService(SensorManager.class);
        if (sensor==null && manager!=null && !manager.getSensorList(type).isEmpty())
            return "vorhanden · kein Wecksensor";
        return sensor==null?"von Android nicht gemeldet":"vorhanden · ungeeignet";
    }

    static String sensorStatus(Context c) {
        return "Stillstand (Stationary Detect) · "+describe(c,Sensor.TYPE_STATIONARY_DETECT)
            +"\nBewegung (Motion Detect) · "+describe(c,Sensor.TYPE_MOTION_DETECT);
    }

    static String alternatives(Context c) {
        SensorManager manager=c.getSystemService(SensorManager.class);
        boolean accelerometer=manager!=null && !manager.getSensorList(Sensor.TYPE_ACCELEROMETER).isEmpty();
        return "Weitere Sensoren (nur Anzeige)\nBeschleunigungsmesser · "
            +(accelerometer?"vorhanden":"von Android nicht gemeldet")
            +"\nDeutliche Bewegung (Significant Motion) · "+describe(c,Sensor.TYPE_SIGNIFICANT_MOTION);
    }

    static boolean supported(Context c) {
        return usable(find(c,Sensor.TYPE_STATIONARY_DETECT)) && usable(find(c,Sensor.TYPE_MOTION_DETECT));
    }
    static boolean failed(Context c) { return current!=null && current.unavailable; }
    static long since(Context c) { return current==null?0:current.started; }

    static void live(boolean active) {
        liveScreen=active;
        if (current!=null) {
            current.settingsChanged();
            current.handler.post(current.tick);
        }
    }

    void settingsChanged() {
        if (!wifi.isEmpty() && !liveScreen) return;
        if (liveScreen || !Diary.prefs(context).getBoolean("rest_enabled",true)) {
            disarm();
            finish("disabled");
            unavailable=false;
        } else if (armed==null && supported(context)) {
            arm(Sensor.TYPE_STATIONARY_DETECT);
        }
    }

    private void disarm() {
        handler.removeCallbacks(qualify);
        qualifyAt=0;
        TriggerEventListener old=listener;
        listener=null;
        if (old!=null) {
            try { sensors.cancelTriggerSensor(old,armed); }
            catch (RuntimeException ignored) { /* Stale callbacks are ignored. */ }
        }
        armed=null;
    }

    private void arm(int type) {
        armed=find(context,type);
        listener=new TriggerEventListener() {
            @Override public void onTrigger(TriggerEvent event) {
                handler.post(() -> {
                    if (listener!=this || current!=RestMonitor.this) return;
                    listener=null;
                    armed=null;
                    if (type==Sensor.TYPE_STATIONARY_DETECT) {
                        arm(Sensor.TYPE_MOTION_DETECT);
                        if (!unavailable) {
                            qualifyAt=SystemClock.elapsedRealtime()+QUIET_MS;
                            handler.postDelayed(qualify,QUIET_MS);
                        }
                    } else {
                        handler.removeCallbacks(qualify);
                        qualifyAt=0;
                        wake=started!=0;
                        finish("motion");
                        arm(Sensor.TYPE_STATIONARY_DETECT);
                    }
                    tick.run();
                });
            }
        };
        try {
            unavailable=!usable(armed) || !sensors.requestTriggerSensor(listener,armed);
        } catch (RuntimeException failure) { unavailable=true; }
        if (unavailable) disarm();
    }

    private final Runnable qualify=this::checkQuiet;
    private void checkQuiet() {
        if (current==this && qualifyAt!=0) tick.run();
    }

    boolean paused() {
        // Handler time stops while asleep. Also check elapsed time on every scheduled wake.
        if (qualifyAt!=0 && SystemClock.elapsedRealtime()>=qualifyAt) {
            qualifyAt=0;
            handler.removeCallbacks(qualify);
            startRest(null);
        }
        return started!=0;
    }

    boolean consumeWake() {
        boolean result=wake;
        wake=false;
        return result;
    }

    private static void power(Context c, JSONObject row,String suffix) throws Exception {
        Intent b=Diary.readBattery(c);
        int level=Diary.percent(b);
        row.put("battery_"+suffix,level<0?JSONObject.NULL:level);
        row.put("plugged_"+suffix,b==null || !b.hasExtra(BatteryManager.EXTRA_PLUGGED)
            ?JSONObject.NULL:b.getIntExtra(BatteryManager.EXTRA_PLUGGED,0)!=0);
        Diary.battery(c);
    }

    private void startRest(String place) {
        SharedPreferences p=Diary.prefs(context);
        try {
            Store store=new Store(context);
            // A second quiet interval may start before another usable position arrives.
            JSONObject prior=store.restDraft();
            if (prior!=null && prior.has("end")) store.saveRest(prior,true);
            long now=System.currentTimeMillis();
            JSONObject row=new JSONObject().put("id",UUID.randomUUID().toString())
                .put("session",p.getString("recording",null)).put("start",now)
                .put("before",p.contains("last_point")?p.getString("last_point",null):JSONObject.NULL)
                .put("after",JSONObject.NULL).put("sensor","stationary_motion")
                .put("interval_s",Tracking.intervalSeconds(context));
            if (place!=null) row.put("sensor","wifi").put("place",place);
            power(context,row,"start");
            store.saveRest(row,false);
            draft=row;
            started=now;
        } catch (Exception failure) {
            failedWrite(context);
            unavailable=true;
            disarm();
        }
    }

    private static void failedWrite(Context c) {
        Diary.prefs(c).edit().putString("error","Ruhephase konnte nicht gespeichert werden.").apply();
    }

    private void finish(String reason) {
        if (started==0) return;
        try {
            draft.put("end",Math.max(started,System.currentTimeMillis())).put("reason",reason);
            power(context,draft,"end");
            new Store(context).saveRest(draft,!"motion".equals(reason) && !"disconnected".equals(reason));
        } catch (Exception failure) { failedWrite(context); }
        started=0;
        wifi="";
        draft=null;
    }

    static void after(Context c,String pointId) {
        if (current==null || current.started!=0) return;
        try {
            Store store=new Store(c);
            JSONObject pending=store.restDraft();
            if (pending!=null && pending.has("end")) store.saveRest(pending.put("after",pointId),true);
        } catch (Exception failure) { failedWrite(c); }
    }

    static void recover(Context c) {
        try {
            Store store=new Store(c);
            JSONObject pending=store.restDraft();
            if (pending==null) return;
            if (!pending.has("end")) {
                // There is no evidence for how long the device remained still after a crash.
                pending.put("end",pending.getLong("start")).put("reason","interrupted")
                    .put("battery_end",JSONObject.NULL).put("plugged_end",JSONObject.NULL);
            }
            store.saveRest(pending,true);
        } catch (Exception failure) { failedWrite(c); }
    }

    void close() {
        disarm();
        finish("stop");
        recover(context);
        current=null;
    }
}
