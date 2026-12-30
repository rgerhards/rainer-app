package net.gerhards.rainer.lunch;

/** A bounded diary cadence for the beginning of a vehicle trip. Times include suspend. */
final class DepartureSampling {
    // At traffic lights, Google can report a short walk followed by a longer stop.
    private static final long EXIT_GRACE_MS = 4 * 60_000L;
    private static final long WALK_CONFIRM_MS = 60_000L;
    private static final long BLUETOOTH_EXIT_MS = 60_000L;

    static final class Cadence {
        final int seconds;
        final long due;

        Cadence(int seconds, long due) {
            this.seconds = seconds;
            this.due = due;
        }
    }

    private long started = -1L;
    private long resetAt;
    private boolean inVehicle;
    private String bluetooth;
    private long bluetoothLostAt = -1L;
    private long exitAt = -1L;
    private long walkAt = -1L;
    private long lastStopAttempt = -1L;

    boolean stopDue(long when, long now, long fixAge) {
        settle(now);
        if (!inVehicle || started < 0 || when < started || now < when || now - when > 30_000L
                || fixAge < 30_000L || (lastStopAttempt >= 0 && now - lastStopAttempt < 90_000L)) return false;
        lastStopAttempt = now;
        return true;
    }

    boolean activity(boolean enter, long when, long now) {
        if (when < resetAt) return false;
        settle(when);
        if (!enter) {
            if (started < 0L || when < started || exitAt >= 0L) return false;
            if (bluetoothLostAt >= 0L && Math.abs(when - bluetoothLostAt) <= BLUETOOTH_EXIT_MS) return end();
            exitAt = when;
            return true;
        }
        if (!ActivityPolicy.fresh(now, when) || (exitAt >= 0L && when < exitAt)) return false;
        boolean recovered = exitAt >= 0L;
        clearExit();
        inVehicle = true;
        return start(when) || recovered;
    }

    boolean motion(String kind, long when) {
        boolean wasPending = exitAt >= 0L;
        settle(when);
        if (started < 0L || when < started) return wasPending && started < 0L;
        long deadline = exitDeadline();
        if ("walk_enter".equals(kind) && walkAt < 0L) walkAt = when;
        if ("walk_exit".equals(kind) || "still_enter".equals(kind)) walkAt = -1L;
        if (exitAt >= 0L && ("bike_enter".equals(kind) || "run_enter".equals(kind))) return end();
        return deadline != exitDeadline();
    }

    boolean bluetooth(boolean connected, String tag, long when, long now) {
        if (tag == null || when < resetAt) return false;
        settle(when);
        if (!connected) return bluetoothLost(tag, when);
        if (bluetooth != null || !ActivityPolicy.fresh(now, when)) return false;
        bluetooth = tag;
        bluetoothLostAt = -1L;
        return start(when);
    }

    boolean bluetoothLost(String tag, long when) {
        // A null tag means the adapter or permission is unavailable.
        if (bluetooth == null || (tag != null && !tag.equals(bluetooth))) return false;
        bluetooth = null;
        bluetoothLostAt = when;
        return (!inVehicle || exitAt >= 0L) && end();
    }

    private boolean start(long when) {
        // Keep the first trigger even after its cadence expires. Another signal from
        // the same trip must not extend or restart it.
        if (started >= 0L) return false;
        started = when;
        bluetoothLostAt = -1L;
        clearExit();
        return true;
    }

    private boolean end() {
        if (started < 0L) return false;
        started = -1L;
        inVehicle = false;
        clearExit();
        return true;
    }

    private void clearExit() {
        exitAt = -1L;
        walkAt = -1L;
    }

    private long exitDeadline() {
        if (exitAt < 0L) return Long.MAX_VALUE;
        return walkAt < 0L ? exitAt + EXIT_GRACE_MS
            : Math.min(exitAt + EXIT_GRACE_MS, Math.max(exitAt, walkAt) + WALK_CONFIRM_MS);
    }

    private void settle(long time) {
        if (time >= exitDeadline()) end();
    }

    void reset(long now) {
        end();
        resetAt = now;
        inVehicle = false;
        bluetooth = null;
        bluetoothLostAt = -1L;
    }

    boolean triggered() { return started >= 0L; }
    boolean startedAt(long when) { return started == when; }

    void permissions(boolean activityAllowed, java.util.function.Predicate<String> bluetoothAllowed) {
        if (!activityAllowed) {
            inVehicle = false;
            clearExit();
        }
        if (bluetooth != null && !bluetoothAllowed.test(bluetooth)) bluetooth = null;
        if (!inVehicle && bluetooth == null) end();
    }

    Cadence cadence(long now, long lastSample, int regular, int minutes, int seconds) {
        settle(now);
        if (started >= 0L && minutes > 0 && seconds > 0 && seconds < regular) {
            long end = Math.min(started + minutes * 60_000L, exitDeadline());
            // A shorter interval cannot manufacture missed slots before the trip.
            long due = lastSample == 0L ? 0L : Math.max(started, due(lastSample, seconds));
            if (now < end && due < end) return new Cadence(seconds, due);
        }
        // An expired phase is not a reason to wake the device.
        return regular(lastSample, regular);
    }

    static Cadence regular(long lastSample, int interval) {
        return new Cadence(interval, due(lastSample, interval));
    }

    private static long due(long lastSample, int interval) {
        return lastSample == 0L ? 0L : lastSample + interval * 1000L;
    }
}
