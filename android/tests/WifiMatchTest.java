package net.gerhards.rainer.lunch;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

public final class WifiMatchTest {
    public static void main(String[] args) {
        List<String> single = Collections.singletonList("guest");
        WifiMatch m=new WifiMatch("guest",10);
        m.consider(0,single,"branch",500,25);
        m.consider(1,Collections.singletonList("car"),"auto",0,25);
        assert m.index()==-1;
        m.consider(2,single,"town",25,25);
        assert m.index()==2 && m.exactArea();
        m.consider(3,single,"town",29,25);
        assert m.index()==2 && !m.exactArea();
        m.consider(4,single,"town",4,25);
        assert m.index()>=0 && !m.exactArea();
        m.consider(5,single,"other",34,25);
        assert m.index()==-1;
        m.consider(6,single,"town",0,25);
        assert m.index()==-1;
        for (float a:new float[]{0,26,101,Float.NaN}) {
            WifiMatch poor=new WifiMatch("guest",a);
            poor.consider(0,single,"town",1,25);
            assert poor.index()==-1;
        }
        WifiMatch missing=new WifiMatch(null,10);
        missing.consider(0,single,"town",0,25);
        assert missing.index()==-1;

        List<String> multiple = Arrays.asList("primary","guest");
        WifiMatch secondary = new WifiMatch("guest",10);
        secondary.consider(0,multiple,"home",50,25);
        assert secondary.index()==-1;
        secondary.consider(1,multiple,"home",24,25);
        assert secondary.index()==1 && secondary.exactArea();
        secondary.consider(2,multiple,"home",5,25);
        assert secondary.index()>=0 && !secondary.exactArea();
        secondary.consider(3,Arrays.asList("other","guest"),"other-place",30,25);
        assert secondary.index()==-1;
    }
}
