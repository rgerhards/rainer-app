package net.gerhards.rainer.lunch;

import static net.gerhards.rainer.lunch.RentalCountdown.Step.*;

public class RentalCountdownTest {
    public static void main(String[] args) {
        RentalCountdown timer=new RentalCountdown();
        assert timer.update(180000,0,false)==NONE;
        assert timer.update(180000,0,true)==SHOW;
        for (long t=182000;t<240000;t+=2000) assert timer.update(t,0,true)==NONE;
        assert timer.update(240000,0,true)==FINISH;
        assert timer.update(240001,-1,false)==CANCEL;
        assert !timer.pending();
        assert timer.update(300000,1000,true)==SHOW;
        assert timer.update(360000,1000,true)==CANCEL; // no fresh fixes
        assert timer.update(362000,2000,true)==SHOW;
        assert timer.update(364000,3000,true)==CANCEL; // changed candidate
        assert timer.update(366000,3000,true)==SHOW;
        assert timer.update(368000,3000,false)==CANCEL;
        assert timer.update(500000,-1,true)==NONE;
    }
}
