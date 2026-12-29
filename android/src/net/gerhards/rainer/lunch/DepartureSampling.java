package net.gerhards.rainer.lunch;

/** A bounded diary cadence for the beginning of a vehicle trip. Times include suspend. */
final class DepartureSampling {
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

    boolean activity(boolean enter, long when, long now) {
        if (when < resetAt) return false;
        if (!enter) {
            inVehicle = false;
            return when >= started && end();
        }
        if (inVehicle || !ActivityPolicy.fresh(now, when)) return false;
        inVehicle = true;
        return start(when);
    }

    boolean bluetooth(boolean connected, String tag, long when, long now) {
        if (tag == null || when < resetAt) return false;
        if (!connected) return bluetoothLost(tag);
        if (bluetooth != null || !ActivityPolicy.fresh(now, when)) return false;
        bluetooth = tag;
        return start(when);
    }

    boolean bluetoothLost(String tag) {
        // A null tag means the adapter or permission is unavailable.
        if (bluetooth == null || (tag != null && !tag.equals(bluetooth))) return false;
        bluetooth = null;
        return !inVehicle && end();
    }

    private boolean start(long when) {
        // Keep the first trigger even after its cadence expires. Another signal from
        // the same trip must not extend or restart it.
        if (started >= 0L) return false;
        started = when;
        return true;
    }

    private boolean end() {
        if (started < 0L) return false;
        started = -1L;
        return true;
    }

    void reset(long now) {
        end();
        resetAt = now;
        inVehicle = false;
        bluetooth = null;
    }

    boolean triggered() { return started >= 0L; }

    void permissions(boolean activityAllowed, java.util.function.Predicate<String> bluetoothAllowed) {
        if (!activityAllowed) inVehicle = false;
        if (bluetooth != null && !bluetoothAllowed.test(bluetooth)) bluetooth = null;
        if (!inVehicle && bluetooth == null) end();
    }

    Cadence cadence(long now, long lastSample, int regular, int minutes, int seconds) {
        if (started >= 0L && minutes > 0 && seconds > 0 && seconds < regular) {
            long end = started + minutes * 60_000L;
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
