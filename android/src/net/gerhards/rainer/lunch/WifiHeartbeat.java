package net.gerhards.rainer.lunch;

final class WifiHeartbeat {
    static final long INTERVAL_MS = 60 * 60 * 1000L;
    private long checkedAt;

    void start(long elapsed) {
        checkedAt = elapsed;
    }

    boolean checkDue(long elapsed) {
        if (elapsed - checkedAt < INTERVAL_MS) return false;
        checkedAt = elapsed;
        return true;
    }

    static boolean advances(long now, long confirmed) {
        return confirmed > 0 && now - confirmed >= INTERVAL_MS;
    }
}
