package net.gerhards.rainer.lunch;

/** Conservative car evidence when activity recognition cannot identify the type of vehicle. */
final class RentalPolicy {
    static final long MAX_FIX_GAP_MS = AdaptiveTrackPolicy.FAST_SECONDS * 1_000L
        + AdaptiveTrackPolicy.FIX_GRACE_MS;
    private static final long MIN_EVIDENCE_MS = 180_000L;
    private static final long MAX_UNCONFIRMED_MS = 360_000L;
    private static final double MIN_DISPLACEMENT_METERS = 1_500;
    private static final float FAST_SPEED = 40f / 3.6f;
    private static final float SLOW_SPEED = 32f / 3.6f;
    private static final float MAX_SPEED_ACCURACY = 1.5f;
    private static final float MAX_HEIGHT_ACCURACY = 12f;
    private static final double COURSE_LEG_METERS = 75;
    private static final double TURN_RADIANS = Math.toRadians(38);

    private static final class Sample {
        final AdaptiveTrackPolicy.Fix fix;
        final double altitude, altitudeAccuracy;

        Sample(AdaptiveTrackPolicy.Fix fix, double altitude, float altitudeAccuracy) {
            this.fix = fix;
            this.altitude = altitude;
            this.altitudeAccuracy = altitudeAccuracy;
        }

        double lowerSpeed() { return fix.speed - fix.speedAccuracy; }
        double upperSpeed() { return fix.speed + fix.speedAccuracy; }
        double lowerAltitude() { return altitude - altitudeAccuracy; }
        double upperAltitude() { return altitude + altitudeAccuracy; }
        boolean stopped() { return upperSpeed() <= 1.5; }
        boolean slowlyMoving() { return lowerSpeed() >= 2 && upperSpeed() <= SLOW_SPEED; }
    }

    private Sample first, previous, courseAnchor;
    private double lastCourse, highestLowerAltitude, lowestUpperAltitude;
    private long fastMs, slowMs, stoppedMs;
    private int stops;
    private boolean leftTurn, rightTurn, likely;

    boolean likely() { return likely; }
    long since() { return first == null ? -1 : first.fix.elapsed; }

    void reset() {
        first = previous = courseAnchor = null;
        lastCourse = Double.NaN;
        fastMs = slowMs = stoppedMs = 0;
        stops = 0;
        leftTurn = rightTurn = likely = false;
    }

    void observe(AdaptiveTrackPolicy.Fix fix, double altitude, float verticalAccuracy, boolean vehicle) {
        if (previous != null && fix.elapsed <= previous.fix.elapsed) return;
        if (!vehicle || !fix.reliable() || !fix.hasSpeed() || !fix.hasSpeedAccuracy()
                || fix.speedAccuracy > MAX_SPEED_ACCURACY || fix.speed + fix.speedAccuracy > 43
                || !Double.isFinite(altitude) || !(verticalAccuracy > 0 && verticalAccuracy <= MAX_HEIGHT_ACCURACY)) {
            reset();
            return;
        }
        Sample sample = new Sample(fix, altitude, verticalAccuracy);
        if (previous == null || fix.elapsed - previous.fix.elapsed > MAX_FIX_GAP_MS
                || (!likely && fix.elapsed - first.fix.elapsed > MAX_UNCONFIRMED_MS)) {
            start(sample);
            return;
        }

        long interval = fix.elapsed - previous.fix.elapsed;
        double distance = previous.fix.distanceTo(fix);
        double maxDistance = (Math.max(previous.upperSpeed(), sample.upperSpeed()) + 6) * interval / 1_000.0
            + previous.fix.accuracy + fix.accuracy;
        if (distance > maxDistance) {
            reset();
            return;
        }
        observeSpeed(sample, interval);
        highestLowerAltitude = Math.max(highestLowerAltitude, sample.lowerAltitude());
        lowestUpperAltitude = Math.min(lowestUpperAltitude, sample.upperAltitude());
        if (stops >= 2 || stoppedMs >= 24_000L || highestLowerAltitude - lowestUpperAltitude > 95
                || !observeCourse(sample)) {
            reset();
            return;
        }
        previous = sample;

        // Keep the accepted start fixed during the additional confirmation countdown.
        if (!likely && fix.elapsed - first.fix.elapsed >= MIN_EVIDENCE_MS
                && first.fix.distanceTo(fix) - first.fix.accuracy - fix.accuracy >= MIN_DISPLACEMENT_METERS
                && leftTurn && rightTurn && fastMs >= 20_000L && slowMs >= 8_000L) {
            likely = true;
        }
    }

    private void start(Sample sample) {
        reset();
        if (sample.lowerSpeed() < 2) return;
        first = previous = courseAnchor = sample;
        highestLowerAltitude = sample.lowerAltitude();
        lowestUpperAltitude = sample.upperAltitude();
    }

    private void observeSpeed(Sample sample, long interval) {
        if (previous.lowerSpeed() > FAST_SPEED && sample.lowerSpeed() > FAST_SPEED) fastMs += interval;
        if (previous.slowlyMoving() && sample.slowlyMoving()) slowMs += interval;
        if (!sample.stopped()) {
            stoppedMs = 0;
        } else if (previous.stopped()) {
            if (stoppedMs < 6_000L && stoppedMs + interval >= 6_000L) stops++;
            stoppedMs += interval;
        }
    }

    private boolean observeCourse(Sample sample) {
        double distance = courseAnchor.fix.distanceTo(sample.fix);
        if (distance < COURSE_LEG_METERS) return true;
        double heightChange = Math.max(sample.lowerAltitude() - courseAnchor.upperAltitude(),
            courseAnchor.lowerAltitude() - sample.upperAltitude());
        if (heightChange > 0.18 * distance) return false;

        double course = bearing(courseAnchor.fix, sample.fix);
        double difference = course - lastCourse;
        double turn = Math.atan2(Math.sin(difference), Math.cos(difference));
        leftTurn |= turn <= -TURN_RADIANS;
        rightTurn |= turn >= TURN_RADIANS;
        lastCourse = course;
        courseAnchor = sample;
        return true;
    }

    private static double bearing(AdaptiveTrackPolicy.Fix from, AdaptiveTrackPolicy.Fix to) {
        double latitudeFrom = Math.toRadians(from.lat);
        double latitudeTo = Math.toRadians(to.lat);
        double longitudeDelta = Math.toRadians(to.lon - from.lon);
        return Math.atan2(Math.sin(longitudeDelta) * Math.cos(latitudeTo),
            Math.cos(latitudeFrom) * Math.sin(latitudeTo)
                - Math.sin(latitudeFrom) * Math.cos(latitudeTo) * Math.cos(longitudeDelta));
    }
}
