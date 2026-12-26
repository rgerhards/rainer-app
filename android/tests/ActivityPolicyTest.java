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
        assert "activity_recent".equals(ActivityPolicy.suppression(70000,60000,10001,true,false,false,true,true));
        assert "activity_busy".equals(ActivityPolicy.suppression(70000,60000,1,true,true,false,true,true));
        assert "activity_wifi".equals(ActivityPolicy.suppression(70000,60000,1,true,false,true,true,true));
        assert "activity_deep".equals(ActivityPolicy.suppression(70000,60000,1,true,false,false,true,false));
        assert "activity_off".equals(ActivityPolicy.suppression(70000,60000,1,false,false,false,true,true));
        assert "activity_stale".equals(ActivityPolicy.suppression(180001,60000,1,true,false,false,true,true));
        assert ActivityPolicy.suppression(70000,60000,10000,true,false,false,true,true)==null;
        assert ActivityPolicy.suppression(70000,60000,10000,true,false,false,false,false)==null;
        assert SampleSchedule.deepMovement(SampleSchedule.Idle.DEEP,false,false,150)==null;
        assert SampleSchedule.deepMovement(SampleSchedule.Idle.DEEP,true,false,150).trigger.equals("activity");
        assert SampleSchedule.deepMovement(SampleSchedule.Idle.DEEP,true,true,150).trigger.equals("wifi_exit");
        assert SampleSchedule.due(SampleSchedule.Idle.LIGHT,70000,150000,150,false,false,false,true).trigger.equals("activity");
        assert SampleSchedule.due(SampleSchedule.Idle.DEEP,70000,150000,150,false,false,false,true)==null;
        assert SampleSchedule.due(SampleSchedule.Idle.ACTIVE,70000,150000,150,true,false,false,true).trigger.equals("wifi_exit");
    }
}
