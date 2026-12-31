package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.location.Location;
import android.os.Build;
import java.io.IOException;
import java.util.UUID;
import javax.crypto.SecretKey;
import org.json.JSONArray;
import org.json.JSONObject;

/** Append encrypted fixes to the existing outbox. Only closed tracks can leave the phone. */
final class TrackStore {
    static final String ID="track_id", START="track_start", END="track_until", STATUS="track_status";
    static final String FINISH_REASON="track_finish_reason", FINISH_AT="track_finish_at";
    private static final String CLOSED="finished_tracks";
    private final Context context;
    private final String id;
    private final long start;
    private long lastTime;
    private Location previous;
    private double distance;
    private int count;
    private int battery=-1;
    private long batteryAt;

    static boolean begin(Context c,long end) {
        long now=System.currentTimeMillis();
        SharedPreferences p=Diary.prefs(c);
        if (p.contains(ID)) return false;
        return p.edit().putString(ID,UUID.randomUUID().toString()).putLong(START,now)
            .putLong(END,end).remove(STATUS).remove(FINISH_REASON).remove(FINISH_AT).commit();
    }

    TrackStore(Context c) {
        context=c;
        SharedPreferences p=Diary.prefs(c);
        id=p.getString(ID,null);
        start=p.getLong(START,0);
        DiaryQueue q=DiaryQueue.get(c);
        count=q.count(kind(id));
        if (count>0) {
            try (Cursor cursor=q.getReadableDatabase().rawQuery(
                    "SELECT payload FROM pending WHERE kind=? ORDER BY seq DESC LIMIT 1",new String[]{kind(id)})) {
                if (cursor.moveToFirst()) {
                    JSONObject row=DiaryQueue.open(Store.trackKey(),kind(id),cursor.getBlob(0));
                    distance=row.getDouble("distance");
                    lastTime=row.getLong("recorded_at");
                }
            } catch (Exception failure) { error(); }
        }
    }

    private static String kind(String id) { return "track:"+id; }

    private void error() {
        Diary.prefs(context).edit().putString("error","Track konnte nicht vollständig gespeichert werden.").apply();
    }

    static int pending(Context c) { return DiaryQueue.get(c).count(CLOSED); }

    String progress() {
        return String.format(java.util.Locale.GERMANY,"%.2f km · %d Punkte",distance/1000,count);
    }

    void point(Location fix) {
        long time=fix.getTime();
        if (time<start || time-lastTime<1850 || time>Diary.prefs(context).getLong(END,0)
                || time>System.currentTimeMillis()+1000 || count>=10000) return;
        try {
            if (time-batteryAt>=60000) {
                battery=Diary.percent(Diary.readBattery(context));
                batteryAt=time;
                Diary.battery(context);
            }
            JSONObject row=new JSONObject().put("recorded_at",time)
                .put("latitude",Math.rint(fix.getLatitude()*1e7)/1e7)
                .put("longitude",Math.rint(fix.getLongitude()*1e7)/1e7);
            if (battery>=0) row.put("battery_percent",battery);
            if (fix.hasAccuracy() && Float.isFinite(fix.getAccuracy()))
                row.put("accuracy_m",Math.round(fix.getAccuracy()*10)/10d);
            if (Build.VERSION.SDK_INT>=34 && fix.hasMslAltitude() && Double.isFinite(fix.getMslAltitudeMeters()))
                row.put("altitude_m",Math.round(fix.getMslAltitudeMeters()*100)/100d);
            else if (fix.hasAltitude() && Double.isFinite(fix.getAltitude()))
                row.put("altitude_wgs84_m",Math.round(fix.getAltitude()*100)/100d);
            if (fix.hasVerticalAccuracy() && Float.isFinite(fix.getVerticalAccuracyMeters()))
                row.put("vertical_accuracy_m",Math.round(fix.getVerticalAccuracyMeters()*10)/10d);
            float step=previous==null ? 0 : previous.distanceTo(fix);
            boolean moved=previous==null || step>=Math.max(3,(previous.getAccuracy()+fix.getAccuracy())/2);
            double next=distance+(moved ? step : 0);
            row.put("distance",next);
            DiaryQueue q=DiaryQueue.get(context);
            q.getWritableDatabase().insertOrThrow("pending",null,q.seal(Store.trackKey(),kind(id),row));
            if (moved) previous=new Location(fix);
            distance=next;
            lastTime=time;
            count++;
        } catch (Exception failure) { error(); }
    }

    boolean finish(String reason,long until) {
        SharedPreferences p=Diary.prefs(context);
        try {
            // Record the cut before writing the outbox so an interrupted stop cannot restart GPS.
            if (!p.contains(FINISH_REASON)
                    && !p.edit().putString(FINISH_REASON,reason).putLong(FINISH_AT,until).commit()) {
                error();
                return false;
            }
            reason=p.getString(FINISH_REASON,reason);
            until=p.getLong(FINISH_AT,until);
            DiaryQueue q=DiaryQueue.get(context);
            SQLiteDatabase db=q.getWritableDatabase();
            long end=Math.max(start,until);
            // Commit the cut before upload. A candidate drive never becomes part of the GPX.
            JSONObject meta=new JSONObject().put("client_id",id).put("started_at",start)
                .put("ended_at",end).put("end_reason",reason);
            if (count>0) db.insertOrThrow("pending",null,q.seal(Store.trackKey(),CLOSED,meta));
            String result=count==0 ? "Beendet · kein GPS-Punkt" :
                "suspected_car".equals(reason) ? "Beendet · Autofahrt ohne Bluetooth vermutet" :
                "car".equals(reason) ? "Beendet · Fahrt im eigenen Fahrzeug erkannt" :
                "timeout".equals(reason) ? "Beendet · Zeit abgelaufen" : "Track beendet";
            if (!p.edit().remove(ID).remove(START).remove(END).remove(FINISH_REASON).remove(FINISH_AT)
                    .putString(STATUS,result).putBoolean("miss",true).commit()) {
                error();
                return false;
            }
            try {
                if (count>0 && new Store(context).canSync()) SyncJob.schedule(context);
            } catch (RuntimeException unavailable) {
                // Already queued. The next normal sync will retry.
            }
            return true;
        } catch (Exception failure) { error(); return false; }
    }

    interface Sender { JSONObject send(JSONObject body) throws Exception; }

    static void upload(Context c,Sender sender) throws Exception {
        SQLiteDatabase db=DiaryQueue.get(c).getWritableDatabase();
        SecretKey key=Store.trackKey();
        while (true) {
            JSONObject body;
            long seq;
            try (Cursor cur=db.rawQuery("SELECT seq,payload FROM pending WHERE kind=? ORDER BY seq LIMIT 1",
                    new String[]{CLOSED})) {
                if (!cur.moveToFirst()) return;
                seq=cur.getLong(0);
                body=DiaryQueue.open(key,CLOSED,cur.getBlob(1));
            }
            String kind=kind(body.getString("client_id"));
            JSONArray rows=new JSONArray();
            try (Cursor cur=db.rawQuery("SELECT payload FROM pending WHERE kind=? ORDER BY seq",new String[]{kind})) {
                while (cur.moveToNext()) {
                    JSONObject point=DiaryQueue.open(key,kind,cur.getBlob(0));
                    if (point.getLong("recorded_at")>body.getLong("ended_at")) break;
                    point.remove("distance");
                    rows.put(point);
                }
            }
            if (rows.length()>0 && sender.send(body.put("points",rows)).optLong("track_id",0)<=0)
                throw new IOException("Track nicht bestätigt");
            db.delete("pending","kind=? OR (kind=? AND seq=?)",new String[]{kind,CLOSED,Long.toString(seq)});
        }
    }
}
