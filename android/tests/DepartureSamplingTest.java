package net.gerhards.rainer.lunch;

public final class DepartureSamplingTest {
    public static void main(String[] args) {
        DepartureSampling phase = new DepartureSampling();
        long start = 1_000_000L;

        assert phase.cadence(start, start - 60_000L, 150, 5, 60).seconds == 150;
        // Google recognition alone works for an unfamiliar vehicle.
        assert phase.activity(true, start, start + 10_000L);
        DepartureSampling.Cadence cadence = phase.cadence(start + 10_000L, start - 100_000L, 150, 5, 30);
        assert cadence.seconds == 30 && cadence.due == start;
        SampleSchedule attempt = SampleSchedule.due(SampleSchedule.Idle.LIGHT, start + 10_000L,
            cadence.due, cadence.seconds, false, false, false);
        assert attempt.delayMs == 10_000L && attempt.missed == 0;
        assert SampleSchedule.due(SampleSchedule.Idle.DEEP, start + 10_000L,
            cadence.due, cadence.seconds, false, false, false) == null;

        // A second source can confirm the trip without changing its lifetime.
        assert !phase.bluetooth(true, "owned", start + 20_000L, start + 20_000L);
        assert !phase.activity(true, start + 50_000L, start + 50_000L);
        cadence = phase.cadence(start + 240_000L, start + 240_000L, 150, 5, 60);
        assert cadence.seconds == 150 && cadence.due == start + 390_000L;
        assert !phase.bluetooth(false, "unknown", start + 300_000L, start + 300_000L);
        assert !phase.activity(true, start + 301_000L, start + 301_000L);
        assert phase.cadence(start + 302_000L, start + 270_000L, 150, 5, 30).seconds == 150;
        assert phase.activity(false, start + 305_000L, start + 305_000L);
        assert !phase.bluetooth(false, "owned", start + 310_000L, start + 310_000L);

        long next = start + 320_000L;
        assert phase.bluetooth(true, "owned", next, next);
        assert phase.cadence(next, next, 60, 5, 90).seconds == 60;
        assert phase.cadence(next, next, 150, 0, 30).seconds == 150;
        assert phase.cadence(next, next, 150, 5, 30).seconds == 30;
        assert phase.bluetooth(false, "owned", next + 1_000L, next + 1_000L);
        assert phase.cadence(next + 1_000L, next, 150, 5, 30).seconds == 150;

        assert phase.activity(true, next + 2_000L, next + 2_000L);
        assert !phase.bluetooth(true, "owned", next + 3_000L, next + 3_000L);
        assert phase.activity(false, next + 4_000L, next + 4_000L);
        assert phase.cadence(next + 4_000L, next, 150, 5, 30).seconds == 150;
        assert !phase.bluetooth(true, "owned", next + 4_000L, next + 4_000L);
        assert !phase.bluetooth(false, "owned", next + 4_000L, next + 4_000L);
        assert phase.activity(true, next + 4_000L, next + 4_000L);
        phase.permissions(false, tag -> true);
        assert !phase.triggered();
        phase.reset(next + 5_000L);
        assert !phase.activity(true, next + 4_000L, next + 5_000L);
        assert !phase.activity(true, next + 5_000L, next + 200_000L);

        long later = next + 201_000L;
        assert phase.activity(true, later, later);
        assert !phase.bluetooth(true, "owned", later, later);
        assert !phase.bluetoothLost(null);
        assert phase.cadence(later, later, 150, 5, 30).seconds == 30;
        assert phase.activity(false, later + 1_000L, later + 1_000L);
        assert phase.bluetooth(true, "owned", later + 2_000L, later + 2_000L);
        assert !phase.bluetoothLost("unknown");
        assert phase.bluetoothLost("owned");
        assert phase.bluetooth(true, "owned", later + 3_000L, later + 3_000L);
        assert phase.bluetoothLost(null);
    }
}
