package net.gerhards.rainer.lunch;

import static net.gerhards.rainer.lunch.WifiGrace.Action.*;

public final class WifiGraceTest {
    public static void main(String[] args) {
        WifiGrace g=new WifiGrace();
        assert g.update(0,"A",null,false)==START;
        assert g.update(8000,"A",null,false)==WAIT;
        assert g.update(14999,"A","A",false)==REJOIN;
        assert !g.pending();
        assert g.update(20000,"A",null,false)==START;
        assert g.update(34999,"A",null,false)==WAIT;
        assert g.update(35000,"A",null,false)==EXPIRE;
        assert !g.pending();
        assert g.update(36000,"A",null,false)==START;
        assert g.update(60000,"A","A",false)==EXPIRE; // slept through deadline
        assert g.update(61000,"A","B",false)==SWITCH;
        assert g.update(62000,"A",null,false)==START;
        assert g.update(63000,"A","B",false)==SWITCH;
        assert !g.pending();
        assert g.update(64000,"A",null,false)==START;
        g.clear();
        assert !g.pending();
        ActivityPolicy p=new ActivityPolicy(0);
        assert p.accept("vehicle_enter",65000,65000);
        assert g.update(169000,"A",null,p.driving(169000))==VEHICLE;
        assert g.update(170000,"A","A",true)==REJOIN;
        assert !p.driving(185001);
        assert p.accept("vehicle_exit",171000,171000);
        assert g.update(172000,"A",null,p.driving(172000))==START;
        assert p.accept("vehicle_enter",173000,173000);
        assert g.update(173000,"A",null,p.driving(173000))==VEHICLE;
        assert !g.pending();
        assert p.accept("still_enter",174000,174000);
        assert !p.driving(174000);
    }
}
