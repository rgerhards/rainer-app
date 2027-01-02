package net.gerhards.rainer.lunch;

/** Short-lived vehicle evidence. Independent of the optional faster departure cadence. */
final class DeepDrive {
    static final long LIMIT = 15 * 60_000L;
    private long activityUntil, bluetoothUntil, lastActivity = -1, lastBluetooth = -1;
    private String car;

    static boolean usable(long measured, long now, long requested, long due, float accuracy) {
        return measured>=requested && measured<=now && now-measured<=10_000 && measured>=due-2000
            && Float.isFinite(accuracy) && accuracy>0;
    }

    static long timeoutSlot(long due, long now, int seconds) {
        long period=seconds*1000L;
        return due+Math.max(0L,now-due)/period*period;
    }

    boolean activity(boolean enter, long when, long now) {
        if (when <= lastActivity || when > now || (enter && !ActivityPolicy.fresh(now,when))) return false;
        lastActivity = when;
        activityUntil = enter ? when + LIMIT : 0;
        return true;
    }

    boolean bluetooth(boolean connected, String tag, long when, long now) {
        if (when < lastBluetooth || when > now) return false;
        if (connected) {
            if (tag == null || !ActivityPolicy.fresh(now,when) || when == lastBluetooth) return false;
            car = tag;
            bluetoothUntil = when + LIMIT;
        } else {
            if (car == null || (tag != null && !tag.equals(car))) return false;
            car = null;
            bluetoothUntil = 0;
            // A Google exit can arrive minutes after parking.
            if (lastActivity <= when) {
                activityUntil = 0;
                lastActivity = when;
            }
        }
        lastBluetooth = when;
        return true;
    }

    long until(long now, boolean activityAllowed, java.util.function.Predicate<String> owns) {
        if (!activityAllowed) activityUntil = 0;
        if (car != null && !owns.test(car)) {
            car = null;
            bluetoothUntil = 0;
        }
        long end = Math.max(activityUntil, bluetoothUntil);
        return end > now ? end : 0;
    }

    void reset(long now) {
        car = null;
        activityUntil = bluetoothUntil = 0;
        lastActivity = lastBluetooth = now;
    }
}
