package net.gerhards.rainer.lunch;

public final class AdaptiveTrackPolicyTest {
    private static AdaptiveTrackPolicy.Fix fix(long elapsed, double metersNorth, float accuracy, float speed) {
        return new AdaptiveTrackPolicy.Fix(elapsed, metersNorth / 111_195, 0, accuracy, speed, 0.1f);
    }

    private static void stationaryAndMovement() {
        AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
        policy.activity(AdaptiveTrackPolicy.Activity.STILL, 0, false);
        for (long time = 0; time <= 300_000; time += policy.interval() * 1_000L) {
            policy.observe(fix(time, 0, 5, 0.05f), false);
            int expected = time >= 300_000 ? 120 : time >= 120_000 ? 30 : time >= 30_000 ? 10 : 2;
            assert policy.interval() == expected : "stationary interval at " + time;
        }
        policy.activity(AdaptiveTrackPolicy.Activity.MOVING, 301_000, false);
        assert policy.interval() == 2;
        policy.activity(AdaptiveTrackPolicy.Activity.STILL, 302_000, false);
        policy.observe(fix(302_000, 30, 5, 0.05f), false);
        assert policy.interval() == 2;
    }

    private static void uncertainty() {
        AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
        for (long time = 0; time <= 300_000; time += policy.interval() * 1_000L) {
            policy.observe(fix(time, 0, 5, 0), false);
        }
        assert policy.interval() == 30;
        policy.observe(fix(330_000, 20, 5, 0), false);
        assert policy.interval() == 2;
        for (long time = 332_000; time <= 400_000; time += 2_000) {
            policy.observe(fix(time, 20, 25, 0), false);
            assert policy.interval() == 2;
        }
        policy.lostFix();
        assert policy.interval() == 2;
    }

    private static void requiresAllDrivingEvidence() {
        for (boolean connected : new boolean[]{false, true}) {
            for (AdaptiveTrackPolicy.Activity state : AdaptiveTrackPolicy.Activity.values()) {
                AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
                policy.activity(state, 1_000, false);
                for (long time = 1_000; time <= 59_000; time += 2_000) {
                    policy.observe(fix(time, time / 200.0, 5, 6), connected);
                    assert policy.drivingSince() == -1;
                }
                policy.observe(fix(61_000, 305, 5, 6), connected);
                boolean confirmed = connected && state == AdaptiveTrackPolicy.Activity.VEHICLE;
                assert policy.drivingSince() == (confirmed ? 1_000 : -1);
            }
        }
        AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
        policy.activity(AdaptiveTrackPolicy.Activity.VEHICLE, 1_000, false);
        for (long time = 1_000; time <= 61_000; time += 2_000) {
            policy.observe(fix(time, 0, 5, 6), true);
        }
        assert policy.drivingSince() == -1 : "vehicle activity and GPS speed without displacement";
    }

    private static void gapsAndDelayedActivity() {
        AdaptiveTrackPolicy policy = new AdaptiveTrackPolicy();
        for (long time = 0; time <= 40_000; time += 2_000) {
            policy.observe(fix(time, time / 150.0, 5, 6), true);
        }
        policy.activity(AdaptiveTrackPolicy.Activity.VEHICLE, 41_000, true);
        assert policy.activityExpiry() == 86_000;
        for (long time = 42_000; time <= 60_000; time += 2_000) {
            policy.observe(fix(time, time / 150.0, 5, 6), true);
        }
        assert policy.drivingSince() == 0 : "cut back to first sustained driving fix";
        policy.resetDrive();
        policy.observe(fix(62_000, 415, 5, 6), true);
        policy.observe(fix(64_000, 426, 5, 0), true);
        assert policy.drivingCandidate() == -1;
        policy.observe(fix(66_000, 440, 5, 6), true);
        policy.observe(fix(76_000, 505, 5, 6), true);
        assert policy.drivingCandidate() == 76_000;
        policy.observe(fix(78_000, 520, 5, 6), false);
        assert policy.drivingCandidate() == -1;
    }

    public static void main(String[] args) {
        stationaryAndMovement();
        uncertainty();
        requiresAllDrivingEvidence();
        gapsAndDelayedActivity();
    }
}
