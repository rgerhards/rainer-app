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
        NetworkCapabilities caps=manager.getNetworkCapabilities(manager.getActiveNetwork());
        if (caps==null) return false;
        if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return true;
        if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return false;
        String home=Diary.prefs(c).getString("home",null);
        return home!=null && home.equals(wifi(c));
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
        observer=new ConnectivityManager.NetworkCallback() {
            private boolean away;
            @Override public void onLost(Network n) { away=true; }
            @Override public void onCapabilitiesChanged(Network n,NetworkCapabilities caps) {
                if (!reachable(c)) away=true;
                else if (away) {
                    away=false;
                    if (new Store(c).paired()) requestNow(c);
                }
            }
        };
        c.getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(observer);
    }

    static void requestNow(Context c) {
        if (reachable(c)) {
            // A manual request or a return home supersedes an old retry delay.
            JobScheduler scheduler=c.getSystemService(JobScheduler.class);
            scheduler.cancel(RETURN);
            scheduler.cancel(ONCE);
        }
        schedule(c);
    }

    static void schedule(Context c) {
        watch(c);
        JobScheduler scheduler=c.getSystemService(JobScheduler.class);
        int id=reachable(c)?ONCE:RETURN;
        if (scheduler.getPendingJob(id)==null)
            scheduler.schedule(job(c,id).setBackoffCriteria(300000L,JobInfo.BACKOFF_POLICY_EXPONENTIAL).build());
    }

    @Override public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            boolean retry=false;
            try {
                Store store=new Store(this);
                if (store.paired()) {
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
