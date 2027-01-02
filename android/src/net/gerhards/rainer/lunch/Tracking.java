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
import android.content.IntentFilter;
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
import android.os.UserManager;
import android.util.Log;

import java.text.DateFormat;
import java.time.Instant;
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
    private static final String MANUAL_END = "tracking_manual_until";
    private static final String LEGACY_END = "tracking_until";
    private static final String LEGACY_AUTOMATIC = "tracking_automatic";
    private static final String SKIP_WINDOW = "tracking_skip_window";
    private static final String SKIP_DAY = "tracking_skip_day";
    static final String FLIGHT_PAUSED = "tracking_flight_paused";
    private static final int NOTIFICATION_ID = 31;
    static final int DEFAULT_INTERVAL_SECONDS = 150;
    private static final long SECOND = 1000L;
    private static final long WAKE_MIN_AGE = 60 * SECOND;
    private static final long FIX_TIMEOUT = 40_000L;

    private static Tracking instance;
    private static boolean starting;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = this::tick;
    private LocationManager locations;
    private LocationListener listener;
    private Runnable timeout;
    private PowerManager.WakeLock wakeLock;
    private Location best, lastHeightFix;
    private RestMonitor rest;
    private String notificationText;
    private boolean running;
    private int accuracy;
    private boolean departing;
    private long sampleExpiry;
    private long attemptStarted;
    private boolean movementSample;
    private static boolean recovering;
    private SampleSchedule.Idle idle = SampleSchedule.Idle.ACTIVE;
    private SampleSchedule attempt;
    private boolean wasPaused;
    private final FlightSampling flight = new FlightSampling();
    private Location lastFlightFix;
    private PowerDiagnostics diagnostics;
    private WifiDiagnostics wifiLog;
    private BluetoothDiagnostics bluetoothLog;
    private final VehicleFix vehicleFix = new VehicleFix();
    private final DepartureSampling departureSampling = new DepartureSampling();
    private final DeepDrive deepDrive = new DeepDrive();
    private DriveStream stream;
    private long retryStreamAt;
    private final Runnable vehicleTick = this::tick;
    private VehicleFix.Request vehicleAttempt;

    private AdaptiveTrack adaptive;
    private TrackStore trackStore;
    private int trackInterval=2;
    private static final String STOP_TRACK="net.gerhards.rainer.lunch.STOP_TRACK";
    static boolean trackActive(Context c) { return settings(c).contains(TrackStore.ID); }

    static void resumeTrack(Context c) {
        if (!trackActive(c) || active()) return;
        if (finishSavedTrackIfNeeded(c, System.currentTimeMillis())) return;
        if (!flightPaused(c) && new Store(c).module("tracks") && ready(c)) requestStart(c);
    }

    static boolean startTrack(Context c,int minutes) {
        long now=System.currentTimeMillis();
        if (!new Store(c).module("tracks") || !ready(c) || minutes<=0 || minutes>240) return false;
        SharedPreferences p=settings(c);
        if (trackActive(c)) {
            if (p.contains(TrackStore.FINISH_REASON)) return false;
            long end=p.getLong(TrackStore.END,0);
            long limit=p.getLong(TrackStore.START,0)+5*3600000L;
            if (end<=now || end>=limit) return false;
            p.edit().putLong(TrackStore.END,Math.min(limit,end+minutes*60000L)).apply();
        } else if (!TrackStore.begin(c,now+minutes*60000L)) return false;
        if (requestStart(c)) return true;
        new TrackStore(c).finish("manual",now);
        return false;
    }

    static void stopTrack(Context c) {
        if (!trackActive(c)) return;
        if (instance==null) {
            long end=settings(c).getLong(TrackStore.END,0);
            long now=System.currentTimeMillis();
            new TrackStore(c).finish(now>=end ? "timeout":"manual",Math.min(end,now));
        }
        else {
            instance.finishTrack("manual",System.currentTimeMillis());
            instance.tick();
        }
    }

    static String trackInfo(Context c) {
        Tracking t=instance;
        if (!trackActive(c)) return settings(c).getString(TrackStore.STATUS,"Bereit");
        long seconds=Math.max(0,(System.currentTimeMillis()-settings(c).getLong(TrackStore.START,0))/1000L);
        return "Track · "+android.text.format.DateUtils.formatElapsedTime(seconds)+" · bis "+
            clock(settings(c).getLong(TrackStore.END,0))+
            (t==null || t.trackStore==null ? " · Start …" :
             " · "+t.trackStore.progress()+" · GPS "+t.trackInterval+" s");
    }

    static void trackActivity(String kind,long when) {
        if (instance!=null && instance.adaptive!=null) instance.adaptive.activity(kind,when);
    }

    static void trackSample(String kind,int confidence,long when) {
        if (instance!=null && instance.adaptive!=null) instance.adaptive.activitySample(kind,confidence,when);
    }

    private static final String KEEP_TRACK="net.gerhards.rainer.lunch.KEEP_TRACK";
    private static final String CUT_TRACK="net.gerhards.rainer.lunch.CUT_TRACK";
    private static final int WARNING_ID=33;
    private static final String WARNING_CHANNEL="track_drive_warning";
    private String warningId;

    private PendingIntent decision(String action) {
        Intent intent=new Intent(this,Receiver.class).setAction(action)
            .setData(android.net.Uri.parse("rainer-track://decision/"+warningId));
        return PendingIntent.getBroadcast(this,0,intent,PendingIntent.FLAG_IMMUTABLE);
    }

    private boolean warningAllowed() {
        NotificationManager manager=getSystemService(NotificationManager.class);
        NotificationChannel channel=manager.getNotificationChannel(WARNING_CHANNEL);
        return manager.areNotificationsEnabled() && channel!=null
            && channel.getImportance()!=NotificationManager.IMPORTANCE_NONE;
    }

    private boolean showWarning() {
        NotificationManager manager=getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(WARNING_CHANNEL,
            "Vermutete Autofahrt",NotificationManager.IMPORTANCE_DEFAULT));
        if (!warningAllowed()) return false;
        warningId=java.util.UUID.randomUUID().toString();
        PendingIntent keep=decision(KEEP_TRACK);
        Notification notice=new Notification.Builder(this,WARNING_CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setContentTitle("Autofahrt vermutet · Track endet in Kürze")
            .setContentText("Bei Bus, Bahn oder Seilbahn weiter aufzeichnen.")
            .setUsesChronometer(true).setChronometerCountDown(true)
            .setWhen(System.currentTimeMillis()+RentalCountdown.DELAY_MS)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .addAction(new Notification.Action.Builder(null,"Weiter aufzeichnen",keep).build())
            .addAction(new Notification.Action.Builder(null,"Jetzt beenden",decision(CUT_TRACK)).build())
            .setDeleteIntent(keep).setContentIntent(keep).build();
        try { manager.notify(WARNING_ID,notice); return true; }
        catch (SecurityException unavailable) { return false; }
    }

    static void rentalChanged() {
        if (instance!=null && instance.adaptive!=null) instance.adaptive.cancelRental();
    }

    private void decision(Intent intent) {
        if (warningId==null || adaptive==null || intent.getData()==null ||
                !warningId.equals(intent.getData().getLastPathSegment())) return;
        if (KEEP_TRACK.equals(intent.getAction())) {
            settings(this).edit().putString(AdaptiveTrack.KEEP,settings(this).getString(TrackStore.ID,null)).apply();
            adaptive.cancelRental();
        } else adaptive.confirmRental();
    }

    private java.util.List<Location> driveTail;
    private String pendingReason;
    private long pendingEnd;

    private void finishTrack(String reason,long end) {
        if (!trackActive(this)) return;
        if (pendingReason==null) {
            pendingReason=reason;
            pendingEnd=end;
        }
        if (adaptive!=null) adaptive.stop();
        adaptive=null;
        if (trackStore==null) trackStore=new TrackStore(this);
        if (!trackStore.finish(pendingReason,Math.min(pendingEnd,settings(this).getLong(TrackStore.END,pendingEnd)))) {
            handler.removeCallbacks(tick);
            handler.postDelayed(tick,30000);
            return;
        }
        boolean inferred="suspected_car".equals(pendingReason);
        pendingReason=null;
        trackStore=null;
        if (driveTail!=null) {
            for (Location point:driveTail) Diary.drivingPoint(this,point);
            driveTail=null;
            Notification notice=new Notification.Builder(this,CHANNEL)
                .setSmallIcon(android.R.drawable.ic_menu_mylocation)
                .setContentTitle("Track automatisch beendet")
                .setContentText(inferred?"Vermutete Autofahrt ohne Bluetooth":"Fahrt im eigenen Fahrzeug erkannt").setAutoCancel(true).build();
            if (ready(this)) getSystemService(NotificationManager.class).notify(32,notice);
        }
        RestMonitor.live(false);
        sampleStarted=0;
        activitySettingsChanged(this);
        bluetoothLogChanged();
    }

    private boolean runTrack() {
        if (!trackActive(this)) return false;
        SharedPreferences preferences=settings(this);
        long remaining=preferences.getLong(TrackStore.END,0)-System.currentTimeMillis();
        if (pendingReason!=null || preferences.contains(TrackStore.FINISH_REASON)
                || remaining<=0 || !new Store(this).module("tracks") || !ready(this)) {
            finishTrack(remaining<=0?"timeout":"manual",System.currentTimeMillis());
            return trackActive(this);
        }
        if (flightPaused(this)) {
            pauseRequests();
            updateNotification();
            handler.removeCallbacks(tick);
            handler.postDelayed(tick, Math.min(remaining, 15000L));
            return true;
        }
        updateIdle();
        if (adaptive==null) {
            clearVehicleSamples();
            if (listener!=null) completeSample("cancelled",null);
            getSystemService(AlarmManager.class).cancel(broadcast(this,WAKE_SERVICE));
            RestMonitor.live(true);
            bluetoothLogChanged();
            activitySettingsChanged(this);
            trackStore=new TrackStore(this);
            trackInterval=2;
            adaptive=new AdaptiveTrack(this,new AdaptiveTrack.Callback() {
                public void point(Location fix) {
                    if (trackStore!=null) trackStore.point(fix);
                }
                public void intervalChanged(int seconds) { trackInterval=seconds; }
                public boolean warn() { return showWarning(); }
                public void cancelWarning() {
                    warningId=null;
                    getSystemService(NotificationManager.class).cancel(WARNING_ID);
                }
                public boolean visible() {
                    if (warningId==null || !warningAllowed()) return false;
                    for (android.service.notification.StatusBarNotification n:
                            getSystemService(NotificationManager.class).getActiveNotifications())
                        if (n.getId()==WARNING_ID) return true;
                    return false;
                }
                public void driving(long wallMillis,java.util.List<Location> points,boolean inferred) {
                    if (!trackActive(Tracking.this)) return;
                    if (System.currentTimeMillis()>=settings(Tracking.this).getLong(TrackStore.END,0)) {
                        tick();
                        return;
                    }
                    driveTail=points;
                    finishTrack(inferred?"suspected_car":"car",wallMillis-1);
                    tick();
                }
            });
            if (!adaptive.start()) {
                finishTrack("manual",System.currentTimeMillis());
                settings(this).edit().putString(TrackStore.STATUS,"GPS nicht verfügbar · Track gestoppt").apply();
                return trackActive(this);
            }
        }
        updateNotification();
        handler.removeCallbacks(tick);
        // Handler deadlines do not wake the device from Doze.
        handler.postDelayed(tick,Math.min(remaining,15000));
        return true;
    }

    static void bluetoothLogChanged() {
        Tracking t=instance;
        if (t==null || !t.running || t.diagnostics==null) return;
        boolean on=BluetoothDiagnostics.allowed(t) &&
            (settings(t).getBoolean(BluetoothDiagnostics.ENABLED,false)
             || (settings(t).getBoolean(AdaptiveTrack.AUTO_END,true) && Vehicles.hasAny(t)));
        if (on && t.bluetoothLog==null) {
            t.bluetoothLog=new BluetoothDiagnostics(t,t.diagnostics);
            t.bluetoothLog.start();
        } else if (!on && t.bluetoothLog!=null) {
            t.bluetoothLog.stop();
            t.bluetoothLog=null;
            t.updateDeparturePermissions();
        }
    }

    static void wifiLogChanged() {
        Tracking t=instance;
        if (t==null || !t.running || t.diagnostics==null) return;
        boolean on=settings(t).getBoolean(WifiDiagnostics.ENABLED,false);
        if (on && t.wifiLog==null) {
            t.wifiLog=new WifiDiagnostics(t,t.diagnostics);
            t.wifiLog.start();
        } else if (!on && t.wifiLog!=null) {
            t.wifiLog.stop();
            t.wifiLog=null;
        }
    }

    static void diagnosticsChanged(boolean homeChanged) {
        Tracking t = instance;
        if (t == null || !t.running || t.diagnostics == null) return;
        boolean enabled = PowerDiagnostics.enabled(t);
        if (enabled) t.diagnostics.start();
        if (homeChanged) t.diagnostics.record(settings(t).getBoolean(WifiStay.HOME_TEST,false)
            ? "test_on" : "test_off");
        if (!enabled) t.diagnostics.stop();
    }
    static void activitySettingsChanged(Context c) {
        if (!ActivityTransitions.needed(c)) ActivityTransitions.stop(c);
        else if (instance != null && instance.running) ActivityTransitions.start(c);
        if (instance != null) instance.updateDeparturePermissions();
    }

    static void activityEvent(String kind,long eventElapsed) {
        Tracking t = instance;
        if (t != null && t.running && deadline(t) > System.currentTimeMillis())
            t.diagnostics.record(kind,eventElapsed);
    }

    static boolean vehicleActivity(boolean start, long when) {
        Tracking t=instance;
        if (t==null || !t.acceptsVehicleEdges() || !ActivityTransitions.enabled(t)) return false;
        boolean reschedule = (!start || new Store(t).departureSettings()[0]>0)
            && t.departureSampling.activity(start,when,SystemClock.elapsedRealtime());
        VehicleFix.Request request = new VehicleFix.Request(start ? VehicleFix.Trigger.CAR_START : VehicleFix.Trigger.CAR_END,
            when,null,false);
        boolean offered = t.offerVehicleEdge(request);
        if (start && reschedule && !offered && t.departureSampling.startedAt(when)) t.rest.activityDetected();
        boolean changed = t.deepDrive.activity(start,when,SystemClock.elapsedRealtime());
        if (start && changed && !reschedule && !offered && Build.VERSION.SDK_INT>=31
                && ActivityTransitions.deepDrive(t)) t.rest.activityDetected();
        return offered || reschedule || changed;
    }

    static boolean departureMotion(String kind, long when) {
        Tracking t=instance;
        return t!=null && t.acceptsVehicleEdges() && t.departureSampling.triggered()
            && t.departureSampling.motion(kind,when);
    }

    static void vehicleActivityChanged() {
        if (instance!=null) instance.tick();
    }

    static void vehicleBluetooth(boolean start,long when,String tag,boolean carAudio) {
        Tracking t=instance;
        if (t==null || !t.acceptsVehicleEdges()) return;
        boolean reschedule = t.departureBluetoothAllowed(tag) && (!start || new Store(t).departureSettings()[0]>0)
            && t.departureSampling.bluetooth(start,tag,when,SystemClock.elapsedRealtime());
        if (start && reschedule) t.rest.activityDetected();
        VehicleFix.Request request = new VehicleFix.Request(start ? VehicleFix.Trigger.BT_START : VehicleFix.Trigger.BT_END,
            when,tag,carAudio);
        boolean changed = (!start || t.departureBluetoothAllowed(tag))
            && t.deepDrive.bluetooth(start,tag,when,SystemClock.elapsedRealtime());
        if (start && changed && !reschedule && Build.VERSION.SDK_INT>=31
                && ActivityTransitions.deepDrive(t)) t.rest.activityDetected();
        if (t.offerVehicleEdge(request) || reschedule || changed) t.tick();
    }

    static void departureBluetoothLost(String tag) {
        Tracking t=instance;
        if (t==null || !t.running) return;
        long now=SystemClock.elapsedRealtime();
        boolean changed=t.deepDrive.bluetooth(false,tag,now,now);
        if (t.departureSampling.bluetoothLost(tag,now) || changed) t.tick();
    }

    private boolean acceptsVehicleEdges() {
        return running && rest!=null && !trackActive(this) && !flightPaused(this) && !flight.flying()
            && deadline(this)>System.currentTimeMillis() && ready(this) && new Store(this).module("timeline");
    }

    private boolean offerVehicleEdge(VehicleFix.Request request) {
        if (!vehicleEnabled(request) || !vehicleFix.offer(request,SystemClock.elapsedRealtime())) return false;
        if (request.trigger==VehicleFix.Trigger.CAR_START) rest.activityDetected();
        return true;
    }

    private boolean vehicleEnabled(VehicleFix.Request request) {
        if (!new Store(this).module("timeline")) return false;
        if (!request.trigger.bluetooth) return ActivityTransitions.measure(this);
        if (!BluetoothDiagnostics.allowed(this)) return false;
        boolean log=settings(this).getBoolean(BluetoothDiagnostics.ENABLED,false);
        return (log && request.carAudio) ||
            ((log || settings(this).getBoolean(AdaptiveTrack.AUTO_END,true)) && Vehicles.owns(this,request.tag));
    }

    private boolean departureBluetoothAllowed(String tag) {
        return bluetoothLog!=null && BluetoothDiagnostics.allowed(this) && Vehicles.owns(this,tag);
    }

    private void updateDeparturePermissions() {
        departureSampling.permissions(ActivityTransitions.enabled(this),this::departureBluetoothAllowed);
    }

    static void stopMeasurement(long onset) {
        Tracking t=instance;
        if (t==null || !t.acceptsVehicleEdges() || t.listener!=null || !ActivityTransitions.measure(t)
                || t.resting() || !WifiStay.label().isEmpty() || t.flight.flying()
                || t.getSystemService(PowerManager.class).isDeviceIdleMode()) return;
        long now=SystemClock.elapsedRealtime();
        long age=System.currentTimeMillis()-settings(t).getLong("fix",0L);
        if (t.departureSampling.stopDue(onset,now,age)) t.tick(true);
    }

    static void activityMeasurement(long onset) {
        Tracking t=instance;
        if (t==null || !t.running || t.rest==null || deadline(t)<=System.currentTimeMillis()) return;
        long now=SystemClock.elapsedRealtime();
        boolean enabled=ActivityTransitions.measure(t);
        boolean wifi=!WifiStay.label().isEmpty();
        boolean fresh=enabled && ActivityPolicy.fresh(now,onset) && !wifi;
        if (fresh) {
            t.rest.activityDetected();
            if (t.listener!=null && ActivityTransitions.allowDeep(t)) t.movementSample=true;
        }
        String reason=ActivityPolicy.suppression(now,onset,t.sampleStarted,enabled,t.listener!=null,
            wifi,t.getSystemService(PowerManager.class).isDeviceIdleMode(),ActivityTransitions.allowDeep(t));
        if (reason!=null) t.diagnostics.record(reason,-1);
        if (fresh) t.tick(reason==null);
    }

    static String deepStatus() {
        if (instance!=null && instance.stream!=null) return "Deep Doze · Autofahrt · GPS angefordert";
        return instance!=null && instance.listener!=null
            ? "Deep Doze · Einzelmessung läuft" : "Deep Doze · Messtakt pausiert";
    }

    private final BroadcastReceiver idleChanges = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (diagnostics != null) diagnostics.idleChanged(intent);
            tick();
        }
    };

    static boolean dozing() { return instance != null && instance.idle.pausesGps(); }
    static boolean lightIdle() { return instance != null && instance.idle == SampleSchedule.Idle.LIGHT; }

    private boolean updateIdle() {
        PowerManager power = getSystemService(PowerManager.class);
        SampleSchedule.Idle observed = SampleSchedule.Idle.observed(power.isDeviceIdleMode(),
                Build.VERSION.SDK_INT >= 33 && power.isDeviceLightIdleMode());
        if (idle == observed) return false;
        boolean wasDeep = idle.pausesGps();
        idle = observed;
        if (idle.pausesGps() && listener != null
                && (flight.flying() || (movementSample && ActivityTransitions.allowDeep(this)))) {
            // The provider has its own wall-time limit. Do not retain a CPU lock in Deep Doze.
            releaseCpu();
        } else if (idle.pausesGps() && listener != null) {
            if (vehicleAttempt!=null) {
                if (best==null) {
                    vehicleFix.retry(vehicleAttempt,SystemClock.elapsedRealtime());
                    completeSample("cancelled",null);
                } else {
                    completeSample("timeout",best);
                }
            } else {
                boolean retryDeparture = departing && best == null;
                completeSample("cancelled", best);
                departing = retryDeparture;
            }
        }
        rest.doze(idle, "awake");
        return wasDeep;
    }

    static void wifiDiagnostic(String kind) {
        Tracking t=instance;
        if (t!=null && t.running && t.diagnostics!=null) t.diagnostics.record(kind);
    }

    static void wifiChanged(boolean edited, boolean known) {
        wifiChanged(edited,known,false);
    }

    static void wifiChanged(boolean edited, boolean known, boolean vehicle) {
        Tracking t=instance;
        if (t==null || !t.running || t.rest==null) return;
        boolean staying=!RestMonitor.wifiLabel().isEmpty();
        if (!staying && !known) return;
        boolean left=t.rest.leave(edited);
        if (left && !edited) t.departing=true;
        if (t.listener==null) t.sampleStarted=0;
        t.tick(vehicle && left);
    }
    private int attemptIntervalSeconds;
    private long sampleStarted;

    private static SharedPreferences settings(Context context) {
        return Diary.prefs(context);
    }

    static boolean flightPaused(Context context) {
        return settings(context).getBoolean(FLIGHT_PAUSED, false);
    }

    static boolean flying(Context context) {
        return instance != null && !flightPaused(context) && instance.flight.flying();
    }

    static void setFlightPaused(Context context, boolean paused) {
        settings(context).edit().putBoolean(FLIGHT_PAUSED, paused).apply();
        if (paused) WifiStay.cancelVerification();
        if (instance != null) instance.tick();
        else if (!paused && deadline(context) > System.currentTimeMillis() && ready(context)) requestStart(context);
    }

    private static boolean granted(Context context, String permission) {
        return context.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean ready(Context context) {
        Store store = new Store(context);
        if (!store.module("timeline") && !store.module("tracks")) return false;
        NotificationManager notifications = context.getSystemService(NotificationManager.class);
        NotificationChannel channel = notifications.getNotificationChannel(CHANNEL);
        return granted(context, Manifest.permission.ACCESS_FINE_LOCATION)
                && notifications.areNotificationsEnabled()
                && (channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE);
    }

    private static boolean canRunInBackground(Context context) {
        return ready(context) && (Build.VERSION.SDK_INT < 29
                || granted(context, Manifest.permission.ACCESS_BACKGROUND_LOCATION));
    }

    static boolean canSchedule(Context context) {
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        return new Store(context).module("timeline") && canRunInBackground(context)
                && (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms());
    }

    private static boolean active() {
        return instance != null || starting;
    }

    static long until(Context context) {
        return active() ? deadline(context) : 0L;
    }

    static long manualUntil(Context context) {
        return active() ? manualEnd(context) : 0L;
    }

    static long automaticUntil(Context context) {
        return active() ? automaticEnd(context) : 0L;
    }

    private static long manualEnd(Context context) {
        if (!new Store(context).module("timeline")) return 0L;
        SharedPreferences preferences = settings(context);
        long legacy = preferences.getBoolean(LEGACY_AUTOMATIC, false)
                ? 0L : preferences.getLong(LEGACY_END, 0L);
        long end = preferences.getLong(MANUAL_END, legacy);
        return end > System.currentTimeMillis() ? end : 0L;
    }

    private static long automaticEnd(Context context) {
        Window current = allowedWindow(context, ZonedDateTime.now());
        return current == null ? 0L : current.end;
    }

    private static long deadline(Context context) {
        return Math.max(trackEnd(context), Math.max(manualEnd(context), automaticEnd(context)));
    }

    private static long trackEnd(Context context) {
        SharedPreferences preferences = settings(context);
        return preferences.contains(TrackStore.ID) && !preferences.contains(TrackStore.FINISH_REASON)
                && new Store(context).module("tracks") ? preferences.getLong(TrackStore.END, 0L) : 0L;
    }

    private static boolean finishSavedTrackIfNeeded(Context context, long now) {
        SharedPreferences preferences = settings(context);
        if (!preferences.contains(TrackStore.ID)) return false;
        long end = preferences.getLong(TrackStore.END, 0L);
        String reason = RecordingRecovery.trackFinishReason(now, end,
                preferences.getString(TrackStore.FINISH_REASON, null));
        if (reason == null) return false;
        new TrackStore(context).finish(reason, Math.min(end, now));
        return true;
    }

    static boolean start(Context context, long end) {
        if (!new Store(context).module("timeline")) return false;
        if (!ready(context) || end <= System.currentTimeMillis()) return false;
        SharedPreferences preferences = settings(context);
        long previous = preferences.getLong(MANUAL_END, -1L);
        long previousEnd = active() ? manualEnd(context) : 0L;
        if (!preferences.edit().putLong(MANUAL_END, Math.max(previousEnd, end)).commit()) return false;
        if (requestStart(context)) return true;
        SharedPreferences.Editor restore = preferences.edit();
        if (previous == -1L) restore.remove(MANUAL_END);
        else restore.putLong(MANUAL_END, previous);
        restore.apply();
        return false;
    }

    private static boolean requestStart(Context context) {
        if (instance != null && instance.running) {
            instance.tick();
            return true;
        }
        if (starting) return true;
        try {
            starting = true;
            context.startForegroundService(new Intent(context, Tracking.class));
            return true;
        } catch (IllegalStateException | SecurityException error) {
            starting = false;
            Log.w("LocationDiary", "Tracking could not start", error);
            return false;
        }
    }

    private static void recoverService(Context c) {
        if (active() || flightPaused(c) || deadline(c)<=System.currentTimeMillis()) return;
        recovering=true;
        if (!canRunInBackground(c) || !requestStart(c)) {
            recovering=false;
            reportBlocked(c);
        }
    }

    private static void restoreAfterRestart(Context c) {
        UserManager user = c.getSystemService(UserManager.class);
        if (user == null || !user.isUserUnlocked()) return;
        try {
            if (!new Store(c).cacheAllowed()) {
                SyncJob.cancel(c);
                return;
            }
            try {
                if (!active()) {
                    long now = System.currentTimeMillis();
                    finishSavedTrackIfNeeded(c, now);
                    if (RecordingRecovery.shouldResume(now, canRunInBackground(c), flightPaused(c),
                            manualEnd(c), automaticEnd(c), trackEnd(c))) {
                        recoverService(c);
                    }
                }
                schedule(c);
            } finally {
                SyncJob.restoreAfterRestart(c);
            }
        } catch (RuntimeException unavailable) {
            Log.w("LocationDiary", "Could not restore background work", unavailable);
        }
    }

    private static void reportBlocked(Context c) {
        if (PowerDiagnostics.enabled(c) && settings(c).contains("recording"))
            new PowerDiagnostics(c).record("activity_blocked",-1);
    }

    static void stop(Context context) {
        if (trackActive(context)) { stopTrack(context); return; }
        SharedPreferences preferences = settings(context);
        ZonedDateTime now = ZonedDateTime.now();
        Window current = currentWindow(preferences, now);
        SharedPreferences.Editor stopped = removeManualSession(preferences.edit());
        if (current != null) {
            if (preferences.getBoolean("all_day", false)) {
                stopped.putLong(SKIP_DAY, now.toLocalDate().toEpochDay());
            } else {
                stopped.putLong(SKIP_WINDOW, current.start);
            }
        }
        stopped.commit();
        // A pending start must still be allowed to meet the foreground-service deadline.
        if (instance != null) instance.endTracking();
        schedule(context, false);
    }

    private static void clearSession(Context context) {
        removeManualSession(settings(context).edit()).apply();
    }

    private static SharedPreferences.Editor removeManualSession(SharedPreferences.Editor editor) {
        return editor.remove(MANUAL_END).remove(LEGACY_END).remove(LEGACY_AUTOMATIC);
    }

    static void suspend(Context context) {
        if (trackActive(context)) stopTrack(context);
        clearSession(context);
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        alarms.cancel(broadcast(context, OPEN_WINDOW));
        alarms.cancel(broadcast(context, WAKE_SERVICE));
        if (instance != null) instance.endTracking();
        context.getSystemService(NotificationManager.class).cancel(WARNING_ID);
        WifiStay.resetAccount();
        Diary.reset();
    }

    static void schedule(Context context) {
        schedule(context, true);
        if (instance != null) instance.tick();
    }

    static long nextStart(Context context) {
        return nextStart(context, true);
    }

    private static long nextStart(Context context, boolean includeCurrent) {
        SharedPreferences preferences = settings(context);
        if (!preferences.getBoolean("window", false) || !canSchedule(context)) return 0L;

        ZonedDateTime now = ZonedDateTime.now();
        long epoch = now.toInstant().toEpochMilli();
        if (includeCurrent && !active() && !flightPaused(context)
                && allowedWindow(context, now) != null) return epoch + SECOND;
        for (int offset = 0; offset <= 7; offset++) {
            Window candidate = window(preferences, now.toLocalDate().plusDays(offset), now.getZone());
            if (candidate != null && candidate.start > epoch) return candidate.start;
        }
        return 0L;
    }

    private static Window allowedWindow(Context context, ZonedDateTime now) {
        SharedPreferences preferences = settings(context);
        Window current = currentWindow(preferences, now);
        if (current == null || !canSchedule(context)) return null;
        boolean skipped = preferences.getBoolean("all_day", false)
                ? now.toLocalDate().toEpochDay() == preferences.getLong(SKIP_DAY, Long.MIN_VALUE)
                : current.start == preferences.getLong(SKIP_WINDOW, 0L);
        return skipped ? null : current;
    }

    private static void schedule(Context context, boolean includeCurrent) {
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        PendingIntent alarm = broadcast(context, OPEN_WINDOW);
        alarms.cancel(alarm);
        long next = nextStart(context, includeCurrent);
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
        if (settings.getBoolean("all_day", false)) {
            long start = date.atStartOfDay(zone).toInstant().toEpochMilli();
            long end = date.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli();
            return end > start ? new Window(start, end) : null;
        }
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
        boolean recovered = recovering || intent==null;
        recovering=false;
        finishSavedTrackIfNeeded(this, System.currentTimeMillis());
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
            notificationText = statusText();
            startForeground(NOTIFICATION_ID, notification(notificationText));
        } catch (IllegalStateException | SecurityException error) {
            Log.w("LocationDiary", "Location foreground service unavailable", error);
            if (trackActive(this)) new TrackStore(this).finish("manual",System.currentTimeMillis());
            if (recovered) reportBlocked(this);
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
            notifications.cancel(WARNING_ID);
            running = true;
            instance = this;
            locations = getSystemService(LocationManager.class);
            Diary.begin(this);
            diagnostics = new PowerDiagnostics(this);
            diagnosticsChanged(false);
            if (recovered) diagnostics.record("service_recovered");
            rest = new RestMonitor(this, this::tick);
            IntentFilter filter = new IntentFilter(PowerManager.ACTION_DEVICE_IDLE_MODE_CHANGED);
            if (Build.VERSION.SDK_INT >= 33) {
                filter.addAction(PowerManager.ACTION_DEVICE_LIGHT_IDLE_MODE_CHANGED);
                registerReceiver(idleChanges, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                registerReceiver(idleChanges, filter);
            }
            WifiStay.watch(this);
            wifiLogChanged();
            bluetoothLogChanged();
            activitySettingsChanged(this);
            ActivitySamples.refresh(this);
        }
        schedule(this, false);
        tick();
        return START_STICKY;
    }

    private Notification notification(String text) {
        Intent open = new Intent(this, DiaryActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent activity = PendingIntent.getActivity(this, 1, open, PendingIntent.FLAG_IMMUTABLE);
        boolean track=trackActive(this);
        Notification.Builder builder = new Notification.Builder(this, CHANNEL)
                .setContentTitle(track?"Trackaufzeichnung":"Standorttagebuch")
                .setContentText(text.replace("\n", " · "))
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setSmallIcon(android.R.drawable.ic_menu_mylocation)
                .setContentIntent(activity)
                .setOngoing(true)
                .setShowWhen(false)
                .setOnlyAlertOnce(true)
                .setDeleteIntent(broadcast(this, track?STOP_TRACK:STOP))
                .addAction(new Notification.Action.Builder(
                        null, track?"Track beenden":"Stoppen", broadcast(this, track?STOP_TRACK:STOP)).build());
        if (Build.VERSION.SDK_INT >= 31) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        }
        return builder.build();
    }

    private String statusText() {
        if (flightPaused(this)) return "Standortmessungen pausiert";
        if (trackActive(this)) return trackInfo(this);
        long manual = manualEnd(this);
        long auto = automaticEnd(this);
        StringBuilder text = new StringBuilder();
        if (manual != 0L) text.append("Manuell bis ").append(clock(manual));
        if (auto != 0L) {
            if (text.length() != 0) text.append('\n');
            text.append("Automatik bis ").append(clock(auto));
        }
        if (text.length() == 0) return "Aufzeichnung beendet";
        if (flight.flying()) {
            text.append("\nFlug erkannt");
            if (listener != null) return text.append(" · Standortmessung läuft").toString();
            long next = nextFix(this);
            if (next != 0L) text.append(" · Nächste Messung ca. ").append(clock(next));
            return text.toString();
        }
        if (WifiStay.testingHome()) text.append("\nDoze-Test im Heimnetz aktiv");
        if (idle.pausesGps()) return text.append("\n").append(deepStatus()).toString();
        if (idle == SampleSchedule.Idle.LIGHT) text.append("\nLight Doze");
        if (!WifiStay.label().isEmpty()) return text.append("\nBekannter Ort · ").append(WifiStay.label()).append(" · GPS pausiert").toString();
        if (resting()) return text.append("\nRuhepause · startet bei Bewegung").toString();
        if (listener != null) return text.append("\nStandortmessung läuft").toString();
        long next = nextFix(this);
        if (next != 0L) text.append("\nNächste Messung ca. ").append(clock(next));
        return text.toString();
    }

    private static String clock(long epoch) {
        ZoneId zone = ZoneId.systemDefault();
        LocalDate day = Instant.ofEpochMilli(epoch).atZone(zone).toLocalDate();
        DateFormat format = day.equals(LocalDate.now(zone))
                ? DateFormat.getTimeInstance(DateFormat.SHORT)
                : DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT);
        return format.format(new Date(epoch));
    }

    private void updateNotification() {
        String text = statusText();
        if (!text.equals(notificationText)) {
            notificationText = text;
            getSystemService(NotificationManager.class).notify(NOTIFICATION_ID, notification(text));
        }
    }

    static void samplingChanged() {
        if (instance == null) return;
        Tracking tracking = instance;
        if (tracking.rest != null) tracking.rest.settingsChanged();
        tracking.tick();
    }

    private boolean resting() {
        return flightPaused(this)
            || (!flight.flying() && (idle.pausesGps() || (listener == null && rest != null && rest.paused())));
    }

    static long nextFix(Context context) {
        if (instance == null || trackActive(context) || instance.resting()) return 0L;
        long end = deadline(context);
        long now = System.currentTimeMillis();
        if (end <= now) return 0L;
        long elapsed = SystemClock.elapsedRealtime();
        long delay = instance.listener == null ? Math.max(0L, instance.nextSample(elapsed) - elapsed) : 0L;
        return now + delay < end ? now + delay : 0L;
    }

    private long nextSample(long elapsed) {
        if (flight.flying()) return flight.nextDue();
        return periodicCadence(elapsed).due;
    }

    private DepartureSampling.Cadence periodicCadence(long elapsed) {
        int regular = intervalSeconds(this);
        if (!departureSampling.triggered()) return DepartureSampling.regular(sampleStarted,regular);
        updateDeparturePermissions();
        int[] configured = new Store(this).departureSettings();
        if (configured[0]<=0) departureSampling.reset(elapsed);
        return departureSampling.cadence(elapsed,sampleStarted,regular,configured[0],configured[1]);
    }

    static int intervalSeconds(Context context) {
        SharedPreferences preferences = settings(context);
        int legacy = preferences.getInt("interval", 0);
        int configured = preferences.getInt("interval_s", legacy * 60);
        return configured >= 60 && configured <= 900 ? configured : DEFAULT_INTERVAL_SECONDS;
    }

    private void tick() { tick(false); }

    private void tick(boolean activity) {
        if (!running || runTrack()) return;
        long remaining = deadline(this) - System.currentTimeMillis();
        if (remaining <= 0L || !ready(this)) {
            clearSession(this);
            endTracking();
            schedule(this, false);
            return;
        }
        if (flightPaused(this)) {
            pauseRequests();
            armNextWake();
            updateNotification();
            return;
        }
        if (vehicleAttempt!=null && !vehicleEnabled(vehicleAttempt)) completeSample("cancelled",null);
        if (listener!=null && SystemClock.elapsedRealtime() >= sampleExpiry) completeSample("timeout",best);
        boolean resumed = updateIdle();
        RestMonitor.wifiHeartbeat();
        boolean wake = !idle.pausesGps() && rest.consumeWake();
        long elapsed = SystemClock.elapsedRealtime();
        long lastFix = settings(this).getLong("fix", 0L);
        boolean stale = lastFix == 0L || System.currentTimeMillis() - lastFix >= WAKE_MIN_AGE;
        boolean paused = resting();
        startVehicleSample(elapsed);
        if (flight.flying()) {
            if (listener == null && elapsed >= flight.nextDue()) {
                beginSample(SampleSchedule.flight(idle, elapsed, flight.nextDue()), FlightSampling.INTERVAL_SECONDS);
            }
        } else if (listener == null && idle.pausesGps() && activity) {
            int interval=intervalSeconds(this);
            SampleSchedule single=SampleSchedule.deepMovement(idle,
                ActivityTransitions.allowDeep(this) && WifiStay.label().isEmpty(),departing,interval);
            if (single!=null) beginSample(single,interval);
        } else if (listener == null && !paused) {
            DepartureSampling.Cadence cadence = periodicCadence(elapsed);
            int interval = cadence.seconds;
            long due = cadence.due;
            boolean restart = (resumed && stale) || (wasPaused && elapsed >= due);
            boolean extra = activity && WifiStay.label().isEmpty();
            SampleSchedule schedule = SampleSchedule.due(idle,elapsed,due,interval,departing,wake,restart,extra);
            wasPaused = false;
            if (schedule != null) beginSample(schedule,interval);
        } else if (paused) {
            wasPaused = true;
        }
        if (running) {
            syncStream(SystemClock.elapsedRealtime());
            armNextWake();
            updateNotification();
        }
    }

    static void deepDriveChanged() {
        Tracking t=instance;
        if (t==null) return;
        t.retryStreamAt=0;
        t.tick();
    }

    private long driveDeadline(long now) {
        if (Build.VERSION.SDK_INT<31 || !idle.pausesGps() || !ActivityTransitions.deepDrive(this)
                || !acceptsVehicleEdges() || listener!=null || !WifiStay.label().isEmpty()
                || rest.paused() || !getSystemService(PowerManager.class).isDeviceIdleMode()) return 0;
        long end=deepDrive.until(now,ActivityTransitions.enabled(this),this::departureBluetoothAllowed);
        return Math.min(end,now+deadline(this)-System.currentTimeMillis());
    }

    private void stopStream() {
        DriveStream old=stream;
        if (old==null) return;
        stream=null;
        handler.removeCallbacks(old);
        locations.removeUpdates(old);
        long now=SystemClock.elapsedRealtime();
        if (old.due<=now && old.due<old.end) {
            long waited=Math.min(now,old.end)-old.due;
            old.record(now,waited>=Math.min(FIX_TIMEOUT,old.seconds*SECOND) ? "timeout" : "cancelled",null);
        }
        diagnostics.record("drive_release");
    }

    // Android owns the expiry even if the main thread sleeps. No wake lock or idle alarm.
    private void syncStream(long now) {
        long end=driveDeadline(now);
        if (end<=now || now<retryStreamAt) {
            stopStream();
            return;
        }
        DepartureSampling.Cadence cadence=periodicCadence(now);
        if (stream!=null && stream.seconds==cadence.seconds && Math.abs(stream.end-end)<1000) return;
        stopStream();
        long due=cadence.due==0 ? now : Math.max(cadence.due,now);
        if (due>=end) return;
        stream=new DriveStream(now,due,end,cadence.seconds);
        diagnostics.record("drive_request");
        try {
            if (locations.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
                android.location.LocationRequest request=new android.location.LocationRequest.Builder(cadence.seconds*SECOND)
                    .setMinUpdateIntervalMillis(cadence.seconds*SECOND/2)
                    .setDurationMillis(end-now)
                    .setQuality(android.location.LocationRequest.QUALITY_HIGH_ACCURACY).build();
                locations.requestLocationUpdates(LocationManager.GPS_PROVIDER,request,getMainExecutor(),stream);
                stream.arm(now);
                return;
            }
        } catch (IllegalArgumentException | SecurityException error) {
            Log.w("LocationDiary","Drive GPS unavailable",error);
        }
        retryStreamAt=now+cadence.seconds*SECOND;
        stream.record(now,"unavailable",null);
        stopStream();
    }

    private final class DriveStream implements LocationListener, Runnable {
        final long end;
        final int seconds;
        long due,requested;

        DriveStream(long start,long due,long end,int seconds) {
            this.requested=start;
            this.due=due;
            this.end=end;
            this.seconds=seconds;
        }

        void arm(long now) {
            handler.removeCallbacks(this);
            handler.postDelayed(this,Math.max(1L,Math.min(end,due+Math.min(FIX_TIMEOUT,seconds*SECOND))-now));
        }

        void record(long now,String result,Location fix) {
            int target=Math.max(10,Math.min(30,settings(Tracking.this).getInt("accuracy",20)));
            long slot=DeepDrive.timeoutSlot(due,Math.min(end-1,now),seconds);
            long start=Math.min(now,Math.max(requested,slot));
            Diary.record(Tracking.this,fix,now-start,result,seconds,target,
                SampleSchedule.drive(start,due,seconds),idle,false);
            if (!"cancelled".equals(result)) sampleStarted=fix==null ? Math.min(slot,now) : now;
            requested=now;
            due=Math.max(slot, sampleStarted)+seconds*SECOND;
        }

        @Override public void run() { receive(null); }
        @Override public void onLocationChanged(Location location) { receive(location); }

        void receive(Location fix) {
            if (stream!=this) return;
            long now=SystemClock.elapsedRealtime();
            if (now>=end || driveDeadline(now)<=now) {
                stopStream();
                tick();
                return;
            }
            if (fix!=null) {
                long measured=TimeUnit.NANOSECONDS.toMillis(fix.getElapsedRealtimeNanos());
                if (!fix.hasAccuracy() || !DeepDrive.usable(measured,now,requested,due,fix.getAccuracy())) return;
                int target=Math.max(10,Math.min(30,settings(Tracking.this).getInt("accuracy",20)));
                if (fix.getAccuracy()>target) return;
                record(now,"fix",fix);
                LastAltitude.remember(Tracking.this,fix,true);
                WifiPlaces.Place place=WifiStay.check(fix);
                if (place!=null && place.pause && !WifiStay.testingHome()) rest.arrive(place);
            } else if (now>=due) {
                record(now,"timeout",null);
            }
            if (stream==this) arm(now);
            tick();
        }
    }

    private void startVehicleSample(long now) {
        handler.removeCallbacks(vehicleTick);
        if (vehicleAttempt!=null || flight.flying()) return;
        VehicleFix.Request request=vehicleFix.next(now,this::vehicleEnabled);
        if (request==null || (idle.pausesGps() && !ActivityTransitions.allowDeep(this))) return;
        long delay=vehicleFix.delay(request,now);
        if (delay!=0) {
            handler.postDelayed(vehicleTick,delay);
            return;
        }
        vehicleFix.start(request);
        int interval=intervalSeconds(this);
        SampleSchedule schedule=SampleSchedule.vehicle(idle,request.trigger,interval);
        if (Diary.recordRecentVehicleFix(this,now,request.eventAt,interval,schedule)) {
            // A second edge may already be queued. Keep its original timing.
            if (vehicleFix.next(now,this::vehicleEnabled)!=null) handler.post(vehicleTick);
            return;
        }
        if (listener!=null) {
            boolean wasDeparting=departing;
            completeSample("cancelled",null);
            departing=wasDeparting;
        }
        vehicleAttempt=request;
        beginSample(schedule,interval);
    }

    private void armNextWake() {
        long now = System.currentTimeMillis();
        long manual = manualEnd(this);
        long auto = automaticEnd(this);
        long transition = Math.max(manual, auto);
        if (manual != 0L && auto != 0L) transition = Math.min(manual, auto);
        long nextWindow = nextStart(this, false);
        if (nextWindow != 0L) transition = Math.min(transition, nextWindow);
        long delay = Math.max(0L, transition - now);
        long elapsed = SystemClock.elapsedRealtime();
        long sampleDelay = Long.MAX_VALUE;
        if (listener == null && !resting()) {
            sampleDelay = Math.max(0L, nextSample(elapsed) - elapsed);
        } else if (listener != null && flight.flying()) {
            // Handler time stops during suspend, including when a flight attempt gets no provider callback.
            sampleDelay = Math.max(0L, sampleExpiry - elapsed);
        }
        boolean boundary = delay <= sampleDelay;
        delay = Math.min(delay, sampleDelay);
        handler.removeCallbacks(tick);
        handler.postDelayed(tick, delay);
        AlarmManager alarms = getSystemService(AlarmManager.class);
        PendingIntent alarm = broadcast(this, WAKE_SERVICE);
        // Replacing the same pending intent removes any previous sampling alarm.
        if (boundary || flight.flying()) {
            alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, elapsed + delay, alarm);
        } else {
            alarms.set(AlarmManager.ELAPSED_REALTIME_WAKEUP, elapsed + delay, alarm);
        }
    }

    private void beginSample(SampleSchedule schedule,int interval) {
        if (flightPaused(this)) return;
        stopStream();
        diagnostics.record("sample_start");
        attempt = schedule;
        best = null;
        lastHeightFix = null;
        attemptIntervalSeconds = interval;
        boolean flightAttempt = interval == FlightSampling.INTERVAL_SECONDS;
        boolean vehicle = vehicleAttempt!=null;
        accuracy = vehicle ? VehicleFix.TARGET_METERS : flightAttempt ? FlightSampling.ACCURACY_METERS
                : Math.max(10, Math.min(30, settings(this).getInt("accuracy", 20)));
        if (departing && !flightAttempt && !vehicle) accuracy=5;
        long limit=departing && !flightAttempt && !vehicle ? 2*FIX_TIMEOUT : FIX_TIMEOUT;
        if (!vehicle && !flightAttempt && !departing && interval < intervalSeconds(this)) {
            limit=Math.min(limit, interval * SECOND);
        }
        long sampleStartedNanos = SystemClock.elapsedRealtimeNanos();
        attemptStarted = TimeUnit.NANOSECONDS.toMillis(sampleStartedNanos);
        if (!vehicle) sampleStarted=attemptStarted;
        sampleExpiry=attemptStarted+limit;
        movementSample=vehicle || idle.pausesGps() || "activity".equals(schedule.trigger) || "motion".equals(schedule.trigger);
        if (!idle.pausesGps()) {
            PowerManager power = getSystemService(PowerManager.class);
            wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, getPackageName() + ":diary-fix");
            wakeLock.acquire(limit + 5000L);
        }
        listener = new LocationListener() {
            @Override public void onLocationChanged(Location location) {
                if (listener != this || flightPaused(Tracking.this)) return;
                if (SystemClock.elapsedRealtime() >= sampleExpiry) { finishSample("timeout"); return; }
                if (!location.hasAccuracy() || location.getAccuracy() <= 0
                        || !Float.isFinite(location.getAccuracy())
                        || location.getElapsedRealtimeNanos() < sampleStartedNanos) {
                    return;
                }
                if (LastAltitude.available(location) && (lastHeightFix == null
                        || location.getElapsedRealtimeNanos() > lastHeightFix.getElapsedRealtimeNanos())) {
                    lastHeightFix = location;
                }
                if (best == null || location.getAccuracy() < best.getAccuracy()) best = location;
                if (location.getAccuracy() <= accuracy) finishSample("fix");
            }

            @Override public void onProviderEnabled(String provider) {}
            @Override public void onProviderDisabled(String provider) {}
            @Override public void onStatusChanged(String provider, int status, Bundle extras) {}
        };
        boolean listening = listen(LocationManager.GPS_PROVIDER);
        if (!flightAttempt && !vehicle) listening = listen(LocationManager.NETWORK_PROVIDER) || listening;
        if (listening) {
            timeout = () -> finishSample("timeout");
            handler.postDelayed(timeout, limit);
        } else {
            finishSample("unavailable");
        }
    }

    private boolean listen(String provider) {
        try {
            if (!locations.isProviderEnabled(provider)) return false;
            if (Build.VERSION.SDK_INT >= 31) {
                // Handler time stops during suspend. Bound the location request in Android too.
                android.location.LocationRequest request = new android.location.LocationRequest.Builder(1000L)
                    .setDurationMillis(Math.max(1L,sampleExpiry-SystemClock.elapsedRealtime()))
                    .setQuality(LocationManager.GPS_PROVIDER.equals(provider)
                        ? android.location.LocationRequest.QUALITY_HIGH_ACCURACY
                        : android.location.LocationRequest.QUALITY_BALANCED_POWER_ACCURACY).build();
                locations.requestLocationUpdates(provider,request,getMainExecutor(),listener);
            } else locations.requestLocationUpdates(provider, 1000L, 0f, listener, Looper.getMainLooper());
            return true;
        } catch (IllegalArgumentException | SecurityException error) {
            Log.w("LocationDiary", "Location provider unavailable", error);
            return false;
        }
    }

    private void finishSample(String result) {
        long remaining = deadline(this) - System.currentTimeMillis();
        if (remaining > 0L && ready(this) && !flightPaused(this)
                && (vehicleAttempt==null || vehicleEnabled(vehicleAttempt))) {
            completeSample(result, best);
        } else {
            completeSample("cancelled", null);
        }
        tick();
    }

    private void completeSample(String result, Location fix) {
        long now=SystemClock.elapsedRealtime();
        long durationMs = now - attemptStarted;
        VehicleFix.Request vehicle=vehicleAttempt;
        vehicleAttempt=null;
        releaseSample();
        diagnostics.record("sample_end");
        if (vehicle!=null) {
            LastAltitude.remember(this,lastHeightFix,true);
            lastHeightFix=null;
            Diary.record(this,fix,durationMs,result,attemptIntervalSeconds,accuracy,attempt,idle,true);
            if (fix!=null) {
                if (WifiStay.label().isEmpty()) departing=false;
                if (nextSample(now)<=now) sampleStarted=attemptStarted;
            }
            if (fix==null && !"cancelled".equals(result)) vehicleFix.retry(vehicle,now);
            return;
        }
        if (!"cancelled".equals(result)) {
            boolean accepted = observeFlightFix(fix);
            if (attemptIntervalSeconds == FlightSampling.INTERVAL_SECONDS && !accepted) {
                fix = null;
                if ("fix".equals(result)) result = "timeout";
                flight.missed(SystemClock.elapsedRealtime());
                if (!flight.flying()) lastFlightFix = null;
            }
        }
        LastAltitude.remember(this, lastHeightFix, true);
        lastHeightFix = null;
        String previous=settings(this).getString("last_point",null);
        Diary.record(this, fix, durationMs, result, attemptIntervalSeconds, accuracy, attempt, idle,false);
        departing=false;
        String point=settings(this).getString("last_point",null);
        if (fix!=null && point!=null && !point.equals(previous)) {
            boolean testing=WifiStay.testingHome();
            WifiPlaces.Place place=WifiStay.check(fix);
            if (testing!=WifiStay.testingHome()) rest.settingsChanged();
            if (WifiStay.testingHome()) return;
            if (place!=null && place.pause) rest.arrive(place);
            else {
                rest.interruptPending();
                rest.observe(fix);
            }
        } else if (rest!=null) rest.observe(null);
    }

    private boolean observeFlightFix(Location fix) {
        if (fix == null || !LocationManager.GPS_PROVIDER.equals(fix.getProvider()) || !fix.hasAccuracy()) return false;
        double distance = lastFlightFix == null ? Double.NaN : lastFlightFix.distanceTo(fix);
        double speedUpper = fix.hasSpeed() && fix.hasSpeedAccuracy()
                ? fix.getSpeed() + fix.getSpeedAccuracyMetersPerSecond() : Double.POSITIVE_INFINITY;
        long timestamp = TimeUnit.NANOSECONDS.toMillis(fix.getElapsedRealtimeNanos());
        boolean wasFlying = flight.flying();
        if (!flight.accept(timestamp, fix.getAccuracy(), distance, speedUpper)) return false;
        if (!wasFlying && flight.flying()) departureSampling.reset(SystemClock.elapsedRealtime());
        lastFlightFix = fix;
        return true;
    }

    private void pauseRequests() {
        clearVehicleSamples();
        if (listener != null) completeSample("cancelled", null);
        if (adaptive != null) {
            adaptive.stop();
            adaptive = null;
            RestMonitor.live(false);
        }
        flight.reset();
        lastFlightFix = null;
        sampleStarted = 0L;
    }

    private void clearVehicleSamples() {
        stopStream();
        deepDrive.reset(SystemClock.elapsedRealtime());
        retryStreamAt=0;
        vehicleFix.clear();
        departureSampling.reset(SystemClock.elapsedRealtime());
        handler.removeCallbacks(vehicleTick);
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
        releaseCpu();
    }

    private void releaseCpu() {
        if (wakeLock != null) {
            if (wakeLock.isHeld()) wakeLock.release();
            wakeLock = null;
        }
    }

    private void endTracking() {
        cleanUp(false);
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private void cleanUp(boolean restarting) {
        if (!running) return;
        running = false;
        if (adaptive!=null) {
            adaptive.stop();
            adaptive=null;
            RestMonitor.live(false);
        }
        WifiStay.cancelGrace();
        if (bluetoothLog!=null) { bluetoothLog.stop(); bluetoothLog=null; }
        if (wifiLog!=null) { wifiLog.stop(); wifiLog=null; }
        unregisterReceiver(idleChanges);
        instance = null;
        handler.removeCallbacks(tick);
        clearVehicleSamples();
        getSystemService(AlarmManager.class).cancel(broadcast(this, WAKE_SERVICE));
        if (listener != null) completeSample("cancelled", null);
        if (rest != null) {
            rest.close(restarting);
            rest = null;
        }
        ActivitySamples.stop(this);
        ActivityTransitions.stop(this);
        diagnostics.stop();
        diagnostics = null;
        idle = SampleSchedule.Idle.ACTIVE;
        flight.reset();
        lastFlightFix = null;
        wasPaused = false;
        notificationText = null;
        sampleStarted = 0L;
        Diary.battery(this);
        Diary.flush(this);
    }

    @Override public void onDestroy() {
        cleanUp(ready(this) && deadline(this)>System.currentTimeMillis());
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    public static final class Receiver extends BroadcastReceiver {
        @Override public void onReceive(Context context, Intent intent) {
            String action = intent.getAction();
            if (KEEP_TRACK.equals(action) || CUT_TRACK.equals(action)) {
                if (instance!=null) instance.decision(intent);
                else context.getSystemService(NotificationManager.class).cancel(WARNING_ID);
            } else if (STOP_TRACK.equals(action)) {
                stopTrack(context);
            } else if (STOP.equals(action)) {
                stop(context);
            } else if (WAKE_SERVICE.equals(action)) {
                if (instance != null) instance.tick();
                else recoverService(context);
            } else if (OPEN_WINDOW.equals(action)) {
                if (!flightPaused(context) && allowedWindow(context, ZonedDateTime.now()) != null)
                    requestStart(context);
                schedule(context, false);
            } else if (Intent.ACTION_BOOT_COMPLETED.equals(action)
                    || Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
                restoreAfterRestart(context);
            } else if (Intent.ACTION_TIME_CHANGED.equals(action)
                    || Intent.ACTION_TIMEZONE_CHANGED.equals(action)
                    || AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED.equals(action)) {
                schedule(context);
            }
        }
    }
}
