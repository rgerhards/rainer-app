package net.gerhards.rainer.lunch;

import static net.gerhards.rainer.lunch.VehicleFix.Trigger.*;

public final class VehicleFixTest {
    private static VehicleFix.Request event(VehicleFix.Trigger trigger,long time) {
        return new VehicleFix.Request(trigger,time,null,false);
    }

    public static void main(String[] args) {
        VehicleFix policy=new VehicleFix();
        long now=200_000;
        assert VehicleFix.TARGET_METERS==5;
        assert !policy.offer(event(CAR_START,now+1),now);
        assert !policy.offer(event(CAR_START,now-VehicleFix.MAX_AGE_MS-1),now);
        VehicleFix.Request start=event(CAR_START,now);
        VehicleFix.Request end=event(BT_END,now+2_000);
        assert policy.offer(start,now);
        assert !policy.offer(event(BT_START,now+1_000),now+1_000);
        assert policy.offer(end,now+2_000);
        assert !policy.offer(event(CAR_END,now+2_001),now+2_001);
        assert policy.next(now+2_001,request -> true)==start;
        policy.start(start);
        assert policy.next(now+2_001,request -> true)==end;
        policy.start(end);
        policy.retry(start,now+5_000);
        assert policy.next(now+5_000,request -> true)==null;

        VehicleFix.Request secondStart=event(BT_START,now+20_000);
        assert policy.offer(secondStart,now+20_000);
        assert !policy.offer(event(CAR_START,now+21_000),now+21_000);
        policy.start(secondStart);
        policy.retry(secondStart,now+60_000);
        assert policy.next(now+60_000,request -> true)==secondStart;
        assert policy.delay(secondStart,now+60_000)==10_000;
        assert policy.delay(secondStart,now+70_000)==0;
        policy.start(secondStart);
        policy.retry(secondStart,now+110_000);
        assert policy.next(now+110_000,request -> true)==null;

        VehicleFix.Request deferred=event(CAR_START,now+115_000);
        assert policy.offer(deferred,now+115_000);
        assert policy.next(now+120_000,request -> true)==deferred;
        assert policy.next(now+120_000,request -> false)==null;
        assert policy.next(now+120_000,request -> true)==null;
        assert policy.offer(event(BT_START,now+180_000),now+180_000);
        assert policy.next(now+180_000+VehicleFix.MAX_AGE_MS+1,request -> true)==null;
        assert VehicleFix.reusable(now,now,now-15_000,5f);
        assert VehicleFix.reusable(now,now-10_000,now-1_000,3f);
        assert !VehicleFix.reusable(now,now,now-15_001,5f);
        assert !VehicleFix.reusable(now,now-30_000,now-1_000,5f);
        assert !VehicleFix.reusable(now,now,now-1_000,5.1f);
        assert !VehicleFix.reusable(now,now,now-1_000,Float.NaN);

        String[] wire={"car_start","car_end","bt_start","bt_end"};
        for (VehicleFix.Trigger trigger:VehicleFix.Trigger.values()) {
            SampleSchedule attempt=SampleSchedule.vehicle(SampleSchedule.Idle.LIGHT,trigger,150);
            assert attempt.trigger.equals(wire[trigger.ordinal()]);
            assert attempt.delayMs==0 && attempt.missed==0;
        }
    }
}
