package net.gerhards.rainer.lunch;

import java.util.concurrent.TimeUnit;

public class LiveSamplingTest {
    public static void main(String[] args) {
        long second = TimeUnit.SECONDS.toNanos(1);
        assert !LiveSampling.due(0, 100, 5, 5);
        assert !LiveSampling.due(299*second, 0, 5, 5);
        assert LiveSampling.due(300*second, 0, 5, 5);
        assert !LiveSampling.due(second, 4, 2, 2);
        assert !LiveSampling.due(second, 8, 12, 4);
        assert LiveSampling.due(second, 5, 2, 2);
        assert LiveSampling.due(10*second, 20, 5, 8); // A to B
        assert LiveSampling.due(10*second, 20, 8, 5); // B back to A
    }
}
