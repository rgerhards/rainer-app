package net.gerhards.rainer.lunch;

import java.util.Map;

public final class WifiMergeTest {
    public static void main(String[] args) {
        Map<String,String> base=Map.of("home","1","town","2");
        Map<String,String> local=Map.of("home","3","town","2");
        Map<String,String> web=Map.of("home","1","town","4");
        assert WifiMerge.combine(base,local,web).equals(Map.of("home","3","town","4"));
        assert WifiMerge.combine(base,local,local).equals(local);
        assert WifiMerge.combine(base,local,Map.of("home","5"))==null;
        assert WifiMerge.combine(base,local,Map.of())==null;
        assert WifiMerge.combine(base,base,Map.of()).isEmpty();
        assert WifiMerge.combine(Map.of(),Map.of("home","1"),Map.of("town","2")).equals(base);
        assert WifiMerge.combine(base,Map.of("home","1"),Map.of("town","2")).isEmpty();

        Map<String,String> projection = Map.of("home","primary","town","original");
        Map<String,String> full = Map.of("home","primary + guest","town","original");
        assert WifiMerge.combine(projection,Map.of("home","primary","town","changed"),full)
            .equals(Map.of("home","primary + guest","town","changed"));
        assert WifiMerge.combine(projection,Map.of("home","new primary","town","original"),full)==null;
    }
}
