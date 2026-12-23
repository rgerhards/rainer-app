package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import java.text.DateFormat;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.Date;
import java.util.concurrent.TimeUnit;

public final class Tracking extends Service {
    private static final String CHANNEL = "location_diary";
    private static final String OPEN_WINDOW = "net.gerhards.rainer.lunch.OPEN_DIARY_WINDOW";
    private static final String WAKE_SERVICE = "net.gerhards.rainer.lunch.WAKE_DIARY_SERVICE";
    private static final String STOP = "net.gerhards.rainer.lunch.STOP_DIARY";
    private static final String DEADLINE = "tracking_until";
    private static final String AUTOMATIC = "tracking_automatic";
    private static final String SKIP_WINDOW = "tracking_skip_window";
    private static final int NOTIFICATION_ID = 31;
    static final int DEFAULT_INTERVAL = 5;
    private static final long MINUTE = 60_000L;
    private static final long FIX_TIMEOUT = 40_000L;

    private static Tracking instance;
    private static boolean starting;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;
    private LocationManager locations;
    private LocationListener listener;
    private Runnable timeout;
    private PowerManager.WakeLock wakeLock;
    private Location best;
    private Location previous;
    private boolean running;
    private int accuracy;
    private int attemptIntervalSeconds;
    private boolean lastStationary;
    private long sampleStarted;

    private static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("diary", Context.MODE_PRIVATE);
    }

    private static boolean granted(Context context, String permission) {
        return context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean ready(Context context) {
        NotificationManager notifications = context.getSystemService(NotificationManager.class);
        NotificationChannel channel = notifications.getNotificationChannel(CHANNEL);
        return granted(context, Manifest.permission.ACCESS_FINE_LOCATION)
                && notifications.areNotificationsEnabled()
                && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    static boolean canSchedule(Context context) {
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        return ready(context)
                && (Build.VERSION.SDK_INT < 29
                    || granted(context, Manifest.permission.ACCESS_BACKGROUND_LOCATION))
                && (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms());
    }

    static long until(Context context) {
        if (instance == null && !starting) return 0L;
        long deadline = deadline(context);
        return deadline > System.currentTimeMillis() ? deadline : 0L;
    }

    private static long deadline(Context context) {
        return settings(context).getLong(DEADLINE, 0L);
    }

    static boolean start(Context context, long untilEpochMs) {
        return start(context, untilEpochMs, false);
    }

    private static boolean start(Context context, long end, boolean automatic) {
        if (!ready(context) || end <= System.currentTimeMillis()) return false;
        SharedPreferences preferences = settings(context);
        long previousEnd = deadline(context);
        boolean previousAutomatic = preferences.getBoolean(AUTOMATIC, false);
        preferences.edit().putLong(DEADLINE, end).putBoolean(AUTOMATIC, automatic).apply();
        if (instance != null && instance.running) {
            instance.refresh();
            return true;
        }
        try {
            starting = true;
            context.startForegroundService(new Intent(context, Tracking.class));
            return true;
        } catch (IllegalStateException | SecurityException error) {
            starting = false;
            preferences.edit().putLong(DEADLINE, previousEnd)
                    .putBoolean(AUTOMATIC, previousAutomatic).apply();
            Log.w("LocationDiary", "Tracking could not start", error);
            return false;
        }
    }

    static void stop(Context context) {
        SharedPreferences preferences = settings(context);
        Window current = currentWindow(preferences, ZonedDateTime.now());
        if (current != null) {
            preferences.edit().putLong(SKIP_WINDOW, current.start).apply();
        }
        clearSession(context);
        // A pending start must still be allowed to meet the foreground-service deadline.
        if (instance != null) instance.endTracking();
        schedule(context, false);
    }

    private static void clearSession(Context context) {
        settings(context).edit().remove(DEADLINE).remove(AUTOMATIC).apply();
    }

    static void schedule(Context context) {
        boolean allowed = canSchedule(context);
        SharedPreferences preferences = settings(context);
        Window current = currentWindow(preferences, ZonedDateTime.now());
        if (until(context) != 0L && preferences.getBoolean(AUTOMATIC, false)) {
            if (!allowed || current == null) {
                clearSession(context);
                if (instance != null) instance.endTracking();
            } else {
                preferences.edit().putLong(DEADLINE, current.end).apply();
                if (instance != null && instance.running) instance.refresh();
            }
        }
        schedule(context, true);
    }

    private static void schedule(Context context, boolean includeCurrent) {
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        PendingIntent alarm = broadcast(context, OPEN_WINDOW);
        alarms.cancel(alarm);
        SharedPreferences preferences = settings(context);
        if (!preferences.getBoolean("window", false) || !canSchedule(context)) return;

        ZonedDateTime now = ZonedDateTime.now();
        long epoch = now.toInstant().toEpochMilli();
        Window current = currentWindow(preferences, now);
        long next = 0L;
        if (includeCurrent && until(context) == 0L && current != null
                && current.start != preferences.getLong(SKIP_WINDOW, 0L)) {
            next = epoch + 1000L;
        } else {
            for (int offset = 0; offset <= 7 && next == 0L; offset++) {
                Window candidate = window(preferences, now.toLocalDate().plusDays(offset), now.getZone());
                if (candidate != null && candidate.start > epoch) next = candidate.start;
            }
        }
        if (next != 0L) {
            try {
                alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next, alarm);
            } catch (SecurityException error) {
                Log.w("LocationDiary", "Daily window alarm unavailable", error);
            }
        }
    }

    private static Window currentWindow(SharedPreferences preferences, ZonedDateTime now) {
        if (!preferences.getBoolean("window", false)) return null;
        long epoch = now.toInstant().toEpochMilli();
        for (int daysBack = 0; daysBack <= 1; daysBack++) {
            Window candidate = window(preferences, now.toLocalDate().minusDays(daysBack), now.getZone());
            if (candidate != null && candidate.start <= epoch && epoch < candidate.end) {
                return candidate;
            }
        }
        return null;
    }

    private static Window window(SharedPreferences settings, LocalDate date, ZoneId zone) {
        int days = settings.getInt("days", 127);
        if ((days & (1 << (date.getDayOfWeek().getValue() - 1))) == 0) return null;
        int from = settings.getInt("from", 8 * 60);
        int to = settings.getInt("to", 22 * 60);
        if (from < 0 || from >= 1440 || to < 0 || to >= 1440 || from == to) return null;
        LocalDate endDate = to < from ? date.plusDays(1) : date;
        long start = date.atStartOfDay().plusMinutes(from).atZone(zone).toInstant().toEpochMilli();
        long end = endDate.atStartOfDay().plusMinutes(to).atZone(zone).toInstant().toEpochMilli();
        return end > start ? new Window(start, end) : null;
    }

    private static final class Window {
        final long start;
        final long end;

        Window(long start, long end) {
            this.start = start;
            this.end = end;
        }
    }

    private static PendingIntent broadcast(Context context, String action) {
        Intent intent = new Intent(context, Receiver.class).setAction(action);
        return PendingIntent.getBroadcast(context, 0, intent, PendingIntent.FLAG_IMMUTABLE);
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        starting = false;
        long end = deadline(this);
        if (!ready(this)) {
            clearSession(this);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        NotificationManager notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
                CHANNEL, "Standorttagebuch", NotificationManager.IMPORTANCE_LOW));
        try {
            startForeground(NOTIFICATION_ID, notification(end));
        } catch (IllegalStateException | SecurityException error) {
            Log.w("LocationDiary", "Location foreground service unavailable", error);
            clearSession(this);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (end <= System.currentTimeMillis()) {
            clearSession(this);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            instance = this;
            locations = getSystemService(LocationManager.class);
            Diary.begin(this);
        }
        tick();
        return START_STICKY;
    }

    private Notification notification(long end) {
        Intent open = new Intent(this, DiaryActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent activity = PendingIntent.getActivity(this, 1, open, PendingIntent.FLAG_IMMUTABLE);
        String time = DateFormat.getTimeInstance(DateFormat.SHORT).format(new Date(end));
        Notification.Builder builder = new Notification.Builder(this, CHANNEL)
                .setContentTitle("Standorttagebuch aktiv")
                .setContentText("Zeichnet bis " + time + " Uhr auf")
                .setSmallIcon(android.R.drawable.ic_menu_mylocation)
                .setContentIntent(activity)
                .setOngoing(true)
                .setShowWhen(false)
                .setOnlyAlertOnce(true)
                .setDeleteIntent(broadcast(this, STOP))
                .addAction(new Notification.Action.Builder(
                        null, "Stoppen", broadcast(this, STOP)).build());
        if (Build.VERSION.SDK_INT >= 31) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        }
        return builder.build();
    }

    private void refresh() {
        getSystemService(NotificationManager.class).notify(NOTIFICATION_ID, notification(deadline(this)));
        tick();
    }

    static void samplingChanged() {
        if (instance != null) instance.tick();
    }

    private long nextSample() {
        return sampleStarted == 0L ? 0L : sampleStarted + sampleInterval() * MINUTE;
    }

    private int sampleInterval() {
        SharedPreferences preferences = settings(this);
        int minutes = preferences.getInt("interval", DEFAULT_INTERVAL);
        if (minutes != 1 && minutes != 2 && minutes != 5 && minutes != 10) {
            minutes = DEFAULT_INTERVAL;
        }
        if (lastStationary && preferences.getBoolean("slow_when_stationary", false)) minutes = 15;
        return minutes;
    }

    private void tick() {
        if (!running) return;
        long remaining = deadline(this) - System.currentTimeMillis();
        if (remaining <= 0L || !ready(this)) {
            clearSession(this);
            endTracking();
            return;
        }
        if (listener == null && SystemClock.elapsedRealtime() >= nextSample()) {
            beginSample();
        }
        if (running) armNextWake();
    }

    private void armNextWake() {
        long remaining = Math.max(0L, deadline(this) - System.currentTimeMillis());
        long delay = remaining;
        long elapsed = SystemClock.elapsedRealtime();
        if (listener == null) delay = Math.min(delay, Math.max(0L, nextSample() - elapsed));
        handler.removeCallbacks(tick);
        handler.postDelayed(tick, delay);
        AlarmManager alarms = getSystemService(AlarmManager.class);
        alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP,
                elapsed + delay, broadcast(this, WAKE_SERVICE));
    }

    private void beginSample() {
        best = null;
        attemptIntervalSeconds = sampleInterval() * 60;
        accuracy = Math.max(10, Math.min(30, settings(this).getInt("accuracy", 20)));
        long sampleStartedNanos = SystemClock.elapsedRealtimeNanos();
        sampleStarted = TimeUnit.NANOSECONDS.toMillis(sampleStartedNanos);
        PowerManager power = getSystemService(PowerManager.class);
        wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, getPackageName() + ":diary-fix");
        wakeLock.acquire(FIX_TIMEOUT + 5000L);
        listener = new LocationListener() {
            @Override public void onLocationChanged(Location location) {
                if (listener != this || !location.hasAccuracy() || location.getAccuracy() <= 0
                        || location.getElapsedRealtimeNanos() < sampleStartedNanos - TimeUnit.SECONDS.toNanos(10)) {
                    return;
                }
                if (best == null || location.getAccuracy() < best.getAccuracy()) best = location;
                if (location.getAccuracy() <= accuracy) finishSample("fix");
            }

            @Override public void onProviderEnabled(String provider) {}
            @Override public void onProviderDisabled(String provider) {}
            @Override public void onStatusChanged(String provider, int status, Bundle extras) {}
        };
        boolean listening = listen(LocationManager.GPS_PROVIDER);
        listening = listen(LocationManager.NETWORK_PROVIDER) || listening;
        if (listening) {
            timeout = () -> finishSample("timeout");
            handler.postDelayed(timeout, FIX_TIMEOUT);
        } else {
            finishSample("unavailable");
        }
    }

    private boolean listen(String provider) {
        try {
            if (!locations.isProviderEnabled(provider)) return false;
            locations.requestLocationUpdates(provider, 1000L, 0f, listener, Looper.getMainLooper());
            return true;
        } catch (IllegalArgumentException | SecurityException error) {
            Log.w("LocationDiary", "Location provider unavailable", error);
            return false;
        }
    }

    private void finishSample(String result) {
        long remaining = deadline(this) - System.currentTimeMillis();
        if (remaining > 0L && ready(this)) {
            lastStationary = stationary();
            previous = best;
            completeSample(result, best);
        } else {
            completeSample("cancelled", null);
        }
        tick();
    }

    private void completeSample(String result, Location fix) {
        long durationMs = SystemClock.elapsedRealtime() - sampleStarted;
        releaseSample();
        Diary.record(this, fix, durationMs, result, attemptIntervalSeconds, accuracy);
    }

    private boolean stationary() {
        if (best == null || previous == null) return false;
        if (best.getAccuracy() > 50f || previous.getAccuracy() > 50f) return false;
        if (best.hasSpeed() && best.getSpeed() > 0.8f) return false;
        return best.distanceTo(previous) <= Math.max(30f, best.getAccuracy() + previous.getAccuracy());
    }

    private void releaseSample() {
        if (timeout != null) {
            handler.removeCallbacks(timeout);
            timeout = null;
        }
        if (listener != null) {
            locations.removeUpdates(listener);
            listener = null;
        }
        if (wakeLock != null) {
            if (wakeLock.isHeld()) wakeLock.release();
            wakeLock = null;
        }
    }

    private void endTracking() {
        cleanUp();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private void cleanUp() {
        if (!running) return;
        running = false;
        instance = null;
        handler.removeCallbacks(tick);
        getSystemService(AlarmManager.class).cancel(broadcast(this, WAKE_SERVICE));
        if (listener != null) completeSample("cancelled", null);
        previous = null;
        sampleStarted = 0L;
        lastStationary = false;
        Diary.battery(this);
        Diary.flush(this);
    }

    @Override public void onDestroy() {
        cleanUp();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    public static final class Receiver extends BroadcastReceiver {
        @Override public void onReceive(Context context, Intent intent) {
            String action = intent.getAction();
            if (STOP.equals(action)) {
                stop(context);
            } else if (WAKE_SERVICE.equals(action)) {
                if (instance != null) instance.tick();
            } else if (OPEN_WINDOW.equals(action)) {
                SharedPreferences preferences = settings(context);
                Window current = currentWindow(preferences, ZonedDateTime.now());
                if (current != null && canSchedule(context) && until(context) == 0L
                        && current.start != preferences.getLong(SKIP_WINDOW, 0L)) {
                    start(context, current.end, true);
                }
                schedule(context, false);
            } else if (Intent.ACTION_BOOT_COMPLETED.equals(action)) {
                if (until(context) == 0L) clearSession(context);
                schedule(context);
            } else if (Intent.ACTION_TIME_CHANGED.equals(action)
                    || Intent.ACTION_TIMEZONE_CHANGED.equals(action)
                    || AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED.equals(action)
                    || Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
                schedule(context);
                if (instance != null && instance.running) instance.tick();
            }
        }
    }
}
