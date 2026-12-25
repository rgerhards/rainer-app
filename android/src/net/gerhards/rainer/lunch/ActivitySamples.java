package net.gerhards.rainer.lunch;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.SystemClock;
import com.google.android.gms.location.ActivityRecognition;
import com.google.android.gms.location.ActivityRecognitionResult;
import com.google.android.gms.location.DetectedActivity;
import org.json.JSONException;
import org.json.JSONObject;

/** Independent, passive observer. Never starts Tracking or feeds the measurement scheduler. */
public final class ActivitySamples extends BroadcastReceiver {
    static final String ENABLED="passive_activity_samples";
    private static final String ACTION="net.gerhards.rainer.lunch.ACTIVITY_SAMPLE";
    private static SampleGate session;
    private static String state="";

    static String status(Context c) {
        if (!Diary.prefs(c).getBoolean(ENABLED,false)) return "Passive Diagnose aus";
        if (!ActivityTransitions.allowed(c)) return "Berechtigung für körperliche Aktivität fehlt.";
        return state.isEmpty() ? "Bereit ab Aufzeichnungsstart" : state;
    }

    private static PendingIntent callback(Context c,int flags) {
        Intent intent=new Intent(c,ActivitySamples.class).setAction(ACTION);
        if (Build.VERSION.SDK_INT>=31) flags|=PendingIntent.FLAG_MUTABLE;
        return PendingIntent.getBroadcast(c, 641, intent, flags);
    }

    static void refresh(Context c) {
        if (!Diary.prefs(c).getBoolean(ENABLED,false) || !ActivityTransitions.allowed(c)
                || Tracking.until(c)<=System.currentTimeMillis()) {
            stop(c);
            return;
        }
        if (session!=null) return;
        SampleGate current=new SampleGate(SystemClock.elapsedRealtime());
        session=current;
        state="Passive Diagnose wird angemeldet …";
        try {
            // Google reserves Long.MAX_VALUE for piggybacking on other clients.
            // A finite 150 s request could itself wake the phone.
            ActivityRecognition.getClient(c.getApplicationContext())
                .requestActivityUpdates(Long.MAX_VALUE,callback(c,PendingIntent.FLAG_UPDATE_CURRENT))
                .addOnSuccessListener(ignored -> {
                    if (session==current) state="Passiv angemeldet · warte auf erste Meldung";
                }).addOnFailureListener(error -> failed(c,current));
        } catch (RuntimeException | LinkageError unavailable) { failed(c,current); }
    }

    private static void failed(Context c,SampleGate current) {
        if (session!=current) return;
        stop(c);
        state="Passive Diagnose nicht verfügbar. Google Play-Dienste und Berechtigung prüfen.";
    }

    static void stop(Context c) {
        session=null;
        state="";
        PendingIntent old=callback(c,PendingIntent.FLAG_NO_CREATE);
        if (old==null) return;
        try {
            ActivityRecognition.getClient(c.getApplicationContext()).removeActivityUpdates(old);
        } catch (RuntimeException | LinkageError unavailable) {
            // Revocation cannot interrupt regular tracking.
        } finally { old.cancel(); }
    }

    private static String key(int type) {
        switch(type) {
            case DetectedActivity.IN_VEHICLE: return "vehicle";
            case DetectedActivity.ON_BICYCLE: return "bike";
            case DetectedActivity.ON_FOOT: return "foot";
            case DetectedActivity.STILL: return "still";
            case DetectedActivity.UNKNOWN: return "unknown";
            case DetectedActivity.TILTING: return "tilt";
            case DetectedActivity.WALKING: return "walk";
            case DetectedActivity.RUNNING: return "run";
            default: return null;
        }
    }

    @Override public void onReceive(Context c,Intent intent) {
        if (!ACTION.equals(intent.getAction())) return;
        if (session==null || !Diary.prefs(c).getBoolean(ENABLED,false)
                || !ActivityTransitions.allowed(c) || Tracking.until(c)<=System.currentTimeMillis()) {
            stop(c);
            return;
        }
        try {
            ActivityRecognitionResult result=ActivityRecognitionResult.extractResult(intent);
            if (result==null) return;
            JSONObject scores=new JSONObject();
            for (DetectedActivity a:result.getProbableActivities()) {
                String name=key(a.getType());
                int score=a.getConfidence();
                if (name!=null && score>=0 && score<=100)
                    scores.put(name,Math.max(score,scores.optInt(name,-1)));
            }
            long when=result.getElapsedRealtimeMillis();
            if (scores.length()==0 || !session.accept(when,SystemClock.elapsedRealtime())) return;
            DetectedActivity top=result.getMostProbableActivity();
            String category=key(top.getType());
            if (category!=null) Tracking.trackSample(category,top.getConfidence(),when);
            new PowerDiagnostics(c.getApplicationContext()).record("activity_sample",when,scores);
            state="Passive Diagnose aktiv · letzte Meldung um "+
                android.text.format.DateFormat.getTimeFormat(c).format(new java.util.Date());
        } catch (JSONException | RuntimeException | LinkageError failure) {
            state="Aktivitätsmeldung konnte nicht verarbeitet werden.";
        }
    }
}
