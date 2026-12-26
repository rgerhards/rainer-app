package net.gerhards.rainer.lunch;

import java.util.concurrent.TimeUnit;

final class LiveSampling {
    // Compare only with the immediately preceding saved fix. Revisiting a
    // place is meaningful, even when its coordinates match an older visit.
    static boolean due(long elapsedNanos, float distance, float previousAccuracy, float accuracy) {
        if (elapsedNanos <= 0) return false;
        if (elapsedNanos >= TimeUnit.MINUTES.toNanos(5)) return true;
        float threshold = Math.max(5f, Math.max(accuracy, Math.min(30f, previousAccuracy)));
        return distance >= threshold;
    }
}
