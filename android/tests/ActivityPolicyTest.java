package net.gerhards.rainer.lunch;

public final class ActivityPolicyTest {
    public static void main(String[] args) {
        ActivityPolicy session = new ActivityPolicy(100);
        assert !session.accept("walk_enter",99,300);
        assert !session.accept("walk_enter",301,300);
        assert session.accept("walk_enter",150,300);
        assert !session.accept("walk_enter",150,300);
        assert !session.accept("still_enter",140,300);
        assert session.accept("walk_exit",160,300);
        assert session.accept("vehicle_enter",160,300);
        assert !ActivityPolicy.moving("still_enter");
        assert !ActivityPolicy.moving("vehicle_exit");
        for (String activity:new String[]{"vehicle","walk","run","bike"})
            assert ActivityPolicy.moving(activity+"_enter");
        assert !ActivityPolicy.fresh(130001,10000);
        assert ActivityPolicy.fresh(130000,10000);
        assert !ActivityPolicy.sample(70000,10001,false,false,false);
        assert !ActivityPolicy.sample(70000,1,true,false,false);
        assert !ActivityPolicy.sample(70000,1,false,true,false);
        assert !ActivityPolicy.sample(70000,1,false,false,true);
        assert ActivityPolicy.sample(70000,10000,false,false,false);
        assert SampleSchedule.due(SampleSchedule.Idle.LIGHT,70000,150000,150,false,false,false,true).trigger.equals("activity");
        assert SampleSchedule.due(SampleSchedule.Idle.DEEP,70000,150000,150,false,false,false,true)==null;
        assert SampleSchedule.due(SampleSchedule.Idle.ACTIVE,70000,150000,150,true,false,false,true).trigger.equals("wifi_exit");
    }
}
