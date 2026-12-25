package net.gerhards.rainer.lunch;

import java.util.ArrayList;
import java.util.List;
import javax.crypto.spec.SecretKeySpec;

public final class WifiObservationsTest {
    public static void main(String[] args) throws Exception {
        byte[] material=new byte[32];
        SecretKeySpec key=new SecretKeySpec(material,"HmacSHA256");
        String a=WifiObservations.tag(key,"Test-Car");
        String b=WifiObservations.tag(key,"Test-Home");
        assert a.matches("[0-9a-f]{16}") && !a.equals(b);
        assert a.equals(WifiObservations.tag(key,"Test-Car"));
        material[0]=1;
        assert !a.equals(WifiObservations.tag(new SecretKeySpec(material,"HmacSHA256"),"Test-Car"));
        List<String> events=new ArrayList<>();
        WifiObservations<Integer> wifi=new WifiObservations<>(
            (kind,tag,known)->events.add(kind+" "+tag+" "+known));
        wifi.update(1,true,b,true);
        wifi.update(2,false,null,false);
        wifi.update(2,false,null,false);
        wifi.update(2,false,a,false);
        wifi.update(2,false,null,false);
        wifi.update(2,false,a,false);
        wifi.lost(1);
        wifi.lost(1);
        wifi.update(2,false,b,true);
        wifi.lost(2);
        wifi.update(3,false,a,false);
        assert events.equals(List.of("wifi_snapshot "+b+" true","wifi_connected null false",
            "wifi_identified "+a+" false","wifi_lost "+b+" true","wifi_lost "+a+" false",
            "wifi_connected "+b+" true","wifi_lost "+b+" true","wifi_connected "+a+" false")) : events;
    }
}
