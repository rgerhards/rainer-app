package net.gerhards.rainer.lunch;

public final class RentalPolicyTest {
    private static final class Drive {
        final RentalPolicy policy = new RentalPolicy();
        long elapsed;
        double north, east;

        void observe(float speed, boolean eastbound, double altitude, float verticalAccuracy, boolean vehicle) {
            if (eastbound) east += speed * 2;
            else north += speed * 2;
            policy.observe(new AdaptiveTrackPolicy.Fix(elapsed, north / 111_195, east / 111_195,
                5f, speed, 0.3f), altitude, verticalAccuracy, vehicle);
            elapsed += 2_000;
        }

        void roadFix() {
            boolean slow = elapsed >= 36_000 && elapsed < 56_000 || elapsed >= 108_000 && elapsed < 128_000;
            boolean eastbound = elapsed >= 60_000 && elapsed < 100_000;
            observe(slow ? 7f : 13f, eastbound, 100, 4f, true);
        }

        void confirm() {
            while (elapsed < 180_000) {
                roadFix();
                assert !policy.likely() : "three minutes of evidence are required";
            }
            roadFix();
            assert policy.likely() : "sustained driving with turns and changes in speed";
            assert policy.since() == 0;
        }
    }

    private static void roadAndCountdown() {
        Drive drive = new Drive();
        drive.confirm();
        while (drive.elapsed <= 240_000) {
            drive.roadFix();
            assert drive.policy.likely();
            assert drive.policy.since() == 0 : "the countdown preserves the beginning of the drive";
        }
        drive.observe(13f, false, 100, 4f, false);
        assert !drive.policy.likely();
        assert drive.policy.since() == -1 : "vehicle activity disappeared";

        Drive gap = new Drive();
        gap.confirm();
        gap.elapsed += RentalPolicy.MAX_FIX_GAP_MS;
        long next = gap.elapsed;
        gap.roadFix();
        assert !gap.policy.likely();
        assert gap.policy.since() == next : "a gap starts a new evidence window";

        Drive uncertainty = new Drive();
        uncertainty.confirm();
        uncertainty.observe(13f, false, Double.NaN, Float.NaN, true);
        assert !uncertainty.policy.likely();
        assert uncertainty.policy.since() == -1 : "altitude evidence disappeared";
    }

    private static void ambiguousTrips() {
        Drive straight = new Drive();
        Drive constant = new Drive();
        Drive steep = new Drive();
        Drive slow = new Drive();
        Drive noActivity = new Drive();
        for (long time = 0; time <= 240_000; time += 2_000) {
            boolean eastbound = time >= 60_000 && time < 100_000;
            float speed = time >= 36_000 && time < 56_000 || time >= 108_000 && time < 128_000 ? 7f : 13f;
            straight.observe(speed, false, 100, 4f, true);
            constant.observe(13f, eastbound, 100, 4f, true);
            steep.observe(speed, eastbound, 100 + time / 650.0, 4f, true);
            slow.observe(Math.min(speed, 10f), eastbound, 100, 4f, true);
            noActivity.observe(speed, eastbound, 100, 4f, false);
            assert !straight.policy.likely() : "a straight route is ambiguous";
            assert !constant.policy.likely() : "turns alone are insufficient at constant speed";
            assert !steep.policy.likely() : "large elevation changes exclude a cable car-like ride";
            assert !slow.policy.likely() : "the lower bound of reliable speed must exceed 40 km/h";
            assert noActivity.policy.since() == -1 : "vehicle activity is required";
        }
    }

    private static void stopsAndUnreliableFixes() {
        Drive drive = new Drive();
        drive.confirm();
        stopBriefly(drive);
        assert drive.policy.likely() : "one brief stop can be a traffic light";
        for (int i = 0; i < 6; i++) drive.roadFix();
        stopBriefly(drive);
        assert !drive.policy.likely();
        assert drive.policy.since() == -1 : "repeated stops cancel the countdown";

        Drive inaccurate = new Drive();
        inaccurate.confirm();
        inaccurate.policy.observe(new AdaptiveTrackPolicy.Fix(inaccurate.elapsed, 0, 0, 20f, 13f, 0.3f),
            100, 4f, true);
        assert !inaccurate.policy.likely();
        assert inaccurate.policy.since() == -1 : "unreliable fixes cancel the countdown";
    }

    private static void stopBriefly(Drive drive) {
        for (int i = 0; i < 4; i++) drive.observe(0f, false, 100, 4f, true);
    }

    public static void main(String[] args) {
        roadAndCountdown();
        ambiguousTrips();
        stopsAndUnreliableFixes();
    }
}
