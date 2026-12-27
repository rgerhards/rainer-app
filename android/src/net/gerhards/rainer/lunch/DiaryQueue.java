package net.gerhards.rainer.lunch;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.DatabaseUtils;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONArray;
import org.json.JSONObject;

// Append a fix and its diagnostics atomically. Live GPS must not rewrite
// the entire offline history (or the meal/photo cache) for each callback.
final class DiaryQueue extends SQLiteOpenHelper {
    private static final java.util.Map<String, DiaryQueue> queues = new java.util.HashMap<>();
    static DiaryQueue get(Context c) {
        String scope = new Store(c).scope();
        synchronized (queues) {
            return queues.computeIfAbsent(scope, key -> new DiaryQueue(c.getApplicationContext(), key));
        }
    }

    private DiaryQueue(Context c,String scope) { super(c,"diary-outbox"+scope+".db",null,1); }
    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE pending (seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload BLOB NOT NULL)");
        db.execSQL("CREATE INDEX pending_kind ON pending(kind,seq)");
    }
    @Override public void onUpgrade(SQLiteDatabase db,int before,int after) {
        throw new IllegalStateException("Unbekannte Version der Messdaten");
    }

    int count(String kind) {
        return (int)DatabaseUtils.queryNumEntries(getReadableDatabase(),"pending","kind=?",new String[]{kind});
    }

    ContentValues seal(SecretKey key,String kind,JSONObject row) throws Exception {
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key);
        cipher.updateAAD(kind.getBytes(StandardCharsets.UTF_8));
        byte[] ciphertext=cipher.doFinal(row.toString().getBytes(StandardCharsets.UTF_8));
        byte[] iv=cipher.getIV();
        ContentValues values=new ContentValues();
        values.put("kind",kind);
        values.put("payload",ByteBuffer.allocate(iv.length+ciphertext.length).put(iv).put(ciphertext).array());
        return values;
    }

    void add(SecretKey key,JSONObject point,JSONObject measurement) throws Exception {
        ContentValues info=seal(key,"measurements",measurement);
        ContentValues fix=point==null?null:seal(key,"diary",point);
        SQLiteDatabase db=getWritableDatabase();
        db.beginTransaction();
        try {
            if (fix!=null) db.insertOrThrow("pending",null,fix);
            db.insertOrThrow("pending",null,info);
            db.setTransactionSuccessful();
        } finally { db.endTransaction(); }
    }

    void addEvent(SecretKey key, JSONObject event) throws Exception {
        getWritableDatabase().insertOrThrow("pending",null,seal(key,"events",event));
    }

    void addRest(SecretKey key, JSONObject rest) throws Exception {
        getWritableDatabase().insertOrThrow("pending",null,seal(key,"rests",rest));
    }

    static JSONObject open(SecretKey key,String kind,byte[] data) throws Exception {
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key,new GCMParameterSpec(128,data,0,12));
        cipher.updateAAD(kind.getBytes(StandardCharsets.UTF_8));
        return new JSONObject(new String(cipher.doFinal(data,12,data.length-12),StandardCharsets.UTF_8));
    }

    // Only read the outbox when opening the timeline. Do not retain any extra GPS history.
    JSONArray points(SecretKey key,long from,long to) throws Exception {
        JSONArray points=new JSONArray();
        try (Cursor cursor=getReadableDatabase().rawQuery(
                "SELECT payload FROM pending WHERE kind='diary' ORDER BY seq DESC",null)) {
            while (cursor.moveToNext()) {
                JSONObject row=open(key,"diary",cursor.getBlob(0));
                if (row.optLong("time")>=from && row.optLong("time")<to) points.put(row);
            }
        }
        return points;
    }

    interface Sender { JSONArray send(JSONArray rows) throws Exception; }

    void drain(SecretKey key,String kind,Sender sender) throws Exception {
        SQLiteDatabase db=getWritableDatabase();
        long limit=DatabaseUtils.longForQuery(db,"SELECT COALESCE(MAX(seq),0) FROM pending",null);
        while (true) {
            JSONArray rows=new JSONArray();
            Set<String> ids=new HashSet<>();
            long last=0;
            try (Cursor cursor=db.rawQuery("SELECT seq,payload FROM pending WHERE kind=? AND seq<=? ORDER BY seq LIMIT 100",
                    new String[]{kind,Long.toString(limit)})) {
                while (cursor.moveToNext()) {
                    last=cursor.getLong(0);
                    JSONObject row=open(key,kind,cursor.getBlob(1));
                    rows.put(row);
                    ids.add(row.getString("id"));
                }
            }
            if (rows.length()==0) return;
            JSONArray ack=sender.send(rows);
            if (ack.length()!=rows.length()) throw new IOException("Unvollständige Bestätigung");
            for (int i=0;i<ack.length();i++) {
                if (!ids.remove(ack.getString(i))) throw new IOException("Ungültige Bestätigung");
            }
            // Store.NETWORK serializes senders. Concurrent inserts always have a larger seq.
            db.delete("pending","kind=? AND seq<=?",new String[]{kind,Long.toString(last)});
        }
    }
}
