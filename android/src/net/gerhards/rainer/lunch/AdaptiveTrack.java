package net.gerhards.rainer.lunch;

import android.content.Context;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.location.LocationRequest;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/** Fine-grained recording within the existing location foreground service. Main thread only. */
final class AdaptiveTrack {
    static final String RENTAL="track_without_bluetooth";
    static final String KEEP="track_rental_veto";
    static final String AUTO_END = "track_auto_end";
    private static final String TAG = "AdaptiveTrack";
    private static final Set<String> connectedTags = new LinkedHashSet<>();
    private static AdaptiveTrack active;

    interface Callback {
        void point(Location location);
        void driving(long wallMillis, List<Location> carPoints,boolean inferred);
        boolean warn();
        void cancelWarning();
        boolean visible();
        void intervalChanged(int seconds);
    }

    private final Context context;
    private final Callback callback;
    private final LocationManager locations;
    private final AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final ArrayDeque<Location> possibleDrive = new ArrayDeque<>();
    private final Runnable watchdog = this::lostFix;
    private int requestedInterval;
    private long started, lastFix = -1;
    private String drivingTag;
    private boolean stopped;
    private final RentalPolicy rental=new RentalPolicy();
    private final RentalCountdown countdown=new RentalCountdown();
    private final ArrayDeque<Location> rentalPoints=new ArrayDeque<>();
    private final Runnable stale=this::cancelRental;

    private final LocationListener listener = new LocationListener() {
        @Override public void onLocationChanged(Location location) { onFix(location); }
        @Override public void onProviderDisabled(String provider) { lostFix(); }
        @Override public void onProviderEnabled(String provider) { lostFix(); }
        @Override public void onStatusChanged(String provider, int status, Bundle extras) {}
    };

    AdaptiveTrack(Context context, Callback callback) {
        this.context = context;
        this.callback = callback;
        locations = context.getSystemService(LocationManager.class);
    }

    boolean start() {
        if (stopped || active != null || locations == null) return false;
        started = SystemClock.elapsedRealtime();
        active = this;
        if (request(AdaptiveTrackPolicy.FAST_SECONDS)) return true;
        stop();
        return false;
    }

    void stop() {
        if (stopped) return;
        stopped = true;
        cancelRental();
        if (active == this) active = null;
        handler.removeCallbacks(watchdog);
        if (requestedInterval != 0) {
            try { locations.removeUpdates(listener); }
            catch (SecurityException revoked) { /* Ignore any queued fixes after stop. */ }
        }
        possibleDrive.clear();
    }

    static void connection(String tag, boolean connected) {
        if (tag == null || tag.isEmpty()) return;
        if (connected) connectedTags.add(tag);
        else connectedTags.remove(tag);
        if (active != null) active.refreshDrivingTag();
    }

    static void clearConnections() {
        connectedTags.clear();
        if (active != null) active.refreshDrivingTag();
    }

    void activity(String kind, long eventElapsed) {
        long now = SystemClock.elapsedRealtime();
        if (active != this || !ActivityPolicy.fresh(now, eventElapsed) || eventElapsed < started) return;
        int separator = kind.lastIndexOf('_');
        if (separator <= 0) return;
        AdaptiveTrackPolicy.Activity state = classification(kind.substring(0, separator));
        if (kind.endsWith("_enter")) {
            applyActivity(state, eventElapsed, false);
        } else if (kind.endsWith("_exit")) {
            if (state == AdaptiveTrackPolicy.Activity.VEHICLE) resetDrive();
            if (state == policy.currentActivity(now)) {
                applyActivity(AdaptiveTrackPolicy.Activity.UNKNOWN, eventElapsed, false);
            }
        }
    }

    void activitySample(String kind, int confidence, long eventElapsed) {
        long now = SystemClock.elapsedRealtime();
        if (active != this || confidence < 80 || eventElapsed < started
                || !ActivityPolicy.fresh(now, eventElapsed)) return;
        applyActivity(classification(kind), eventElapsed, true);
    }

    private static AdaptiveTrackPolicy.Activity classification(String kind) {
        switch (kind) {
            case "still":
                return AdaptiveTrackPolicy.Activity.STILL;
            case "vehicle":
                return AdaptiveTrackPolicy.Activity.VEHICLE;
            case "walk":
            case "foot":
            case "run":
            case "bike":
                return AdaptiveTrackPolicy.Activity.MOVING;
            default:
                return AdaptiveTrackPolicy.Activity.UNKNOWN;
        }
    }

    private void applyActivity(AdaptiveTrackPolicy.Activity state, long eventElapsed, boolean sampled) {
        policy.activity(state, eventElapsed, sampled);
        if (state!=AdaptiveTrackPolicy.Activity.VEHICLE) cancelRental();
        updateRequest();
    }

    private void refreshDrivingTag() {
        String tag = null;
        if (Diary.prefs(context).getBoolean(AUTO_END, true) && ActivityTransitions.allowed(context)
                && BluetoothDiagnostics.allowed(context)) {
            if (drivingTag != null && connectedTags.contains(drivingTag) && Vehicles.owns(context, drivingTag)) {
                return;
            }
            for (String connected : connectedTags) {
                if (Vehicles.owns(context, connected)) {
                    tag = connected;
                    break;
                }
            }
        }
        if (drivingTag != null || tag != null) resetDrive();
        drivingTag = tag;
        if (tag!=null) cancelRental();
    }

    private void resetDrive() {
        policy.resetDrive();
        possibleDrive.clear();
    }

    private void onFix(Location location) {
        if (active != this) return;
        long fixElapsed = location.getElapsedRealtimeNanos() / 1_000_000L;
        long now = SystemClock.elapsedRealtime();
        if (fixElapsed < started || fixElapsed <= lastFix || fixElapsed > now
                || now - fixElapsed > AdaptiveTrackPolicy.FIX_GRACE_MS) return;
        lastFix = fixElapsed;
        AdaptiveTrackPolicy.Fix fix = new AdaptiveTrackPolicy.Fix(fixElapsed, location.getLatitude(),
                location.getLongitude(), location.hasAccuracy() ? location.getAccuracy() : Float.NaN,
                location.hasSpeed() ? location.getSpeed() : Float.NaN,
                location.hasSpeedAccuracy() ? location.getSpeedAccuracyMetersPerSecond() : Float.NaN);

        refreshDrivingTag();
        policy.observe(fix, drivingTag != null);
        updateRequest();

        if (fix.coordinatesValid() && fix.accuracy > 0 && fix.accuracy <= 35) {
            callback.point(new Location(location));
            if (active != this) return;
        }

        if (drivingTag==null) {
            rentalFix(location,fix,now);
            if (active!=this) return;
        }
        long candidate = policy.drivingCandidate();
        if (candidate < 0) {
            possibleDrive.clear();
            return;
        }
        while (!possibleDrive.isEmpty()
                && possibleDrive.getFirst().getElapsedRealtimeNanos() / 1_000_000L < candidate) {
            possibleDrive.removeFirst();
        }
        possibleDrive.addLast(new Location(location));
        if (policy.drivingSince() >= 0) {
            List<Location> carPoints = Collections.unmodifiableList(new ArrayList<>(possibleDrive));
            resetDrive();
            callback.driving(carPoints.get(0).getTime(), carPoints,false);
        }
    }

    private boolean eligible(long now) {
        android.content.SharedPreferences prefs=Diary.prefs(context);
        return drivingTag==null && prefs.getBoolean(RENTAL,false)
            && !prefs.getString(KEEP,"").equals(prefs.getString(TrackStore.ID,null))
            && ActivityTransitions.allowed(context)
            && policy.currentActivity(now)==AdaptiveTrackPolicy.Activity.VEHICLE;
    }

    void cancelRental() {
        handler.removeCallbacks(stale);
        if (countdown.pending()) {
            countdown.update(0,-1,false);
            callback.cancelWarning();
        }
        rentalPoints.clear();
        rental.reset();
    }

    private void rentalFix(Location location,AdaptiveTrackPolicy.Fix fix,long now) {
        if (!eligible(now)) { cancelRental(); return; }
        rental.observe(fix,location.hasAltitude()?location.getAltitude():Double.NaN,
            location.hasVerticalAccuracy()?location.getVerticalAccuracyMeters():Float.NaN,true);
        long since=rental.since();
        if (since<0) { cancelRental(); return; }
        while (!rentalPoints.isEmpty() && rentalPoints.getFirst().getElapsedRealtimeNanos()/1000000L<since)
            rentalPoints.removeFirst();
        rentalPoints.addLast(new Location(location));
        if (rentalPoints.size()>300) { cancelRental(); return; }
        RentalCountdown.Step step=countdown.update(now,since,rental.likely());
        if (step==RentalCountdown.Step.CANCEL) {
            callback.cancelWarning();
            cancelRental();
            return;
        }
        if (step==RentalCountdown.Step.SHOW && !callback.warn()) {
            cancelRental();
            return;
        }
        if (!countdown.pending()) return;
        handler.removeCallbacks(stale);
        handler.postDelayed(stale,RentalCountdown.MAX_GAP_MS);
        if (step==RentalCountdown.Step.FINISH) {
            if (callback.visible()) confirmRental();
            else cancelRental();
        }
    }

    void confirmRental() {
        long now=SystemClock.elapsedRealtime();
        if (!countdown.pending() || !eligible(now) || rentalPoints.isEmpty()
                || now-lastFix>RentalCountdown.MAX_GAP_MS || !rental.likely()) {
            cancelRental();
            return;
        }
        List<Location> points=new ArrayList<>(rentalPoints);
        cancelRental();
        callback.driving(points.get(0).getTime(),points,true);
    }

    private void lostFix() {
        cancelRental();
        if (active != this) return;
        policy.lostFix();
        resetDrive();
        updateRequest();
    }

    private void updateRequest() {
        if (active != this) return;
        int interval = policy.interval();
        handler.removeCallbacks(watchdog);
        if (interval != requestedInterval && !request(interval)) return;
        // A Handler never wakes the device. It only catches missing fixes while it is awake.
        if (requestedInterval > AdaptiveTrackPolicy.FAST_SECONDS) {
            long due = lastFix + requestedInterval * 1_000L + AdaptiveTrackPolicy.FIX_GRACE_MS;
            if (requestedInterval == 120) due = Math.min(due, policy.activityExpiry());
            handler.postDelayed(watchdog, Math.max(1L, due - SystemClock.elapsedRealtime()));
        }
    }

    private boolean request(int seconds) {
        try {
            long intervalMillis = seconds * 1_000L;
            if (Build.VERSION.SDK_INT >= 31) {
                LocationRequest request = new LocationRequest.Builder(intervalMillis)
                    .setMinUpdateIntervalMillis(intervalMillis)
                    .setQuality(LocationRequest.QUALITY_HIGH_ACCURACY)
                    .build();
                locations.requestLocationUpdates(LocationManager.GPS_PROVIDER, request,
                        context.getMainExecutor(), listener);
            } else {
                locations.requestLocationUpdates(LocationManager.GPS_PROVIDER, intervalMillis, 0,
                        listener, Looper.getMainLooper());
            }
            requestedInterval = seconds;
            callback.intervalChanged(seconds);
            return true;
        } catch (IllegalArgumentException | SecurityException error) {
            Log.w(TAG, "GPS request unavailable", error);
            return false;
        }
    }
}
