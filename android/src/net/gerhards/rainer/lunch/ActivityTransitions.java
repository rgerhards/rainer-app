package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.PendingIntent;
import android.content.*;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.SystemClock;
import com.google.android.gms.location.*;
import java.util.ArrayList;

/** Explicit GMS callback. Never starts a service or creates a new recording. */
public final class ActivityTransitions extends BroadcastReceiver {
    static final String ENABLED = "activity_detection";
    static final String DEEP = "activity_deep_fix";
    static final String DEEP_DRIVE = "activity_deep_drive";
    static final String MEASURE = "activity_measure";
    private static final String ACTION = "net.gerhards.rainer.lunch.TRANSITIONS";
    private static final int[] TYPES = {DetectedActivity.IN_VEHICLE, DetectedActivity.WALKING,
        DetectedActivity.RUNNING, DetectedActivity.ON_BICYCLE, DetectedActivity.STILL};
    private static final String[] KEYS = {"vehicle","walk","run","bike","still"};
    private static final String[] LABELS = {"Fahrzeug","Gehen","Laufen","Radfahren","Stillstand"};
    private static ActivityPolicy session;
    private static String status = "";
    private static String last = "";

    static boolean allowed(Context c) {
        return Build.VERSION.SDK_INT < 29 ||
            c.checkSelfPermission(Manifest.permission.ACTIVITY_RECOGNITION) == PackageManager.PERMISSION_GRANTED;
    }

    static boolean enabled(Context c) {
        return Diary.prefs(c).getBoolean(ENABLED,false) && allowed(c);
    }

    static boolean measure(Context c) {
        return enabled(c) && Diary.prefs(c).getBoolean(MEASURE,false);
    }

    static boolean driving(Context c, long now) {
        return session != null && measure(c) && session.driving(now);
    }

    static boolean allowDeep(Context c) {
        return Build.VERSION.SDK_INT >= 31 && measure(c) && Diary.prefs(c).getBoolean(DEEP,false);
    }

    static boolean deepDrive(Context c) {
        return Diary.prefs(c).getBoolean(DEEP_DRIVE,true);
    }

    static String status(Context c) {
        if (!Diary.prefs(c).getBoolean(ENABLED,false)) return "Aktivitätserkennung aus";
        if (!allowed(c)) return "Berechtigung für körperliche Aktivität fehlt.";
        return status.isEmpty() ? "Bereit ab Aufzeichnungsstart" : status + last;
    }

    private static PendingIntent callback(Context c) {
        Intent intent = new Intent(c,ActivityTransitions.class).setAction(ACTION);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
        return PendingIntent.getBroadcast(c, 612, intent, flags);
    }

    static boolean needed(Context c) {
        return enabled(c) || (Tracking.trackActive(c) && allowed(c));
    }

    static void start(Context c) {
        if (!needed(c) || session != null) return;
        ActivityPolicy current = new ActivityPolicy(SystemClock.elapsedRealtime());
        session = current;
        status = "Aktivitätserkennung wird angemeldet …";
        last = "";
        try {
            Context app = c.getApplicationContext();
            if (!app.getPackageManager().getApplicationInfo("com.google.android.gms",0).enabled) {
                unavailable(current);
                return;
            }
            ArrayList<ActivityTransition> transitions = new ArrayList<>();
            for (int type : TYPES) {
                for (int edge : new int[]{ActivityTransition.ACTIVITY_TRANSITION_ENTER,
                                         ActivityTransition.ACTIVITY_TRANSITION_EXIT}) {
                    transitions.add(new ActivityTransition.Builder().setActivityType(type)
                        .setActivityTransition(edge).build());
                }
            }
            ActivityRecognition.getClient(app).requestActivityTransitionUpdates(
                new ActivityTransitionRequest(transitions),callback(app))
                .addOnSuccessListener(result -> {
                    if (session == current) status = "Aktivitätserkennung aktiv";
                }).addOnFailureListener(error -> unavailable(current));
        } catch (PackageManager.NameNotFoundException | RuntimeException | LinkageError failure) {
            unavailable(current);
        }
    }

    private static void unavailable(ActivityPolicy current) {
        if (session != current) return;
        session = null;
        status = "Aktivitätserkennung nicht verfügbar. Google Play-Dienste und Berechtigung prüfen.";
    }

    static void stop(Context c) {
        status = last = "";
        session = null;
        Intent intent = new Intent(c,ActivityTransitions.class).setAction(ACTION);
        int flags = PendingIntent.FLAG_NO_CREATE;
        if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
        PendingIntent old = PendingIntent.getBroadcast(c,612,intent,flags);
        if (old == null) return;
        try {
            ActivityRecognition.getClient(c.getApplicationContext()).removeActivityTransitionUpdates(old);
        } catch (RuntimeException | LinkageError ignored) {
            // A revoked permission must not interrupt normal tracking.
        } finally { old.cancel(); }
    }

    @Override public void onReceive(Context c, Intent intent) {
        if (!ACTION.equals(intent.getAction())) return;
        if (session == null || !needed(c)) { stop(c); return; }
        try {
            ActivityTransitionResult result = ActivityTransitionResult.extractResult(intent);
            if (result == null) return;
            long now = SystemClock.elapsedRealtime();
            String movement = null;
            boolean stopped = false;
            long onset = -1;
            boolean vehicleChanged = false;
            for (ActivityTransitionEvent event : result.getTransitionEvents()) {
                int i = 0;
                while (i < TYPES.length && TYPES[i] != event.getActivityType()) i++;
                if (i == TYPES.length) continue;
                long when = event.getElapsedRealTimeNanos() / 1000000L;
                boolean enter = event.getTransitionType() == ActivityTransition.ACTIVITY_TRANSITION_ENTER;
                String kind = KEYS[i] + (enter ? "_enter" : "_exit");
                if (!session.accept(kind,when,now)) continue;
                Tracking.trackActivity(kind,when);
                if (!enabled(c)) continue;
                Tracking.activityEvent(kind,when);
                last = " · zuletzt " + LABELS[i] + (enter ? " begonnen" : " beendet");
                if (TYPES[i]==DetectedActivity.IN_VEHICLE) {
                    vehicleChanged |= Tracking.vehicleActivity(enter,when);
                } else {
                    vehicleChanged |= Tracking.departureMotion(kind,when);
                }
                if (enter) {
                    stopped = "still_enter".equals(kind);
                    movement = ActivityPolicy.moving(kind) ? KEYS[i] : null;
                    onset = when;
                }
                else if ("still_exit".equals(kind)) stopped = false;
                else if (KEYS[i].equals(movement)) movement = null;
            }
            // Evaluate the final state of the batch, never an already-ended trip.
            if (vehicleChanged) Tracking.vehicleActivityChanged();
            if (stopped) Tracking.stopMeasurement(onset);
            if (movement != null && !WifiStay.vehicleDeparture() && !"vehicle".equals(movement)) {
                Tracking.activityMeasurement(onset);
            }
        } catch (RuntimeException | LinkageError failure) {
            status = "Aktivitätsmeldung konnte nicht verarbeitet werden.";
        }
    }
}
