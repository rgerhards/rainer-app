package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.location.Location;
import android.os.PowerManager;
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
    static final String WIFI_CONFIRMED_ID = "wifi_confirmed_id";
    static final String WIFI_CONFIRMED_TIME = "wifi_confirmed_time";
    private static RestMonitor current;
    private static boolean liveScreen;
    private final Context context;
    private final SensorManager sensors;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable tick;
    private TriggerEventListener listener;
    private Sensor armed;
    private final QuietEvidence evidence=new QuietEvidence();
    private Location previous;
    private Probe probe;
    private final boolean fallback;
    private boolean unavailable, wake;
    private long qualifyAt, started;
    private JSONObject draft, dozeDraft;
    private String wifi="";
    private final WifiHeartbeat heartbeat = new WifiHeartbeat();
    private JSONObject waiting;
    private static volatile String confirmedId;

    static boolean confirmed(String id) { return id.equals(confirmedId); }

    // Called on the main looper from work the app was already doing.
    static void wifiHeartbeat() {
        RestMonitor monitor = current;
        String id = confirmedId;
        if (monitor == null || id == null || monitor.wifi.isEmpty()
                || !monitor.heartbeat.checkDue(SystemClock.elapsedRealtime())
                || Tracking.flightPaused(monitor.context) || Tracking.flying(monitor.context)) return;
        long now = System.currentTimeMillis();
        WifiPlaces.Place place = WifiStay.confirmedPlace(monitor.context);
        if (place != null) new Store(monitor.context).checkpointWifiStay(id, place,
            WifiStay.exactArea(), WifiStay.confirmedNetwork(place), now);
    }

    private boolean resume(WifiPlaces.Place place) {
        if (waiting==null) return false;
        try {
            Store store=new Store(context);
            String network=store.restNetwork();
            WifiResume prior=new WifiResume(waiting.optString("poi_id"),waiting.optString("poi_area"),
                waiting.optDouble("poi_lat"),waiting.optDouble("poi_lon"),waiting.optInt("poi_radius"),network);
            if (network==null) {
                for (WifiPlaces.Place p:WifiPlaces.list(context))
                    for (String ssid : p.ssids) prior.legacy(p.poi,p.area,p.lat,p.lon,p.radius,ssid);
            }
            String currentNetwork = WifiStay.confirmedNetwork(place);
            if (waiting.getLong("start")<=System.currentTimeMillis() &&
                    prior.accepts(WifiStay.exactArea(),place.poi,place.area,place.lat,place.lon,place.radius,
                        place.ssids,currentNetwork)) {
                store.saveRest(waiting,false,currentNetwork);
                draft=waiting;
                waiting=null;
                started=draft.getLong("start");
                return true;
            }
        } catch (Exception failure) { failedWrite(context); }
        return false;
    }

    void interruptPending() {
        if (waiting==null) return;
        recover(context,false);
        waiting=null;
        settingsChanged();
    }

    static String wifiLabel() { return current==null?"":current.wifi; }

    void arrive(WifiPlaces.Place place) {
        if (!place.pause || liveScreen || started!=0) return;
        disarm();
        if (!resume(place)) {
            interruptPending();
            disarm();
            startRest(place);
        }
        if (started!=0) {
            wifi=WifiStay.exactArea()?place.label():place.name;
            heartbeat.start(SystemClock.elapsedRealtime());
            String id=draft.optString("id");
            Diary.prefs(context).edit().putString(WIFI_CONFIRMED_ID,id)
                .putLong(WIFI_CONFIRMED_TIME,System.currentTimeMillis()).apply();
            confirmedId=id;
        }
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
        fallback=usesAlternative(context);
        confirmedId=null;
        recover(context,true);
        try {
            JSONObject prior=new Store(context).restDraft();
            if (prior!=null && !prior.has("end") && "wifi".equals(prior.optString("sensor"))
                    && prior.has("poi_lat") && prior.has("poi_lon")) waiting=prior;
            else recover(context,false);
        } catch (Exception failure) { failedWrite(context); }
        current=this;
        settingsChanged();
    }

    private static Sensor find(Context c,int type) {
        SensorManager manager=c.getSystemService(SensorManager.class);
        return manager==null?null:manager.getDefaultSensor(type,true);
    }

    static boolean usable(Sensor sensor) {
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
        return "Weitere Sensoren\nBeschleunigungsmesser · "
            +(accelerometer?"vorhanden":"von Android nicht gemeldet")
            +"\nDeutliche Bewegung (Significant Motion) · "+describe(c,Sensor.TYPE_SIGNIFICANT_MOTION);
    }

    private static boolean dedicated(Context c) {
        return usable(find(c,Sensor.TYPE_STATIONARY_DETECT)) && usable(find(c,Sensor.TYPE_MOTION_DETECT));
    }
    static boolean usesAlternative(Context c) {
        SensorManager manager=c.getSystemService(SensorManager.class);
        return !dedicated(c) && usable(find(c,Sensor.TYPE_SIGNIFICANT_MOTION))
            && manager!=null && manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER,false)!=null;
    }

    static boolean supported(Context c) { return dedicated(c) || usesAlternative(c); }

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
        // Keep sampling normally until a fresh fix proves the location.
        if (waiting!=null) {
            if (!liveScreen && !WifiStay.testingHome()) return;
            recover(context,false);
            waiting=null;
        }
        if (!wifi.isEmpty() && !liveScreen) return;
        if (liveScreen || WifiStay.testingHome() || !Diary.prefs(context).getBoolean("rest_enabled",true)) {
            disarm();
            finish("disabled");
            unavailable=false;
        } else if (armed==null && !fallback && dedicated(context)) {
            arm(Sensor.TYPE_STATIONARY_DETECT);
        }
    }

    // Only persisted fixes count. Never start GPS just to qualify for a pause.
    void observe(Location fix) {
        if (waiting!=null || !fallback || liveScreen || WifiStay.testingHome() || started!=0 || Tracking.dozing()
                || !Diary.prefs(context).getBoolean("rest_enabled",true)) return;
        if (probe!=null) disarm();
        if (fix==null || !fix.hasAccuracy()) {
            resetEvidence();
            return;
        }
        float distance=previous==null?Float.NaN:previous.distanceTo(fix);
        previous=new Location(fix);
        if (!evidence.candidate(fix.getElapsedRealtimeNanos()/1_000_000L,distance,
                fix.getAccuracy(),fix.hasSpeed()?fix.getSpeed():Float.NaN)) return;

        // Arm before sampling so movement during the transition cancels the pause.
        arm(Sensor.TYPE_SIGNIFICANT_MOTION);
        if (unavailable) return;
        probe=new Probe();
        try {
            probe.start();
        } catch (RuntimeException failure) {
            unavailable=true;
            disarm();
        }
    }

    private void resetEvidence() {
        previous=null;
        evidence.reset();
        if (probe!=null) {
            Probe old=probe;
            probe=null;
            old.stop();
        }
    }

    private final class Probe implements SensorEventListener, Runnable {
        private final QuietEvidence.Burst burst=new QuietEvidence.Burst();
        private PowerManager.WakeLock cpu;
        private long begin;

        void start() {
            // Bound the non-wakeup sensor registration even with the screen off.
            cpu=context.getSystemService(PowerManager.class).newWakeLock(
                PowerManager.PARTIAL_WAKE_LOCK,context.getPackageName()+":quiet-check");
            cpu.acquire(4000L);
            begin=SystemClock.elapsedRealtimeNanos();
            Sensor sensor=sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER,false);
            if (sensor==null || !sensors.registerListener(this,sensor,100_000,handler)) {
                unavailable=true;
                disarm();
                return;
            }
            handler.postDelayed(this,3000L);
        }

        @Override public void onAccuracyChanged(Sensor sensor,int accuracy) {}
        @Override public void onSensorChanged(SensorEvent event) {
            if (probe==this && event.timestamp>=begin)
                burst.add(event.timestamp,event.values[0],event.values[1],event.values[2]);
        }

        void stop() {
            handler.removeCallbacks(this);
            sensors.unregisterListener(this);
            if (cpu!=null && cpu.isHeld()) cpu.release();
        }

        @Override public void run() {
            if (probe!=this || current!=RestMonitor.this) return;
            boolean ok=burst.quiet() && SystemClock.elapsedRealtimeNanos()-begin<4_000_000_000L
                && !Tracking.dozing() && armed!=null;
            resetEvidence();
            if (ok) startRest(null);
            else disarm();
            tick.run();
        }
    }

    private void disarm() {
        resetEvidence();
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
                        resetEvidence();
                        wake=started!=0;
                        finish("motion");
                        if (!fallback) arm(Sensor.TYPE_STATIONARY_DETECT);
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

    void activityDetected() {
        if (!wifi.isEmpty()) return;
        disarm();
        finish("motion");
        settingsChanged();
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

    private JSONObject newPhase(String sensor) throws Exception {
        SharedPreferences p=Diary.prefs(context);
        JSONObject row=new JSONObject().put("id",UUID.randomUUID().toString())
            .put("app_version",Diary.appVersion(context)).put("session",p.getString("recording",null)).put("start",System.currentTimeMillis())
            .put("before",p.contains("last_point")?p.getString("last_point",null):JSONObject.NULL)
            .put("after",JSONObject.NULL).put("sensor",sensor)
            .put("interval_s",Tracking.intervalSeconds(context));
        power(context,row,"start");
        return row;
    }

    // Doze can start and end inside another pause. Never replace its draft.
    void doze(SampleSchedule.Idle idle, String endReason) {
        if (idle.pausesGps() && fallback && started==0) disarm();
        try {
            String sensor=idle.sensor();
            if (dozeDraft!=null && !dozeDraft.getString("sensor").equals(sensor)) {
                dozeDraft.put("end",Math.max(dozeDraft.getLong("start"),System.currentTimeMillis()))
                    .put("reason",sensor==null?endReason:"transition");
                power(context,dozeDraft,"end");
                new Store(context).saveRest(dozeDraft,true);
                dozeDraft=null;
            }
            if (sensor!=null && dozeDraft==null) {
                dozeDraft=newPhase(sensor);
                new Store(context).saveRest(dozeDraft,false);
            }
        } catch (Exception failure) { failedWrite(context); }
    }

    private void startRest(WifiPlaces.Place place) {
        try {
            Store store=new Store(context);
            // A second quiet interval may start before another usable position arrives.
            JSONObject prior=store.restDraft();
            if (prior!=null && prior.has("end")) store.saveRest(prior,true);
            JSONObject row=newPhase(place==null?"stationary_motion":"wifi");
            if (place!=null) place.describeVisit(row,WifiStay.exactArea());
            store.saveRest(row,false,place==null?null:WifiStay.confirmedNetwork(place));
            draft=row;
            started=row.getLong("start");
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
        confirmedId=null;
        if (!wifi.isEmpty()) WifiStay.cancelGrace();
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

    private static void recover(Context c, boolean doze) {
        try {
            Store store=new Store(c);
            JSONObject pending=store.restDraft(doze);
            if (pending==null) return;
            if (!pending.has("end")) {
                // There is no evidence for how long the device remained still after a crash.
                long end=pending.getLong("start");
                if ("wifi".equals(pending.optString("sensor"))) {
                    SharedPreferences prefs=Diary.prefs(c);
                    if (pending.getString("id").equals(prefs.getString(WIFI_CONFIRMED_ID,"")))
                        end=Math.max(end,prefs.getLong(WIFI_CONFIRMED_TIME,end));
                }
                pending.put("end",end).put("reason","interrupted")
                    .put("battery_end",JSONObject.NULL).put("plugged_end",JSONObject.NULL);
            }
            store.saveRest(pending,true);
        } catch (Exception failure) { failedWrite(c); }
    }

    void close(boolean restarting) {
        disarm();
        confirmedId=null;
        boolean preserve=restarting && (waiting!=null || !wifi.isEmpty());
        if (!preserve) finish("stop");
        doze(SampleSchedule.Idle.ACTIVE,"stop");
        if (!preserve) recover(context,false);
        recover(context,true);
        current=null;
    }
}
