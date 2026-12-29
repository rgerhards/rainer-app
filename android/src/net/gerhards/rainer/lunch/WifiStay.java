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
    private static volatile Proof proof;
    private static boolean watching;
    private static Runnable closeVerification;

    private static final class Proof {
        final WifiPlaces.Place place;
        final Network connected;
        final String ssid;
        final boolean exactArea;

        Proof(WifiPlaces.Place place, Network connected, String ssid, boolean exactArea) {
            this.place = place;
            this.connected = connected;
            this.ssid = ssid;
            this.exactArea = exactArea;
        }

        boolean onCurrentNetwork(Context context) {
            return connected.equals(network) && ssid.equals(WifiStay.ssid) && ssid.equals(SyncJob.wifi(context));
        }

        String label() { return exactArea ? place.label() : place.name; }
    }

    static boolean exactArea() {
        Proof confirmed = proof;
        return confirmed != null && confirmed.exactArea;
    }

    static String confirmedNetwork(WifiPlaces.Place place) {
        Proof confirmed = proof;
        return confirmed != null && confirmed.place == place ? confirmed.ssid : null;
    }

    static boolean home(Context c,Network active) {
        Proof confirmed = proof;
        return confirmed != null && confirmed.place.home && active.equals(confirmed.connected)
            && confirmed.onCurrentNetwork(c);
    }

    static final String HOME_TEST = "measure_at_home";

    static boolean stillAt(Context context,String poi) {
        Proof confirmed = proof;
        return confirmed != null && confirmed.place.poi.equals(poi) && confirmed.onCurrentNetwork(context);
    }

    static WifiPlaces.Place confirmedPlace(Context context) {
        Proof confirmed = proof;
        if (grace.pending() || confirmed == null || !confirmed.place.pause
                || networks.size() != 1 || !networks.contains(confirmed.connected)) return null;
        try {
            ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
            NetworkCapabilities caps = manager == null ? null : manager.getNetworkCapabilities(confirmed.connected);
            if (caps == null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return null;
            return confirmed.onCurrentNetwork(context) ? confirmed.place : null;
        } catch (RuntimeException unavailable) {
            return null;
        }
    }

    static boolean confirmedHome() {
        Proof confirmed = proof;
        return confirmed != null && confirmed.place.home;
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
        Proof confirmed = proof;
        if (!edited && confirmed != null && !label().isEmpty()) {
            long now=SystemClock.elapsedRealtime();
            WifiGrace.Action action=grace.update(now,confirmed.ssid,name,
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
                proof = new Proof(confirmed.place, next, name, confirmed.exactArea);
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
        network=next;
        ssid=name;
        connectedAt=SystemClock.elapsedRealtimeNanos();
        boolean known=false;
        if (ssid!=null) for (WifiPlaces.Place p:WifiPlaces.list(app))
            if (p.matchesNetwork(ssid)) { known=true; break; }
        Tracking.wifiChanged(edited,known || leavingTest,vehicle && freshActivity);
    }

    static WifiPlaces.Place check(Location fix) {
        Network connected = network;
        String current = ssid;
        if (connected==null || current==null || fix==null || !fix.hasAccuracy()
                || !(fix.getAccuracy()>0) || fix.getElapsedRealtimeNanos()<connectedAt
                || !current.equals(SyncJob.wifi(app))) return null;
        List<WifiPlaces.Place> places=WifiPlaces.list(app);
        WifiMatch match=new WifiMatch(current,fix.getAccuracy());
        float[] distance=new float[1];
        for (int i=0;i<places.size();i++) {
            WifiPlaces.Place p=places.get(i);
            if (!p.matchesNetwork(current)) continue;
            Location.distanceBetween(fix.getLatitude(),fix.getLongitude(),p.lat,p.lon,distance);
            match.consider(i,p.ssids,p.poi,distance[0],p.radius);
        }
        WifiPlaces.Place best=match.index()<0 ? null : places.get(match.index());
        boolean arrived=best!=null && best.home && proof==null;
        proof=best==null?null:new Proof(best,connected,current,match.exactArea());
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
            if (proof!=null) message(proof.label());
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
                    message(proof!=null?proof.label():"Bekannter Ort nicht bestätigt");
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
            message("Bekannter Ort wird geprüft …");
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
    }
}
