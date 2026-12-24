package net.gerhards.rainer.lunch;

/** Elapsed time, including suspend. A delayed batch is evidence, not a series of GPS requests. */
final class ActivityPolicy {
    private final long since;
    private long latest = -1;
    private String previous;

    ActivityPolicy(long since) { this.since = since; }

    boolean accept(String kind, long when, long now) {
        if (when < since || when < latest || when > now ||
                (when == latest && kind.equals(previous))) return false;
        latest = when;
        previous = kind;
        return true;
    }

    static boolean moving(String kind) {
        return kind != null && kind.endsWith("_enter") && !kind.equals("still_enter");
    }

    static boolean fresh(long now, long when) {
        return when >= 0 && when <= now && now - when <= 120000L;
    }

    static boolean sample(long now, long lastStart, boolean busy, boolean wifi, boolean deep) {
        return !busy && !wifi && !deep && (lastStart == 0 || now - lastStart >= 60000L);
    }
}
