package net.gerhards.rainer.lunch;

import java.util.Arrays;
import java.util.Collections;
import java.util.List;

public class WifiResumeTest {
    public static void main(String[] args) {
        List<String> mesh = Collections.singletonList("mesh");
        WifiResume saved=new WifiResume("home","west",49,9,150,"mesh");
        assert saved.accepts(true,"home","west",49,9,150,mesh,"mesh");
        assert !saved.accepts(true,"home","west",49,9,150,mesh,"other");
        assert !saved.accepts(true,"other","west",49,9,150,mesh,"mesh");
        assert !saved.accepts(true,"home","east",49,9,150,mesh,"mesh");
        assert !saved.accepts(true,"home","west",48,9,150,mesh,"mesh");
        assert !saved.accepts(true,"home","west",49,9,100,mesh,"mesh");
        assert !saved.accepts(false,"home","west",49,9,150,mesh,"mesh");
        WifiResume old=new WifiResume("home","west",49,9,150,null);
        assert !old.accepts(true,"home","west",49,9,150,mesh,"mesh");
        old.legacy("home","west",49,9,150,"mesh");
        assert old.accepts(true,"home","west",49,9,150,mesh,"mesh");
        old.legacy("home","west",49,9,150,"other");
        List<String> multiple = Arrays.asList("mesh","other");
        assert !old.accepts(true,"home","west",49,9,150,multiple,"mesh");
        assert saved.accepts(true,"home","west",49,9,150,multiple,"other");
        assert !saved.accepts(true,"home","west",49,9,150,Collections.singletonList("other"),"other");
        assert !saved.accepts(true,"home","west",49,9,150,multiple,null);
    }
}
