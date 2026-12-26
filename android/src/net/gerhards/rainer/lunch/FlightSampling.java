package net.gerhards.rainer.lunch;

/** Detection and elapsed-time scheduling for the periodic location diary. */
final class FlightSampling {
    static final int INTERVAL_SECONDS = 1200;
    static final int ACCURACY_METERS = 200;
    private static final long INTERVAL_MS = INTERVAL_SECONDS * 1000L;
    private static final long RETRY_MS = 120_000L;
    private static final int RETRIES = 2;
    private static final long MIN_EVIDENCE_MS = 30_000L;
    private static final long MAX_EVIDENCE_MS = 30 * 60_000L;
    private static final double MIN_SPEED_M_S = 400 / 3.6;
    private static final double MAX_SPEED_M_S = 1250 / 3.6;
    private static final double LANDING_SPEED_M_S = 180 / 3.6;

    private boolean flying;
    private long lastAccepted = -1;
    private double lastAccuracy;
    private long retryAt;
    private int failures;

    boolean flying() { return flying; }

    long nextDue() { return retryAt != 0 ? retryAt : lastAccepted + INTERVAL_MS; }

    boolean accept(long elapsed, double accuracy, double distance, double speedUpperBound) {
        if (!(accuracy > 0 && accuracy <= ACCURACY_METERS) || elapsed <= lastAccepted) return false;
        long gap = elapsed - lastAccepted;
        boolean comparable = lastAccepted >= 0 && gap >= MIN_EVIDENCE_MS
                && gap <= (flying ? MAX_EVIDENCE_MS : INTERVAL_MS) && Double.isFinite(distance) && distance >= 0;
        double seconds = gap / 1000.0;
        double uncertainty = lastAccuracy + accuracy;
        if (flying) {
            if (speedUpperBound < LANDING_SPEED_M_S
                    || (comparable && (distance + uncertainty) / seconds < LANDING_SPEED_M_S)) {
                flying = false;
            }
        } else if (comparable && (distance - uncertainty) / seconds >= MIN_SPEED_M_S
                && (distance + uncertainty) / seconds <= MAX_SPEED_M_S
                && !(speedUpperBound < LANDING_SPEED_M_S)) {
            flying = true;
        }
        lastAccepted = elapsed;
        lastAccuracy = accuracy;
        retryAt = 0;
        failures = 0;
        return true;
    }

    void missed(long now) {
        if (!flying) return;
        if (++failures > RETRIES || now - lastAccepted > MAX_EVIDENCE_MS) {
            reset();
        } else {
            retryAt = now + RETRY_MS;
        }
    }

    void expire(long now) {
        if (flying && now - lastAccepted > MAX_EVIDENCE_MS) reset();
    }

    void reset() {
        flying = false;
        lastAccepted = -1;
        lastAccuracy = 0;
        retryAt = 0;
        failures = 0;
    }
}
