package net.gerhards.rainer.lunch;

import android.app.KeyguardManager;
import android.content.*;
import android.hardware.*;
import android.os.*;
import java.util.UUID;
import org.json.JSONObject;

/** Records observations only. Never schedules tracking or changes power policy. */
final class PowerDiagnostics extends BroadcastReceiver {
    static final String ENABLED = "power_diagnostics";
    private final Context context;
    private final PowerManager power;
    private final SensorManager sensors;
    private final Handler main = new Handler(Looper.getMainLooper());
    private TriggerEventListener motion;
    private Sensor sensor;
    private boolean registered;
    private boolean active;

    static boolean enabled(Context context) {
        SharedPreferences prefs = Diary.prefs(context);
        return prefs.getBoolean(ENABLED, prefs.getBoolean(WifiStay.HOME_TEST, false));
    }

    PowerDiagnostics(Context context) {
        this.context = context;
        power = context.getSystemService(PowerManager.class);
        sensors = context.getSystemService(SensorManager.class);
    }

    void start() {
        if (active) return;
        active = true;
        IntentFilter filter = new IntentFilter();
        filter.addAction(Intent.ACTION_SCREEN_ON);
        filter.addAction(Intent.ACTION_SCREEN_OFF);
        filter.addAction(Intent.ACTION_USER_PRESENT);
        filter.addAction(Intent.ACTION_POWER_CONNECTED);
        filter.addAction(Intent.ACTION_POWER_DISCONNECTED);
        filter.addAction(PowerManager.ACTION_POWER_SAVE_MODE_CHANGED);
        try {
            if (Build.VERSION.SDK_INT >= 33) context.registerReceiver(this,filter,Context.RECEIVER_NOT_EXPORTED);
            else context.registerReceiver(this,filter);
            registered = true;
        } catch (RuntimeException unavailable) { failed(); }
        record("start");
        armMotion();
    }

    void stop() {
        if (!active) return;
        record("stop");
        active = false;
        cancelMotion();
        if (registered) context.unregisterReceiver(this);
        registered = false;
    }

    @Override public void onReceive(Context c, Intent intent) {
        if (!active) return;
        switch (intent.getAction()) {
            case Intent.ACTION_SCREEN_ON: record("screen_on"); cancelMotion(); break;
            case Intent.ACTION_SCREEN_OFF: record("screen_off"); armMotion(); break;
            case Intent.ACTION_USER_PRESENT: record("user_present"); break;
            case Intent.ACTION_POWER_CONNECTED: record("power_connected"); break;
            case Intent.ACTION_POWER_DISCONNECTED: record("power_disconnected"); break;
            case PowerManager.ACTION_POWER_SAVE_MODE_CHANGED: record("saver_changed"); break;
        }
    }

    void idleChanged(Intent intent) {
        if (!active) return;
        record(PowerManager.ACTION_DEVICE_IDLE_MODE_CHANGED.equals(intent.getAction())
            ? "deep_changed" : "light_changed");
        armMotion();
    }

    // One low-power trigger per screen-off or idle transition. No polling,
    // continuous accelerometer, wake lock or rearming from the trigger itself.
    private void armMotion() {
        if (motion != null || sensors == null || power.isInteractive()) return;
        try {
            sensor = sensors.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION, true);
            if (!RestMonitor.usable(sensor)) return;
            motion = new TriggerEventListener() {
                @Override public void onTrigger(TriggerEvent event) {
                    main.post(() -> {
                        if (motion != this || !active) return;
                        motion = null;
                        record("motion");
                    });
                }
            };
            if (!sensors.requestTriggerSensor(motion, sensor)) motion = null;
        } catch (RuntimeException unavailable) { motion = null; }
    }

    private void cancelMotion() {
        TriggerEventListener old = motion;
        motion = null;
        if (old != null) {
            try { sensors.cancelTriggerSensor(old, sensor); }
            catch (RuntimeException ignored) { /* Stale callbacks are ignored. */ }
        }
    }

    private void failed() {
        Diary.prefs(context).edit().putBoolean("diagnostic_error",true).apply();
    }

    void record(String kind) {
        if (!active) return;
        record(kind,-1);
    }

    // Activity transitions have their own explicit diagnostic switch.
    void record(String kind,long activityElapsed) {
        record(kind,activityElapsed,null);
    }

    void record(String kind,long activityElapsed,JSONObject scores) {
        record(kind,activityElapsed,scores,null,false,null);
    }

    void recordWifi(String kind,String tag,boolean known) {
        record(kind,-1,null,tag,known,null);
    }

    void recordBluetooth(String kind,String tag,String type) {
        record(kind,-1,null,tag,false,type);
    }

    private void record(String kind,long activityElapsed,JSONObject scores,String tag,boolean known,String btType) {
        try {
            long now = System.currentTimeMillis();
            long elapsed = SystemClock.elapsedRealtime();
            boolean deep = power.isDeviceIdleMode();
            Boolean light = Build.VERSION.SDK_INT >= 33 ? power.isDeviceLightIdleMode() : null;
            Intent battery = Diary.readBattery(context);
            int level = Diary.percent(battery);
            JSONObject row = new JSONObject()
                .put("id", UUID.randomUUID().toString())
                .put("app_version",Diary.appVersion(context)).put("session", Diary.prefs(context).getString("recording",null))
                .put("time",now).put("elapsed_ms",elapsed).put("kind",kind)
                .put("light_idle",light == null ? JSONObject.NULL : light)
                .put("deep_idle",deep).put("interactive",power.isInteractive())
                .put("locked",context.getSystemService(KeyguardManager.class).isDeviceLocked())
                .put("power_save",power.isPowerSaveMode()).put("home_test",WifiStay.testingHome())
                .put("battery",level < 0 ? JSONObject.NULL : level)
                .put("plugged",battery == null || !battery.hasExtra(BatteryManager.EXTRA_PLUGGED)
                    ? JSONObject.NULL : battery.getIntExtra(BatteryManager.EXTRA_PLUGGED,0) != 0);
            if (activityElapsed >= 0) row.put("activity_elapsed_ms",activityElapsed);
            if (scores!=null) row.put("confidences",scores);
            if (btType!=null) row.put("bt_tag",tag).put("bt_type",btType);
            else if (tag!=null) row.put("wifi_tag",tag).put("wifi_known",known);
            Store.addEvent(context,row);
        } catch (Exception failure) { failed(); }
    }
}
