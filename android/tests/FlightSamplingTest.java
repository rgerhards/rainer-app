package net.gerhards.rainer.lunch;

public final class FlightSamplingTest {
    private static final long MINUTE = 60_000L;
    private static final double UNKNOWN = Double.POSITIVE_INFINITY;

    public static void main(String[] args) {
        detectsTwoTimelyPlausibleFixes();
        anchorsAttemptsToTheLastAcceptedFix();
        keepsSparseScheduleAfterBoundedRetries();
        returnsToGroundWhenLandingIsObserved();
    }

    private static FlightSampling detected() {
        FlightSampling flight = new FlightSampling();
        assert flight.accept(MINUTE, 20, Double.NaN, UNKNOWN);
        assert !flight.flying();
        assert flight.accept(3 * MINUTE, 20, 25_000, UNKNOWN);
        assert flight.flying();
        return flight;
    }

    private static void detectsTwoTimelyPlausibleFixes() {
        detected();
        for (long second : new long[]{MINUTE, MINUTE + 1000, 25 * MINUTE}) {
            FlightSampling flight = new FlightSampling();
            flight.accept(MINUTE, 20, Double.NaN, UNKNOWN);
            flight.accept(second, 20, 25_000, UNKNOWN);
            assert !flight.flying();
        }
        for (double distance : new double[]{5_000, 100_000}) {
            FlightSampling flight = new FlightSampling();
            flight.accept(MINUTE, 20, Double.NaN, UNKNOWN);
            flight.accept(3 * MINUTE, 20, distance, UNKNOWN);
            assert !flight.flying();
        }
    }

    private static void anchorsAttemptsToTheLastAcceptedFix() {
        FlightSampling flight = detected();
        assert FlightSampling.ACCURACY_METERS == 200;
        assert FlightSampling.INTERVAL_SECONDS == 1200;
        assert flight.nextDue() == 23 * MINUTE;

        assert !flight.accept(23 * MINUTE + 20_000, 220, 245_000, UNKNOWN);
        flight.missed(23 * MINUTE + 40_000);
        assert flight.flying();
        assert flight.nextDue() == 25 * MINUTE + 40_000;

        long accepted = flight.nextDue() + 10_000;
        assert flight.accept(accepted, 200, 264_000, UNKNOWN);
        assert flight.flying();
        assert flight.nextDue() == accepted + 20 * MINUTE;
    }

    private static void keepsSparseScheduleAfterBoundedRetries() {
        FlightSampling flight = detected();
        flight.missed(23 * MINUTE);
        assert flight.nextDue() == 25 * MINUTE;
        flight.missed(25 * MINUTE);
        assert flight.nextDue() == 27 * MINUTE;
        flight.missed(27 * MINUTE);
        assert flight.flying() && flight.nextDue() == 47 * MINUTE;
        flight.missed(47 * MINUTE);
        assert flight.flying() && flight.nextDue() == 67 * MINUTE;
        assert flight.accept(67 * MINUTE, 100, 500_000, 5);
        assert !flight.flying();
    }

    private static void returnsToGroundWhenLandingIsObserved() {
        FlightSampling flight = detected();
        assert flight.accept(23 * MINUTE, 160, 200_000, 10);
        assert !flight.flying();

        flight = detected();
        assert flight.accept(23 * MINUTE, 160, 300, UNKNOWN);
        assert !flight.flying();
    }
}
