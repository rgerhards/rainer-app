package net.gerhards.rainer.lunch;

import android.content.Context;
import android.net.*;
import android.net.wifi.WifiInfo;
import android.os.*;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.security.KeyStore;
import java.util.*;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;

/** Opt-in passive listener, independent of the WLAN pause and the default route. */
final class WifiDiagnostics {
    static final String ENABLED="wifi_diagnostics";
    private static final String ALIAS="diary-wifi-tag-v1";
    private final Context context;
    private final ConnectivityManager manager;
    private final Set<Network> initial=new HashSet<>();
    private final Map<Network,String> lastNames=new HashMap<>();
    private final WifiObservations<Network> observations;
    private ConnectivityManager.NetworkCallback callback;
    private SecretKey key;

    WifiDiagnostics(Context c,PowerDiagnostics diagnostics) {
        context=c;
        manager=c.getSystemService(ConnectivityManager.class);
        observations=new WifiObservations<>(diagnostics::recordWifi);
    }

    private SecretKey key() throws Exception {
        if (key!=null) return key;
        return key=loadKey(ALIAS);
    }

    static SecretKey loadKey(String alias) throws Exception {
        KeyStore keys=KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        if (keys.containsAlias(alias)) return (SecretKey)keys.getKey(alias,null);
        KeyGenerator gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256,"AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_SIGN).build());
        return gen.generateKey();
    }

    private void failed() {
        Diary.prefs(context).edit().putBoolean("diagnostic_error",true).apply();
    }

    private void observe(Network n,NetworkCapabilities caps) {
        if (callback==null || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return;
        boolean snapshot=initial.remove(n);
        String name=null;
        if (Build.VERSION.SDK_INT>=31) {
            if (caps.getTransportInfo() instanceof WifiInfo)
                name=((WifiInfo)caps.getTransportInfo()).getSSID();
        } else {
            // Older releases expose only the primary connection.
            if (n.equals(manager.getActiveNetwork())) name=SyncJob.wifi(context);
        }
        if (name==null || name.isEmpty() || name.equals(android.net.wifi.WifiManager.UNKNOWN_SSID)
                || name.equals("\"\"")) {
            observations.update(n,snapshot,null,false);
            return;
        }
        if (name.equals(lastNames.get(n))) return;
        try {
            boolean known=false;
            for (WifiPlaces.Place place:WifiPlaces.list(context))
                if (place.matchesNetwork(name)) { known=true; break; }
            observations.update(n,snapshot,WifiObservations.tag(key(),name),known);
            lastNames.put(n,name);
        } catch (Exception failure) {
            failed();
            observations.update(n,snapshot,null,false);
        }
    }

    private void lost(Network n) {
        if (callback==null) return;
        initial.remove(n);
        lastNames.remove(n);
        observations.lost(n);
    }

    void start() {
        try {
            NetworkRequest.Builder builder=new NetworkRequest.Builder();
            if (Build.VERSION.SDK_INT>=30) builder.clearCapabilities();
            NetworkRequest request=builder.addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build();
            // The first capabilities callback follows onAvailable on all supported releases.
            if (Build.VERSION.SDK_INT>=31) {
                callback=new ConnectivityManager.NetworkCallback(ConnectivityManager.NetworkCallback.FLAG_INCLUDE_LOCATION_INFO) {
                    @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities c) { observe(n,c); }
                    @Override public void onLost(Network n) { lost(n); }
                };
            } else {
                callback=new ConnectivityManager.NetworkCallback() {
                    @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities c) { observe(n,c); }
                    @Override public void onLost(Network n) { lost(n); }
                };
            }
            Collections.addAll(initial,manager.getAllNetworks());
            manager.registerNetworkCallback(request,callback,new Handler(Looper.getMainLooper()));
        } catch (RuntimeException unavailable) { callback=null; failed(); }
    }

    void stop() {
        ConnectivityManager.NetworkCallback old=callback;
        callback=null;
        lastNames.clear();
        initial.clear();
        if (old!=null) try { manager.unregisterNetworkCallback(old); }
        catch (RuntimeException ignored) { /* Queued callbacks are inert. */ }
    }
}
