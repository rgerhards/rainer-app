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
    private static final WifiGrace grace=new WifiGrace();
    private static final Runnable retry=() -> refresh(false);
    private static volatile Network network;
    private static volatile String ssid;
    private static long connectedAt;
    private static volatile WifiPlaces.Place proof;
    private static boolean watching;
    private static boolean exactArea;
    private static Runnable closeVerification;
    static boolean exactArea() { return exactArea; }

    static boolean home(Context c,Network active) {
        WifiPlaces.Place place=proof;
        return place!=null && place.home && place.ssid.equals(ssid) && active.equals(network) && place.ssid.equals(SyncJob.wifi(c));
    }

    static final String HOME_TEST = "measure_at_home";

    static boolean stillAt(Context context,String poi) {
        WifiPlaces.Place place=proof;
        return place!=null && place.poi.equals(poi) && network!=null
            && place.ssid.equals(ssid) && place.ssid.equals(SyncJob.wifi(context));
    }

    static WifiPlaces.Place confirmedPlace(Context context) {
        WifiPlaces.Place place = proof;
        Network connected = network;
        if (grace.pending() || place == null || !place.pause || connected == null
                || networks.size() != 1 || !networks.contains(connected) || !place.ssid.equals(ssid)) return null;
        try {
            ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
            NetworkCapabilities caps = manager == null ? null : manager.getNetworkCapabilities(connected);
            if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return null;
            return place.ssid.equals(SyncJob.wifi(context)) ? place : null;
        } catch (RuntimeException unavailable) {
            return null;
        }
    }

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
        // A newly added circle can turn an earlier unique match into an overlap.
        refresh(true);
    }

    static void cancelGrace() {
        main.removeCallbacks(retry);
        if (grace.pending()) {
            grace.clear();
            proof=null;
            exactArea=false;
        }
    }

    static boolean vehicleDeparture() {
        if (!grace.pending() || !ActivityTransitions.driving(app,SystemClock.elapsedRealtime())) return false;
        refresh(false,true);
        return label().isEmpty();
    }

    private static void refresh(boolean edited) { refresh(edited,false); }

    private static void refresh(boolean edited, boolean freshActivity) {
        Store store = new Store(app);
        if (!store.module("timeline") && !store.module("tracks")) {
            resetAccount();
            return;
        }
        Network next=networks.size()==1?networks.iterator().next():null;
        String name=next==null?null:SyncJob.wifi(app);
        if (!edited && !grace.pending() && Objects.equals(network,next) && Objects.equals(ssid,name)) {
            RestMonitor.wifiHeartbeat();
            return;
        }
        boolean vehicle=false;
        if (!edited && proof!=null && !label().isEmpty()) {
            long now=SystemClock.elapsedRealtime();
            WifiGrace.Action action=grace.update(now,proof.ssid,name,
                ActivityTransitions.driving(app,now));
            // Never authorize sync on the old network while recognition is pending.
            network=next;
            ssid=name;
            if (action==WifiGrace.Action.START) {
                // Handler uses uptime. Sleep may delay the callback, but never wakes the device.
                main.postDelayed(retry,WifiGrace.WINDOW_MS);
                Tracking.wifiDiagnostic("wifi_grace");
                return;
            }
            if (action==WifiGrace.Action.WAIT) return;
            if (action==WifiGrace.Action.REJOIN) {
                main.removeCallbacks(retry);
                Tracking.wifiDiagnostic("wifi_rejoined");
                RestMonitor.wifiHeartbeat();
                return;
            }
            vehicle=action==WifiGrace.Action.VEHICLE;
            Tracking.wifiDiagnostic(vehicle?"wifi_vehicle":
                action==WifiGrace.Action.SWITCH?"wifi_switch":"wifi_expired");
        }
        cancelGrace();
        boolean leavingTest=testingHome();
        proof=null;
        exactArea=false;
        network=next;
        ssid=name;
        connectedAt=SystemClock.elapsedRealtimeNanos();
        boolean known=false;
        if (ssid!=null) for (WifiPlaces.Place p:WifiPlaces.list(app))
            if (ssid.equals(p.ssid)) known=true;
        Tracking.wifiChanged(edited,known || leavingTest,vehicle && freshActivity);
    }

    static WifiPlaces.Place check(Location fix) {
        if (network==null || ssid==null || fix==null || !fix.hasAccuracy()
                || !(fix.getAccuracy()>0) || fix.getElapsedRealtimeNanos()<connectedAt
                || !ssid.equals(SyncJob.wifi(app))) return null;
        List<WifiPlaces.Place> places=WifiPlaces.list(app);
        WifiMatch match=new WifiMatch(ssid,fix.getAccuracy());
        float[] distance=new float[1];
        for (int i=0;i<places.size();i++) {
            WifiPlaces.Place p=places.get(i);
            if (!ssid.equals(p.ssid)) continue;
            Location.distanceBetween(fix.getLatitude(),fix.getLongitude(),p.lat,p.lon,distance);
            match.consider(i,p.ssid,p.poi,distance[0],p.radius);
        }
        WifiPlaces.Place best=match.index()<0 ? null : places.get(match.index());
        exactArea=match.exactArea();
        boolean arrived=best!=null && best.home && proof==null;
        proof=best;
        if (arrived && new Store(app).paired()) SyncJob.requestNow(app);
        return best;
    }

    // Explicit, non-recording one-shot verification outside a schedule.
    static void verify(Activity activity) {
        watch(activity);
        if (Tracking.flightPaused(activity)) return;
        cancelVerification();
        if (!watching || SyncJob.wifi(activity)==null) {
            message("WLAN nicht erkennbar. Standort und Berechtigungen prüfen.");
            return;
        }
        if (Tracking.until(activity)>0) {
            if (proof!=null) message(exactArea?proof.label():proof.name);
            else { Tracking.wifiChanged(false,true); message("Standortprüfung angefordert"); }
            return;
        }
        LocationManager manager=app.getSystemService(LocationManager.class);
        class Check implements LocationListener,Runnable {
            final long start=SystemClock.elapsedRealtimeNanos();
            boolean done;
            @Override public void onLocationChanged(Location fix) {
                if (Tracking.flightPaused(app)) { close(); return; }
                if (Tracking.until(app)>0 || (!done && fix.getElapsedRealtimeNanos()>=start && check(fix)!=null)) run();
            }
            void close() {
                if (done) return;
                done=true;
                main.removeCallbacks(this);
                manager.removeUpdates(this);
                closeVerification=null;
            }
            @Override public void run() {
                if (done) return;
                close();
                if (!Tracking.flightPaused(app))
                    message(proof!=null?(exactArea?proof.label():proof.name):"WLAN-Ort nicht bestätigt");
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
            closeVerification=listener::close;
            main.postDelayed(listener,40000);
            message("WLAN-Ort wird geprüft …");
        } else message("Bitte genauen Standort erlauben und aktivieren.");
    }

    private static void message(String text) {
        Toast.makeText(app,text,Toast.LENGTH_LONG).show();
    }
    static void cancelVerification() {
        if (closeVerification != null) closeVerification.run();
    }

    static void resetAccount() {
        cancelVerification();
        cancelGrace();
        proof = null;
        ssid = null;
        network = null;
        exactArea = false;
    }
}
