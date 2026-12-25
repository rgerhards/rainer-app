package net.gerhards.rainer.lunch;

import java.util.HashMap;
import java.util.Map;
import java.util.Locale;
import java.nio.charset.StandardCharsets;
import javax.crypto.Mac;
import javax.crypto.SecretKey;

/** One observation per network, never retain a raw SSID. */
final class WifiObservations<T> {
    interface Sink { void event(String kind, String tag, boolean known); }
    private final Sink sink;
    private static final class Entry {
        final String tag;
        final boolean known;
        Entry(String tag,boolean known) { this.tag=tag; this.known=known; }
    }
    private final Map<T,Entry> seen=new HashMap<>();
    WifiObservations(Sink sink) { this.sink=sink; }

    static String tag(SecretKey key,String ssid) throws java.security.GeneralSecurityException {
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(key);
        byte[] bytes=mac.doFinal(ssid.getBytes(StandardCharsets.UTF_8));
        StringBuilder text=new StringBuilder(16);
        for (int i=0;i<8;i++) text.append(String.format(Locale.ROOT,"%02x",bytes[i]));
        return text.toString();
    }

    void update(T network,boolean snapshot,String tag,boolean known) {
        Entry old=seen.get(network);
        String kind=snapshot?"wifi_snapshot":"wifi_connected";
        if (old!=null) {
            if (tag==null || tag.equals(old.tag)) return;
            if (old.tag==null) kind="wifi_identified";
            else lost(network);
        }
        seen.put(network,new Entry(tag,known));
        sink.event(kind,tag,known);
    }

    void lost(T network) {
        Entry old=seen.remove(network);
        if (old!=null) sink.event("wifi_lost",old.tag,old.known);
    }
}
