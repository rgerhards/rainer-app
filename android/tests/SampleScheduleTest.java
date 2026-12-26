package net.gerhards.rainer.lunch;

import static net.gerhards.rainer.lunch.SampleSchedule.Idle.*;

public final class SampleScheduleTest {
    public static void main(String[] args) {
        assert observed(false,false)==ACTIVE && observed(false,true)==LIGHT;
        assert observed(true,true)==DEEP && observed(true,false)==DEEP;
        assert !LIGHT.pausesGps() && DEEP.pausesGps();
        assert LIGHT.sensor().equals("light_doze") && DEEP.sensor().equals("deep_doze");
        assert ACTIVE.sensor()==null;
        long due=150000;
        assert SampleSchedule.due(LIGHT,149999,due,150,false,false,false)==null;
        // A 35 minute walk remains eligible for all fourteen regular samples.
        for(int i=1;i<=14;i++) {
            SampleSchedule attempt=SampleSchedule.due(LIGHT,i*150000L,due,150,false,false,false);
            assert attempt.trigger.equals("interval") && attempt.missed==0 && attempt.delayMs==0;
            due+=150000;
        }
        assert SampleSchedule.due(DEEP,due,due,150,true,true,true)==null;
        SampleSchedule delayed=SampleSchedule.due(LIGHT,due+320000,due,150,false,false,false);
        assert delayed.missed==2 && delayed.delayMs==320000;
        SampleSchedule resume=SampleSchedule.due(LIGHT,due+320000,due,150,false,false,true);
        assert resume.trigger.equals("resume") && resume.delayMs==0 && resume.missed==0;
        assert SampleSchedule.due(LIGHT,1,0,150,true,false,false).trigger.equals("wifi_exit");
        assert SampleSchedule.due(LIGHT,1,due,150,false,true,false).trigger.equals("motion");
        assert SampleSchedule.due(ACTIVE,1,0,150,false,false,false).trigger.equals("initial");
    }
}
