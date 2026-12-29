package net.gerhards.rainer.lunch;

import java.util.List;

/** A measured position must be inside one configured circle. Its accuracy
 * envelope may rule out a room or the entire POI, but never enlarge a match. */
final class WifiMatch {
    private final String network;
    private final float accuracy;
    private String possiblePoi;
    private boolean conflict;
    private int possibleAreas;
    private int matched=-1;

    WifiMatch(String network,float accuracy) {
        this.network=network;
        this.accuracy=accuracy;
    }

    void consider(int index,List<String> ssids,String poi,float distance,int radius) {
        if (network==null || !ssids.contains(network) || !(accuracy>0 && accuracy<=100)
                || !Float.isFinite(distance) || distance<0 || distance>radius+accuracy) return;
        if (possiblePoi!=null && !possiblePoi.equals(poi)) conflict=true;
        possiblePoi=poi;
        possibleAreas++;
        if (accuracy<=radius && distance<=radius) matched=index;
    }

    int index() { return conflict ? -1 : matched; }
    boolean exactArea() { return index()>=0 && possibleAreas==1; }
}
