package net.gerhards.rainer.lunch;

/** A timeout alone cannot confirm a drive. Only fresh, matching GPS evidence advances it. */
final class RentalCountdown {
    enum Step { NONE, SHOW, CANCEL, FINISH }
    static final long DELAY_MS=60_000L;
    static final long MAX_GAP_MS=8_000L;
    private long since=-1, deadline, last;
    boolean pending() { return since>=0; }

    Step update(long now,long candidate,boolean likely) {
        if (pending() && (!likely || candidate!=since || now<last || now-last>MAX_GAP_MS)) {
            since=-1;
            return Step.CANCEL;
        }
        if (!likely || candidate<0) return Step.NONE;
        last=now;
        if (!pending()) {
            since=candidate;
            deadline=now+DELAY_MS;
            return Step.SHOW;
        }
        return now>=deadline ? Step.FINISH : Step.NONE;
    }
}
