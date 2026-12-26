package net.gerhards.rainer.lunch;

public class WifiResumeTest {
    public static void main(String[] args) {
        WifiResume saved=new WifiResume("home","west",49,9,150,"mesh");
        assert saved.accepts(true,"home","west",49,9,150,"mesh");
        assert !saved.accepts(true,"home","west",49,9,150,"other");
        assert !saved.accepts(true,"other","west",49,9,150,"mesh");
        assert !saved.accepts(true,"home","east",49,9,150,"mesh");
        assert !saved.accepts(true,"home","west",48,9,150,"mesh");
        assert !saved.accepts(true,"home","west",49,9,100,"mesh");
        assert !saved.accepts(false,"home","west",49,9,150,"mesh");
        WifiResume old=new WifiResume("home","west",49,9,150,null);
        assert !old.accepts(true,"home","west",49,9,150,"mesh");
        old.legacy("home","west",49,9,150,"mesh");
        assert old.accepts(true,"home","west",49,9,150,"mesh");
        old.legacy("home","west",49,9,150,"other");
        assert !old.accepts(true,"home","west",49,9,150,"mesh");
    }
}
