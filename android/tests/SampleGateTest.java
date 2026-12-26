package net.gerhards.rainer.lunch;

public final class SampleGateTest {
    public static void main(String[] args) {
        SampleGate gate=new SampleGate(1000);
        assert !gate.accept(999,1200);
        assert !gate.accept(1201,1200);
        assert gate.accept(1100,1200);
        assert !gate.accept(1100,180000);
        assert !gate.accept(151099,180000);
        assert gate.accept(151100,180000);
        assert !gate.accept(1200,180000);
        assert gate.accept(301100,600000);
    }
}
