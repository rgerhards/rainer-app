package net.gerhards.rainer.lunch;

public final class WifiMatchTest {
    public static void main(String[] args) {
        WifiMatch m=new WifiMatch("guest",10);
        m.consider(0,"guest","branch",500,25);
        m.consider(1,"car","auto",0,25);
        assert m.index()==-1;
        m.consider(2,"guest","town",25,25);
        assert m.index()==2 && m.exactArea();
        m.consider(3,"guest","town",29,25);
        assert m.index()==2 && !m.exactArea();
        m.consider(4,"guest","town",4,25);
        assert m.index()>=0 && !m.exactArea();
        m.consider(5,"guest","other",34,25);
        assert m.index()==-1;
        m.consider(6,"guest","town",0,25);
        assert m.index()==-1;
        for (float a:new float[]{0,26,101,Float.NaN}) {
            WifiMatch poor=new WifiMatch("guest",a);
            poor.consider(0,"guest","town",1,25);
            assert poor.index()==-1;
        }
        WifiMatch missing=new WifiMatch(null,10);
        missing.consider(0,"guest","town",0,25);
        assert missing.index()==-1;
    }
}
