package net.gerhards.rainer.lunch;

/** Recovery uses wall-clock deadlines because elapsed realtime resets on reboot. */
final class RecordingRecovery {
    private RecordingRecovery() {}

    static boolean shouldResume(long now, boolean backgroundAllowed, boolean paused,
            long manualEnd, long windowEnd, long trackEnd) {
        return backgroundAllowed && !paused
                && (manualEnd > now || windowEnd > now || trackEnd > now);
    }

    static String trackFinishReason(long now, long trackEnd, String requested) {
        return requested != null ? requested : trackEnd <= now ? "timeout" : null;
    }
}
