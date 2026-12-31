package net.gerhards.rainer.lunch;

public final class RecordingRecoveryTest {
    public static void main(String[] args) {
        long now = 1_000_000L;
        long expired = now - 1L;
        long active = now + 60_000L;

        assert RecordingRecovery.shouldResume(now, true, false, active, 0, 0);
        assert RecordingRecovery.shouldResume(now, true, false, 0, active, 0);
        assert RecordingRecovery.shouldResume(now, true, false, 0, 0, active);
        assert !RecordingRecovery.shouldResume(now, true, false, 0, 0, 0);
        assert !RecordingRecovery.shouldResume(now, true, false, expired, now, expired);
        assert !RecordingRecovery.shouldResume(now, false, false, active, active, active);
        assert !RecordingRecovery.shouldResume(now, true, true, active, active, active);
        assert RecordingRecovery.shouldResume(now, true, false, active, active, active);

        assert RecordingRecovery.trackFinishReason(now, active, null) == null;
        assert "timeout".equals(RecordingRecovery.trackFinishReason(now, now, null));
        assert "timeout".equals(RecordingRecovery.trackFinishReason(now, expired, null));
        assert "manual".equals(RecordingRecovery.trackFinishReason(now, active, "manual"));
        assert "car".equals(RecordingRecovery.trackFinishReason(now, expired, "car"));
    }
}
