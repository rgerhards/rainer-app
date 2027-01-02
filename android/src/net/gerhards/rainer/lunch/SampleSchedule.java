package net.gerhards.rainer.lunch;

/** Use elapsed real time, including suspend, for deadlines and lateness. */
final class SampleSchedule {
    enum Idle {
        ACTIVE("active"), LIGHT("light"), DEEP("deep");
        final String wire;
        Idle(String wire) { this.wire=wire; }
        static Idle observed(boolean deep,boolean light) {
            return deep ? DEEP : light ? LIGHT : ACTIVE;
        }
        boolean pausesGps() { return this==DEEP; }
        String sensor() { return this==ACTIVE ? null : wire+"_doze"; }
    }

    final Idle idle;
    final String trigger;
    final long delayMs;
    final long missed;

    private SampleSchedule(Idle idle,String trigger,long delay,int intervalSeconds) {
        this.idle=idle;
        this.trigger=trigger;
        delayMs=delay;
        missed=delay/(intervalSeconds*1000L);
    }

    // Intentional pauses have their own records. Do not count them again as
    // delayed alarms or manufacture measurements for elapsed slots.
    static SampleSchedule drive(long now, long due, int interval) {
        return new SampleSchedule(Idle.DEEP,"deep_drive",Math.max(0L,now-due),interval);
    }

    static SampleSchedule deepMovement(Idle idle, boolean approved, boolean departure, int interval) {
        if (idle != Idle.DEEP || !approved) return null;
        return new SampleSchedule(idle,departure ? "wifi_exit" : "activity",0,interval);
    }

    static SampleSchedule flight(Idle idle, long now, long due) {
        return new SampleSchedule(idle,"interval",Math.max(0L, now-due),FlightSampling.INTERVAL_SECONDS);
    }

    static SampleSchedule vehicle(Idle idle,VehicleFix.Trigger trigger,int interval) {
        return new SampleSchedule(idle,trigger.wire,0,interval);
    }

    static SampleSchedule due(Idle idle,long now,long due,int intervalSeconds,
                              boolean departure,boolean motion,boolean resumed) {
        return due(idle,now,due,intervalSeconds,departure,motion,resumed,false);
    }

    static SampleSchedule due(Idle idle,long now,long due,int intervalSeconds,
                              boolean departure,boolean motion,boolean resumed,boolean activity) {
        if(idle.pausesGps()) return null;
        String reason=departure?"wifi_exit":activity?"activity":motion?"motion":resumed?"resume":due==0?"initial":"interval";
        if(reason.equals("interval") && now<due) return null;
        long delay=reason.equals("interval") ? now-due : 0;
        return new SampleSchedule(idle,reason,delay,intervalSeconds);
    }
}
