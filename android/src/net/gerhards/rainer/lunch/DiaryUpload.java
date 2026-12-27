package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.PowerManager;
import java.util.concurrent.atomic.AtomicBoolean;

/** Only called by existing data writers. No alarms, jobs, wake locks or retry scheduling. */
final class DiaryUpload {
    static final String ENABLED = "diary_quick_sync";
    static final String FULL = "full_sync_at";
    private static final String ATTEMPT = "diary_upload_attempt";
    private static final AtomicBoolean busy = new AtomicBoolean();

    private static boolean due(Context c) {
        SharedPreferences p = Diary.prefs(c);
        return SyncTiming.small(p.getBoolean(ENABLED,false),System.currentTimeMillis(),
                p.getLong(ATTEMPT,0),p.getLong(FULL,0));
    }

    static boolean allowed(Context c) {
        PowerManager power = c.getSystemService(PowerManager.class);
        return power != null && !power.isDeviceIdleMode()
            && (Build.VERSION.SDK_INT < 33 || !power.isDeviceLightIdleMode())
            && SyncJob.locationReachable(c);
    }

    static void offer(Context context) {
        Context c = context.getApplicationContext();
        if (!due(c) || !busy.compareAndSet(false,true)) return;
        try {
            if (!allowed(c)) { busy.set(false); return; }
            new Thread(() -> {
                try { new Store(c).syncDiaryIfDue(); }
                catch (Exception offline) { /* Unacknowledged rows stay in the outbox. */ }
                finally { busy.set(false); }
            },"diary-upload").start();
        } catch (RuntimeException unavailable) {
            busy.set(false);
        }
    }

    // Recheck after waiting for any concurrent full sync to finish.
    static boolean begin(Context c) {
        if (!due(c) || !allowed(c)) return false;
        Diary.prefs(c).edit().putLong(ATTEMPT,System.currentTimeMillis()).apply();
        return true;
    }
}
