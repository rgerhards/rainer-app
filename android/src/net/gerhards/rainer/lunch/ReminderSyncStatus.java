package net.gerhards.rainer.lunch;

final class ReminderSyncStatus {
    // The existing job runs hourly, with one additional interval for Android scheduling delays.
    static final long MAX_AGE_SECONDS = 2 * 60 * 60;

    enum State {
        MISSING("Aufgaben und Hinweise warten auf den ersten Abgleich"),
        UNKNOWN("Letzter Abgleich von Aufgaben und Hinweisen unbekannt"),
        FAILED("Abgleich von Aufgaben und Hinweisen fehlgeschlagen"),
        STALE("Aufgaben und Hinweise sind möglicherweise veraltet"),
        CURRENT("Aufgaben und Hinweise sind abgeglichen");

        final String label;

        State(String label) { this.label = label; }

        boolean warnAt(int localHour) {
            return this != CURRENT && localHour >= 7 && localHour < 22;
        }

        boolean warnNow() {
            return warnAt(java.time.LocalTime.now().getHour());
        }
    }

    static State state(long now, boolean cached, long lastSuccess, boolean failed) {
        if (failed) return State.FAILED;
        if (!cached) return State.MISSING;
        if (lastSuccess <= 0) return State.UNKNOWN;
        if (SyncTiming.due(now,lastSuccess,MAX_AGE_SECONDS)) return State.STALE;
        return State.CURRENT;
    }
}
