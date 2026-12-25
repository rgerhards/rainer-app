package net.gerhards.rainer.lunch;

/** Monotonic GPS and activity evidence for the fine-grained track recorder. */
final class AdaptiveTrackPolicy {
    static final int FAST_SECONDS = 2;
    static final long FIX_GRACE_MS = 6_000L;
    private static final long ACTIVITY_SAMPLE_MS = 45_000L;
    private static final long DRIVE_MS = 60_000L;
    private static final float DRIVE_METERS = 150f;
    private static final float MAX_ACCURACY_METERS = 15f;

    enum Activity { UNKNOWN, STILL, MOVING, VEHICLE }

    static final class Fix {
        final long elapsed;
        final double lat, lon;
        final float accuracy, speed, speedAccuracy;

        Fix(long elapsed, double lat, double lon, float accuracy, float speed, float speedAccuracy) {
            this.elapsed = elapsed;
            this.lat = lat;
            this.lon = lon;
            this.accuracy = accuracy;
            this.speed = speed;
            this.speedAccuracy = speedAccuracy;
        }

        boolean coordinatesValid() {
            return Double.isFinite(lat) && Double.isFinite(lon)
                && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
        }

        boolean reliable() {
            return coordinatesValid() && accuracy > 0 && accuracy <= MAX_ACCURACY_METERS;
        }

        boolean hasSpeed() {
            return Float.isFinite(speed) && speed >= 0;
        }

        boolean hasSpeedAccuracy() {
            return Float.isFinite(speedAccuracy) && speedAccuracy >= 0;
        }

        double distanceTo(Fix other) {
            double latitudeDelta = Math.toRadians(other.lat - lat);
            double longitudeDelta = Math.toRadians(other.lon - lon);
            double latTerm = Math.sin(latitudeDelta / 2);
            double lonTerm = Math.sin(longitudeDelta / 2);
            double h = latTerm * latTerm + Math.cos(Math.toRadians(lat))
                * Math.cos(Math.toRadians(other.lat)) * lonTerm * lonTerm;
            return 12_742_000 * Math.asin(Math.sqrt(Math.min(1, h)));
        }
    }

    private Fix stationary, firstDriving, previousDriving;
    private long lastFix = -1;
    private long lastActivity = -1;
    private Activity activity = Activity.UNKNOWN;
    private boolean sampledActivity;
    private int interval = FAST_SECONDS;
    private long drivingSince = -1;

    int interval() { return interval; }

    long drivingCandidate() {
        return firstDriving == null ? -1 : firstDriving.elapsed;
    }

    long drivingSince() { return drivingSince; }

    void activity(Activity observed, long elapsed, boolean sampled) {
        if (elapsed < lastActivity || (sampled && elapsed == lastActivity && !sampledActivity)) return;
        activity = observed;
        lastActivity = elapsed;
        sampledActivity = sampled;
        if (observed != Activity.STILL) resetStationary();
        if (observed != Activity.VEHICLE && observed != Activity.UNKNOWN) resetDrive();
    }

    Activity currentActivity(long elapsed) {
        if (sampledActivity && elapsed - lastActivity > ACTIVITY_SAMPLE_MS) return Activity.UNKNOWN;
        return activity;
    }

    long activityExpiry() {
        return sampledActivity ? lastActivity + ACTIVITY_SAMPLE_MS : Long.MAX_VALUE;
    }

    void lostFix() {
        resetStationary();
        resetDrive();
        lastFix = -1;
    }

    private void resetStationary() {
        stationary = null;
        interval = FAST_SECONDS;
    }

    void resetDrive() {
        firstDriving = previousDriving = null;
        drivingSince = -1;
    }

    void observe(Fix fix, boolean ownVehicleConnected) {
        if (fix.elapsed <= lastFix) return;
        if (lastFix >= 0 && fix.elapsed - lastFix > interval * 1_000L + FIX_GRACE_MS) lostFix();
        lastFix = fix.elapsed;
        Activity state = currentActivity(fix.elapsed);
        evaluateStationary(fix, state);
        evaluateDrive(fix, state, ownVehicleConnected);
    }

    private void evaluateStationary(Fix fix, Activity state) {
        boolean stoppedSpeed = fix.hasSpeed() && fix.speed <= 0.4f
                && (!fix.hasSpeedAccuracy() || fix.speed + fix.speedAccuracy <= 0.8f);
        if (!fix.reliable() || !stoppedSpeed || state == Activity.MOVING || state == Activity.VEHICLE) {
            resetStationary();
            return;
        }

        if (stationary == null || stationary.distanceTo(fix) > 10) {
            stationary = fix;
            interval = FAST_SECONDS;
            return;
        }
        long stillFor = fix.elapsed - stationary.elapsed;
        if (stillFor >= 300_000L && state == Activity.STILL) interval = 120;
        else if (stillFor >= 120_000L) interval = 30;
        else if (stillFor >= 30_000L) interval = 10;
    }

    private void evaluateDrive(Fix fix, Activity state, boolean connected) {
        if (!connected || !fix.reliable() || state == Activity.STILL || state == Activity.MOVING
                || !fix.hasSpeed() || fix.speed - (fix.hasSpeedAccuracy() ? fix.speedAccuracy : 0) < 4f) {
            resetDrive();
            return;
        }

        if (previousDriving == null || fix.elapsed - previousDriving.elapsed > FAST_SECONDS * 1_000L + FIX_GRACE_MS
                || previousDriving.distanceTo(fix) > 80 * (fix.elapsed - previousDriving.elapsed) / 1_000.0
                        + previousDriving.accuracy + fix.accuracy) {
            firstDriving = fix;
        }
        previousDriving = fix;
        if (state == Activity.VEHICLE && fix.elapsed - firstDriving.elapsed >= DRIVE_MS
                && firstDriving.distanceTo(fix) - firstDriving.accuracy - fix.accuracy >= DRIVE_METERS) {
            drivingSince = firstDriving.elapsed;
        } else if (fix.elapsed - firstDriving.elapsed >= DRIVE_MS + FIX_GRACE_MS) {
            // Keep the unconfirmed tail bounded if vehicle activity is missing.
            firstDriving = fix;
        }
    }
}
