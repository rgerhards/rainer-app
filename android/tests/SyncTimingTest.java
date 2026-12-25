package net.gerhards.rainer.lunch;

public final class SyncTimingTest {
    public static void main(String[] args) {
        long now=1_000_000;
        assert !SyncTiming.small(false,now,0,0);
        assert SyncTiming.small(true,now,0,0);
        assert !SyncTiming.small(true,now,now-299999,0);
        assert !SyncTiming.small(true,now,0,now-299999);
        assert SyncTiming.small(true,now,now-300000,now-300000);
        assert SyncTiming.small(true,now,now+1,0);
        assert !SyncTiming.due(now,now-599999,600000);
        assert SyncTiming.due(now,now-600000,600000);
        assert SyncTiming.due(now,0,600000);
    }
}
