package net.gerhards.rainer.lunch;

/** Main-thread policy. A missing SSID is not evidence of a different network. */
final class WifiGrace {
    static final long WINDOW_MS = 15_000;
    enum Action { START, WAIT, REJOIN, SWITCH, EXPIRE, VEHICLE }
    private long deadline = -1;
    boolean pending() { return deadline >= 0; }
    void clear() { deadline = -1; }

    Action update(long now, String confirmed, String observed, boolean driving) {
        if (observed != null && !confirmed.equals(observed)) return finish(Action.SWITCH);
        if (pending() && now >= deadline) return finish(Action.EXPIRE);
        if (confirmed.equals(observed)) return finish(Action.REJOIN);
        if (driving) return finish(Action.VEHICLE);
        if (pending()) return Action.WAIT;
        deadline = now + WINDOW_MS;
        return Action.START;
    }

    private Action finish(Action action) {
        clear();
        return action;
    }
}
