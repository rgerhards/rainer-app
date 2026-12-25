package net.gerhards.rainer.lunch;

/** Rate limit by detection time, even when notifications are delayed. */
final class SampleGate {
    private final long since;
    private long last=-1;

    SampleGate(long since) { this.since=since; }

    boolean accept(long detected,long now) {
        if (detected<since || detected>now || (last>=0 && detected-last<150_000L)) return false;
        last=detected;
        return true;
    }
}
