package net.gerhards.rainer.lunch;

import java.util.List;

/** A draft before 0.7.7 contains only the POI and its geographic area.
 * Accept that legacy association only if it resolves to exactly one network. */
final class WifiResume {
    private final String poi, area;
    private final double lat, lon;
    private final int radius;
    private String network;
    private boolean conflict;

    WifiResume(String poi, String area, double lat, double lon, int radius, String ssid) {
        this.poi=poi;
        this.area=area;
        this.lat=lat;
        this.lon=lon;
        this.radius=radius;
        network=ssid;
    }

    private boolean matches(String id,String label,double latitude,double longitude,int meters) {
        return !poi.isEmpty() && poi.equals(id) && area.equals(label)
            && lat==latitude && lon==longitude && radius==meters && radius>0;
    }

    void legacy(String id,String label,double latitude,double longitude,int meters,String ssid) {
        if (!matches(id,label,latitude,longitude,meters)) return;
        if (network!=null && !network.equals(ssid)) conflict=true;
        network=ssid;
    }

    boolean accepts(boolean exact,String id,String label,double latitude,double longitude,int meters,
            List<String> networks,String current) {
        return exact && !conflict && network!=null && current!=null
            && networks.contains(network) && networks.contains(current)
            && matches(id,label,latitude,longitude,meters);
    }
}
