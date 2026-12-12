package net.gerhards.rainer.lunch;

import android.app.job.*;
import android.content.ComponentName;
import android.content.Context;

public final class SyncJob extends JobService {
    static void schedule(Context context) {
        JobScheduler scheduler = context.getSystemService(JobScheduler.class);
        JobInfo job = new JobInfo.Builder(71,new ComponentName(context,SyncJob.class))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
            .setBackoffCriteria(60000,JobInfo.BACKOFF_POLICY_EXPONENTIAL)
            .build();
        scheduler.schedule(job);
    }

    @Override public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            boolean retry = false;
            try { new Store(this).sync(); }
            catch (Exception unavailable) { retry = true; }
            jobFinished(params,retry);
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) { return true; }
}