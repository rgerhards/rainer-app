package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.content.Context;
import android.location.*;
import android.net.*;
import android.os.*;
import android.widget.Toast;
import java.util.*;

final class WifiStay {
    private static Context app;
    private static final Handler main=new Handler(Looper.getMainLooper());
    private static final Set<Network> networks=new HashSet<>();
    private static volatile Network network;
    private static String ssid;
    private static long connectedAt;
    private static volatile WifiPlaces.Place proof;
    private static boolean watching;

    static boolean home(Context c,Network active) {
        WifiPlaces.Place place=proof;
        return place!=null && place.home && active.equals(network) && place.ssid.equals(SyncJob.wifi(c));
    }

    static final String HOME_TEST = "measure_at_home";

    static boolean confirmedHome() {
        return proof != null && proof.home;
    }

    static boolean testingHome() {
        return confirmedHome() && Diary.prefs(app).getBoolean(HOME_TEST, false);
    }

    static String label() { return RestMonitor.wifiLabel(); }

    // One app-scoped subscription, independent of default-route and VPN changes.
    static void watch(Context context) {
        if (watching) return;
        app=context.getApplicationContext();
        NetworkRequest request=new NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build();
        try {
            app.getSystemService(ConnectivityManager.class).registerNetworkCallback(request,
                new ConnectivityManager.NetworkCallback() {
                    @Override public void onAvailable(Network n) { networks.add(n); refresh(false); }
                    @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities caps) { refresh(false); }
                    @Override public void onLost(Network n) { networks.remove(n); refresh(false); }
                },main);
            watching=true;
        } catch (RuntimeException unavailable) {
            // Never pause without a disconnect callback.
        }
    }

    static void changed(Context c) {
        watch(c);
        WifiPlaces.Place active=proof;
        if (active!=null) {
            for (WifiPlaces.Place p:WifiPlaces.list(c)) {
                if (p.id.equals(active.id) && p.name.equals(active.name) && p.ssid.equals(active.ssid)
                        && p.lat==active.lat && p.lon==active.lon && p.radius==active.radius
                        && p.home==active.home) return;
            }
        }
        refresh(true);
    }

    private static void refresh(boolean edited) {
        Network next=networks.size()==1?networks.iterator().next():null;
        String name=next==null?null:SyncJob.wifi(app);
        if (!edited && Objects.equals(network,next) && Objects.equals(ssid,name)) return;
        boolean leavingTest=testingHome();
        proof=null;
        network=next;
        ssid=name;
        connectedAt=SystemClock.elapsedRealtimeNanos();
        boolean known=false;
        if (ssid!=null) for (WifiPlaces.Place p:WifiPlaces.list(app))
            if (ssid.equals(p.ssid)) known=true;
        Tracking.wifiChanged(edited,known || leavingTest);
    }

    static WifiPlaces.Place check(Location fix) {
        if (network==null || ssid==null || fix==null || !fix.hasAccuracy()
                || !(fix.getAccuracy()>0) || fix.getElapsedRealtimeNanos()<connectedAt
                || !ssid.equals(SyncJob.wifi(app))) return null;
        WifiPlaces.Place best=null;
        float[] distance=new float[1];
        float nearest=Float.POSITIVE_INFINITY;
        for (WifiPlaces.Place p:WifiPlaces.list(app)) {
            if (!ssid.equals(p.ssid) || !(fix.getAccuracy()<=Math.min(100,p.radius))) continue;
            Location.distanceBetween(fix.getLatitude(),fix.getLongitude(),p.lat,p.lon,distance);
            if (distance[0]<=p.radius && distance[0]<nearest) {
                best=p;
                nearest=distance[0];
            }
        }
        boolean arrived=best!=null && best.home && proof==null;
        proof=best;
        if (arrived && new Store(app).paired()) SyncJob.requestNow(app);
        return best;
    }

    // Explicit, non-recording one-shot verification outside a schedule.
    static void verify(Activity activity) {
        watch(activity);
        if (!watching || SyncJob.wifi(activity)==null) {
            message("WLAN nicht erkennbar. Standort und Berechtigungen prüfen.");
            return;
        }
        if (Tracking.until(activity)>0) {
            if (proof!=null) message(proof.name);
            else { Tracking.wifiChanged(false,true); message("Standortprüfung angefordert"); }
            return;
        }
        LocationManager manager=app.getSystemService(LocationManager.class);
        class Check implements LocationListener,Runnable {
            final long start=SystemClock.elapsedRealtimeNanos();
            boolean done;
            @Override public void onLocationChanged(Location fix) {
                if (Tracking.until(app)>0 || (!done && fix.getElapsedRealtimeNanos()>=start && check(fix)!=null)) run();
            }
            @Override public void run() {
                if (done) return;
                done=true;
                main.removeCallbacks(this);
                manager.removeUpdates(this);
                message(proof!=null && proof.home?"Heimnetz bestätigt":"Heimnetz nicht bestätigt");
            }
            @Override public void onProviderEnabled(String provider) {}
            @Override public void onProviderDisabled(String provider) {}
            @Override public void onStatusChanged(String provider,int status,Bundle extras) {}
        }
        Check listener=new Check();
        boolean registered=false;
        for (String provider:new String[]{LocationManager.GPS_PROVIDER,LocationManager.NETWORK_PROVIDER}) {
            try {
                if (!manager.isProviderEnabled(provider)) continue;
                manager.requestLocationUpdates(provider,1000,0,listener,main.getLooper());
                registered=true;
            } catch (SecurityException | IllegalArgumentException ignored) {}
        }
        if (registered) {
            main.postDelayed(listener,40000);
            message("Heimnetz wird geprüft …");
        } else message("Bitte genauen Standort erlauben und aktivieren.");
    }

    private static void message(String text) {
        Toast.makeText(app,text,Toast.LENGTH_LONG).show();
    }
}
