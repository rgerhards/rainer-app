package net.gerhards.rainer.lunch;

final class SyncTiming {
    static final long FIVE_MINUTES = 300_000L;

    static boolean due(long now, long last, long interval) {
        return last == 0 || last > now || now - last >= interval;
    }

    static boolean small(boolean enabled, long now, long lastAttempt, long lastFull) {
        return enabled && due(now,lastAttempt,FIVE_MINUTES) && due(now,lastFull,FIVE_MINUTES);
    }
}
