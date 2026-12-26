package net.gerhards.rainer.lunch;

public class QuietEvidenceTest {
    private static final long SECOND_NS = 1_000_000_000L;

    public static void main(String[] args) {
        fixes();
        bursts();
    }

    private static void fixes() {
        QuietEvidence evidence = new QuietEvidence();
        assert !evidence.candidate(0, Float.NaN, 5, Float.NaN);
        assert !evidence.candidate(60_000, 2, 8, 0);
        assert evidence.candidate(120_000, 1, 6, 0.1f);
        assert !evidence.candidate(180_000, 11, 6, 0.1f);
        assert !evidence.candidate(240_000, 0, 5, 1);
        assert !evidence.candidate(360_000, 2, 6, Float.NaN);
        assert !evidence.candidate(480_000, 0, 25, 0);
        assert !evidence.candidate(600_000, 1, 6, 0);
        assert !evidence.candidate(1_321_000, 1, 8, 0);
        assert evidence.candidate(1_921_000, 2, 9, Float.NaN);
        evidence.reset();
        assert !evidence.candidate(2_071_000, 1, 5, 0);
    }

    private static void bursts() {
        QuietEvidence.Burst still = new QuietEvidence.Burst();
        QuietEvidence.Burst moving = new QuietEvidence.Burst();
        QuietEvidence.Burst shortStream = new QuietEvidence.Burst();
        QuietEvidence.Burst gap = new QuietEvidence.Burst();
        for (int i = 0; i < 30; i++) {
            long time = i * (SECOND_NS / 10);
            still.add(time, (i % 3) * 0.01f, 0, 9.81f);
            moving.add(time, i == 16 ? 0.4f : 0f, 0, 9.81f);
            if (i < 23) shortStream.add(time, 0, 0, 9.81f);
            if (i < 5 || i > 8) gap.add(time, 0, 0, 9.81f);
        }
        assert still.quiet();
        assert !moving.quiet();
        assert !shortStream.quiet();
        assert !gap.quiet();
    }
}
