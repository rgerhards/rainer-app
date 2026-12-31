package net.gerhards.rainer.lunch;

import android.app.job.*;
import android.content.*;
import android.net.*;
import android.net.wifi.*;
import android.os.Build;

public final class SyncJob extends JobService {
    private static final int ONCE=71, HOURLY=72, RETURN=73;
    private static ConnectivityManager.NetworkCallback observer;

    static String wifi(Context c) {
        try {
            WifiManager wifi=c.getApplicationContext().getSystemService(WifiManager.class);
            if (wifi==null) return null;
            WifiInfo info=wifi.getConnectionInfo();
            String name=info==null?null:info.getSSID();
            return name==null || name.isEmpty() || WifiManager.UNKNOWN_SSID.equals(name)?null:name;
        } catch (SecurityException unavailable) { return null; }
    }

    static boolean reachable(Context c) {
        ConnectivityManager manager=c.getSystemService(ConnectivityManager.class);
        Network active=manager.getActiveNetwork();
        return reachable(c,active,manager.getNetworkCapabilities(active));
    }

    static boolean locationReachable(Context c) {
        ConnectivityManager manager=c.getSystemService(ConnectivityManager.class);
        Network active=manager.getActiveNetwork();
        NetworkCapabilities caps=manager.getNetworkCapabilities(active);
        return caps != null && (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                || active!=null && WifiStay.home(c,active));
    }

    private static boolean reachable(Context c,Network active,NetworkCapabilities caps) {
        if (caps==null) return false;
        if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return true;
        if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return false;
        // Account and task sync use the same pinned TLS server without reading the Wi-Fi name.
        return active!=null;
    }

    private static JobInfo.Builder job(Context c,int id) {
        JobInfo.Builder builder=new JobInfo.Builder(id,new ComponentName(c,SyncJob.class))
            .setPersisted(true);
        if (Build.VERSION.SDK_INT>=28 && id==RETURN) {
            builder.setRequiredNetwork(new NetworkRequest.Builder()
                .removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .addTransportType(NetworkCapabilities.TRANSPORT_VPN).build());
        } else builder.setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
        return builder;
    }

    static synchronized void watch(Context context) {
        Context c=context.getApplicationContext();
        JobScheduler scheduler=c.getSystemService(JobScheduler.class);
        if (!Diary.prefs(c).getBoolean("hourly",true)) scheduler.cancel(HOURLY);
        else if (scheduler.getPendingJob(HOURLY)==null)
            scheduler.schedule(job(c,HOURLY).setPeriodic(3600000L).build());
        if (observer!=null) return;
        ConnectivityManager manager=c.getSystemService(ConnectivityManager.class);
        Network active=manager.getActiveNetwork();
        NetworkCapabilities capabilities=manager.getNetworkCapabilities(active);
        observer=new ConnectivityManager.NetworkCallback() {
            private boolean away=!reachable(c,active,capabilities);
            private Network vpn=capabilities!=null && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                ? active : null;

            @Override public void onLost(Network n) {
                away=true;
                if (n.equals(vpn)) vpn=null;
            }

            @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities caps) {
                boolean connected=reachable(c,n,caps);
                boolean usesVpn=caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
                boolean openedVpn=usesVpn && !n.equals(vpn);
                boolean returned=connected && away;
                away=!connected;
                vpn=usesVpn?n:null;
                if ((openedVpn || returned) && new Store(c).canSync()) requestNow(c,true);
            }
        };
        manager.registerDefaultNetworkCallback(observer);
    }

    static void requestNow(Context c) {
        requestNow(c,reachable(c));
    }

    static void cancel(Context c) {
        JobScheduler scheduler = c.getSystemService(JobScheduler.class);
        for (int id : new int[]{ONCE, HOURLY, RETURN}) scheduler.cancel(id);
    }

    private static void requestNow(Context c,boolean reachable) {
        if (reachable) {
            // A manual request or a return home supersedes an old retry delay.
            JobScheduler scheduler=c.getSystemService(JobScheduler.class);
            scheduler.cancel(RETURN);
            scheduler.cancel(ONCE);
        }
        schedule(c,reachable?ONCE:RETURN);
    }

    static void schedule(Context c) {
        schedule(c,reachable(c)?ONCE:RETURN);
    }

    static void restoreAfterRestart(Context c) {
        // Keep a persisted attempt and its backoff if Android already restored the job.
        if (new Store(c).canSync()) schedule(c);
        else cancel(c);
    }

    private static void schedule(Context c,int id) {
        if (!new Store(c).canSync()) return;
        watch(c);
        JobScheduler scheduler=c.getSystemService(JobScheduler.class);
        if (scheduler.getPendingJob(id)==null)
            scheduler.schedule(job(c,id).setBackoffCriteria(300000L,JobInfo.BACKOFF_POLICY_EXPONENTIAL).build());
    }

    @Override public boolean onStartJob(JobParameters params) {
        RestMonitor.wifiHeartbeat();
        new Thread(() -> {
            boolean retry=false;
            try {
                Store store=new Store(this);
                if (store.canSync()) {
                    if (reachable(this)) store.sync();
                    else retry=true;
                }
            } catch (Exception unavailable) { retry=true; }
            if (params.getJobId()==HOURLY) {
                if (retry) schedule(this);
                jobFinished(params,false);
            } else jobFinished(params,retry);
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) { return true; }
}
