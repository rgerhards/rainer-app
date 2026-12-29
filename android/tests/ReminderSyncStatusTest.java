package net.gerhards.rainer.lunch;

import static net.gerhards.rainer.lunch.ReminderSyncStatus.State;

public final class ReminderSyncStatusTest {
    public static void main(String[] args) {
        long now = 100_000;
        long cutoff = now - ReminderSyncStatus.MAX_AGE_SECONDS;
        assert ReminderSyncStatus.state(now,false,0,false) == State.MISSING;
        assert ReminderSyncStatus.state(now,true,0,false) == State.UNKNOWN;
        assert ReminderSyncStatus.state(now,true,cutoff + 1,false) == State.CURRENT;
        assert ReminderSyncStatus.state(now,true,cutoff,false) == State.STALE;
        assert ReminderSyncStatus.state(now,true,now + 1,false) == State.STALE;
        assert ReminderSyncStatus.state(now,false,0,true) == State.FAILED;
        assert ReminderSyncStatus.state(now,true,now,true) == State.FAILED;
    }
}
