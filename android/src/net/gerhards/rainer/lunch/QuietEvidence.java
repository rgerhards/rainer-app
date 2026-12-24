package net.gerhards.rainer.lunch;

/** Conservative evidence of stillness before arming the Significant Motion sensor. */
final class QuietEvidence {
    private static final long MIN_STILL_MS = 120_000L;
    // The longest configured interval is ten minutes. Allow for fix latency.
    private static final long MAX_FIX_GAP_MS = 720_000L;
    private static final float MAX_ACCURACY_M = 20f;
    private static final float MAX_DISPLACEMENT_M = 12f;
    private static final float MAX_SPEED_MPS = 0.5f;

    private long first = -1;
    private long previous = -1;
    private float travelled;

    void reset() {
        first = -1;
        previous = -1;
        travelled = 0f;
    }

    boolean candidate(long elapsedMs, float distanceFromPreviousMeters,
            float accuracyMeters, float speedMetersPerSecond) {
        if (elapsedMs < 0 || !Float.isFinite(accuracyMeters) || accuracyMeters < 0
                || accuracyMeters > MAX_ACCURACY_M
                || (!Float.isNaN(speedMetersPerSecond)
                    && (speedMetersPerSecond < 0 || speedMetersPerSecond > MAX_SPEED_MPS))) {
            reset();
            return false;
        }
        if (previous < 0 || elapsedMs <= previous || elapsedMs - previous > MAX_FIX_GAP_MS
                || !Float.isFinite(distanceFromPreviousMeters) || distanceFromPreviousMeters < 0
                || travelled + distanceFromPreviousMeters > MAX_DISPLACEMENT_M) {
            first = elapsedMs;
            travelled = 0f;
        } else {
            travelled += distanceFromPreviousMeters;
        }
        previous = elapsedMs;
        return elapsedMs - first >= MIN_STILL_MS;
    }

    static final class Burst {
        private static final float MAX_CHANGE_MPS2 = 0.3f;
        private static final long MIN_SPAN_NS = 2_500_000_000L;
        private static final long MAX_GAP_NS = 350_000_000L;
        private static final int MIN_SAMPLES = 20;

        private int samples;
        private long firstTime, lastTime;
        private float firstX, firstY, firstZ;
        private boolean invalid;

        void add(long timestampNs, float x, float y, float z) {
            if (invalid) return;
            float normSquared = x*x + y*y + z*z;
            if (!(normSquared >= 8f*8f && normSquared <= 12f*12f)) {
                invalid = true;
                return;
            }
            if (samples == 0) {
                firstTime = timestampNs;
                firstX = x;
                firstY = y;
                firstZ = z;
            } else {
                float dx = x - firstX;
                float dy = y - firstY;
                float dz = z - firstZ;
                if (timestampNs <= lastTime || timestampNs - lastTime > MAX_GAP_NS
                        || dx*dx + dy*dy + dz*dz > MAX_CHANGE_MPS2*MAX_CHANGE_MPS2) {
                    invalid = true;
                    return;
                }
            }
            lastTime = timestampNs;
            samples++;
        }

        boolean quiet() {
            return !invalid && samples >= MIN_SAMPLES && lastTime - firstTime >= MIN_SPAN_NS;
        }
    }
}
