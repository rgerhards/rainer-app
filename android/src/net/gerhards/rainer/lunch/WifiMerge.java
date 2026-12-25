package net.gerhards.rainer.lunch;

import java.util.*;

/** Merge independent POIs, but never split shared settings across rooms. */
final class WifiMerge {
    static <T> Map<String,T> combine(Map<String,T> base,Map<String,T> local,Map<String,T> remote) {
        Set<String> ids=new LinkedHashSet<>(remote.keySet());
        ids.addAll(local.keySet());
        Map<String,T> result=new LinkedHashMap<>();
        for (String id:ids) {
            T before=base.get(id), phone=local.get(id), web=remote.get(id);
            T value;
            if (Objects.equals(phone,web) || Objects.equals(before,phone)) value=web;
            else if (Objects.equals(before,web)) value=phone;
            else return null;
            if (value!=null) result.put(id,value);
        }
        return result;
    }
}
