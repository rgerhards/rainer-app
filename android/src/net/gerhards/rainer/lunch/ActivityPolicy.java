package net.gerhards.rainer.lunch;

/** Elapsed time, including suspend. A delayed batch is evidence, not a series of GPS requests. */
final class ActivityPolicy {
    private final long since;
    private long latest = -1;
    private String previous;
    private long vehicleSince = -1;

    boolean driving(long now) { return fresh(now, vehicleSince); }

    ActivityPolicy(long since) { this.since = since; }

    boolean accept(String kind, long when, long now) {
        if (when < since || when < latest || when > now ||
                (when == latest && kind.equals(previous))) return false;
        latest = when;
        if ("vehicle_enter".equals(kind)) vehicleSince = when;
        else if ("vehicle_exit".equals(kind) || kind.endsWith("_enter")) vehicleSince = -1;
        previous = kind;
        return true;
    }

    static boolean moving(String kind) {
        return kind != null && kind.endsWith("_enter") && !kind.equals("still_enter");
    }

    static boolean fresh(long now, long when) {
        return when >= 0 && when <= now && now - when <= 120000L;
    }

    static String suppression(long now, long when, long lastStart, boolean enabled,
                              boolean busy, boolean wifi, boolean deep, boolean allowDeep) {
        if (!enabled) return "activity_off";
        if (!fresh(now,when)) return "activity_stale";
        if (wifi) return "activity_wifi";
        if (busy) return "activity_busy";
        if (deep && !allowDeep) return "activity_deep";
        if (lastStart != 0 && now - lastStart < 60000L) return "activity_recent";
        return null;
    }
}
