package net.gerhards.rainer.lunch;

public final class DeepDriveTest {
    public static void main(String[] args) {
        long t=1_000_000L;
        DeepDrive trip=new DeepDrive();
        assert trip.until(t,true,x->true)==0;
        assert !trip.activity(true,t-121000,t);
        assert trip.activity(true,t,t);
        assert trip.until(t,true,x->false)==t+DeepDrive.LIMIT;
        assert trip.until(t+DeepDrive.LIMIT,true,x->false)==0;
        trip.reset(t);
        assert !trip.activity(true,t-1,t);
        assert trip.bluetooth(true,"car",t+1,t+1);
        assert trip.activity(true,t+2,t+2);
        assert !trip.bluetooth(false,"watch",t+3,t+3);
        assert trip.until(t+3,true,x->true)==t+2+DeepDrive.LIMIT;
        assert trip.bluetooth(false,"car",t+4,t+4);
        assert trip.until(t+5,true,x->true)==0;
        assert !trip.activity(true,t+3,t+6);
        assert trip.activity(true,t+7,t+7);
        assert trip.activity(false,t+8,t+8);
        assert trip.until(t+9,true,x->true)==0;
        assert trip.bluetooth(true,"car",t+10,t+10);
        assert trip.until(t+11,false,x->true)>0;
        assert trip.until(t+12,false,x->false)==0;
        assert trip.activity(true,t+13,t+13);
        assert trip.until(t+14,false,x->true)==0;
        assert DeepDrive.usable(t,t+100,t-100,t,5);
        assert !DeepDrive.usable(t,t+11000,t-100,t,5);
        assert !DeepDrive.usable(t,t,t,t+3000,5);
        assert !DeepDrive.usable(t,t,t,t,Float.NaN);
        assert !DeepDrive.usable(t,t,t+1,t,5);
        assert DeepDrive.timeoutSlot(t,t+40000,45)==t;
        assert DeepDrive.timeoutSlot(t,t+100000,45)==t+90000;
        SampleSchedule slot=SampleSchedule.drive(t+90000,t,45);
        assert slot.missed==2 && slot.delayMs==90000 && slot.idle==SampleSchedule.Idle.DEEP;
        assert "deep_drive".equals(slot.trigger);

        // 2 January: leave the shop, Google confirms after 2s, deep idle after 22s.
        // No known WLAN or Wi-Fi exit is needed to preserve the 45s departure cadence.
        DeepDrive back=new DeepDrive();
        DepartureSampling phase=new DepartureSampling();
        assert back.bluetooth(true,"car",t,t);
        assert phase.bluetooth(true,"car",t,t);
        assert back.activity(true,t+2000,t+2000);
        phase.activity(true,t+2000,t+2000);
        assert back.until(t+22000,true,x->true)>t+148000;
        long previous=t;
        for (int i=1;i<=3;i++) {
            DepartureSampling.Cadence cadence=phase.cadence(previous+22000,previous,150,5,45);
            assert cadence.seconds==45 && cadence.due==t+i*45000L;
            assert DeepDrive.usable(cadence.due,cadence.due+100,previous,cadence.due,5);
            previous=cadence.due;
        }
        assert back.bluetooth(false,"car",t+148000,t+148000);
        assert back.until(t+148001,true,x->true)==0;
    }
}
