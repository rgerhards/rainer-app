package net.gerhards.rainer.lunch;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.util.Base64;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;

import org.json.JSONArray;
import org.json.JSONObject;

/** Private, account-scoped scans. Only optimized pages ever reach disk. */
final class ReceiptQueue extends SQLiteOpenHelper {
    static final int MAX_PAGES = 6;
    static final int MAX_JPEG = 900_000;
    private static final String DRAFT = "draft", WAITING = "waiting", REJECTED = "rejected";
    private final String account;

    ReceiptQueue(Context context, String account) {
        super(context, "receipt-outbox-" + UUID.fromString(account) + ".db", null, 1);
        this.account = account;
    }

    @Override public void onConfigure(SQLiteDatabase db) {
        db.setForeignKeyConstraintsEnabled(true);
    }

    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE scans (id TEXT PRIMARY KEY, created INTEGER NOT NULL, state TEXT NOT NULL)");
        db.execSQL("CREATE UNIQUE INDEX one_draft ON scans(state) WHERE state='draft'");
        db.execSQL("CREATE TABLE pages (scan TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,"
                + " sequence INTEGER NOT NULL, jpeg BLOB NOT NULL, PRIMARY KEY (scan, sequence))");
    }

    @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        throw new IllegalStateException("Unbekannte Version der Belegablage");
    }

    static final class Scan {
        final String id, state;
        final long created;
        final int count;

        Scan(Cursor cursor) {
            id = cursor.getString(0);
            created = cursor.getLong(1);
            state = cursor.getString(2);
            count = cursor.getInt(3);
        }

        boolean draft() { return DRAFT.equals(state); }
        boolean rejected() { return REJECTED.equals(state); }
    }

    List<Scan> scans() {
        return scans(getReadableDatabase(), null);
    }

    private List<Scan> scans(SQLiteDatabase db, String state) {
        ArrayList<Scan> scans = new ArrayList<>();
        String filter = state == null ? "" : " WHERE state=?";
        try (Cursor rows = db.rawQuery("SELECT id, created, state, (SELECT count(*) FROM pages WHERE scan=id)"
                + " FROM scans" + filter + " ORDER BY created DESC", state == null ? null : new String[]{state})) {
            while (rows.moveToNext()) scans.add(new Scan(rows));
        }
        return scans;
    }

    void addPage(byte[] jpeg) throws Exception {
        if (jpeg.length == 0 || jpeg.length > MAX_JPEG) throw new IOException("Ungültige Bildgröße.");
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            List<Scan> drafts = scans(db, DRAFT);
            int position = 1;
            String id;
            if (drafts.isEmpty()) {
                id = UUID.randomUUID().toString();
                ContentValues scan = new ContentValues();
                scan.put("id", id);
                scan.put("created", System.currentTimeMillis());
                scan.put("state", DRAFT);
                db.insertOrThrow("scans", null, scan);
            } else {
                Scan draft = drafts.get(0);
                id = draft.id;
                position = draft.count + 1;
            }
            if (position > MAX_PAGES) throw new IOException("Bis zu sechs Seiten pro Bon.");
            ContentValues row = new ContentValues();
            row.put("scan", id);
            row.put("sequence", position);
            row.put("jpeg", seal(id, position, jpeg));
            db.insertOrThrow("pages", null, row);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    byte[] page(String id, int position) throws Exception {
        try (Cursor row = getReadableDatabase().query("pages", new String[]{"jpeg"},
                "scan=? AND sequence=?", new String[]{id, String.valueOf(position)}, null, null, null)) {
            if (!row.moveToFirst()) throw new IOException("Seite nicht mehr vorhanden.");
            byte[] blob = row.getBlob(0);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, Store.trackKey(), new GCMParameterSpec(128, blob, 0, 12));
            cipher.updateAAD(binding(id, position));
            return cipher.doFinal(blob, 12, blob.length - 12);
        }
    }

    private byte[] binding(String id, int position) {
        return ("receipt/" + account + "/" + id + "/" + position).getBytes(StandardCharsets.UTF_8);
    }

    private byte[] seal(String id, int position, byte[] jpeg) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, Store.trackKey());
        cipher.updateAAD(binding(id, position));
        byte[] encrypted = cipher.doFinal(jpeg);
        byte[] iv = cipher.getIV();
        return ByteBuffer.allocate(iv.length + encrypted.length).put(iv).put(encrypted).array();
    }

    void submit(String id) throws IOException {
        if (!transition(id, DRAFT, WAITING)) throw new IOException("Bon nicht mehr im Entwurf.");
    }

    void retry(String id) {
        transition(id, REJECTED, WAITING);
    }

    void discard(Scan scan) {
        clear(scan.id, scan.state);
    }

    void removeDraftPage(Scan scan, int position) throws Exception {
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            List<Scan> drafts = scans(db, DRAFT);
            if (drafts.isEmpty() || !drafts.get(0).id.equals(scan.id)) return;
            int count = drafts.get(0).count;
            if (count < 2 || position < 1 || position > count) throw new IOException("Ungültige Seite.");
            db.delete("pages", "scan=? AND sequence=?", new String[]{scan.id, String.valueOf(position)});
            // Sequence is authenticated, so reseal each page that moves.
            for (int i = position + 1; i <= count; i++) {
                ContentValues row = new ContentValues();
                row.put("sequence", i - 1);
                row.put("jpeg", seal(scan.id, i - 1, page(scan.id, i)));
                db.update("pages", row, "scan=? AND sequence=?", new String[]{scan.id, String.valueOf(i)});
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    private boolean transition(String id, String previous, String next) {
        ContentValues change = new ContentValues();
        change.put("state", next);
        return getWritableDatabase().update("scans", change, "id=? AND state=?", new String[]{id, previous}) == 1;
    }

    private void clear(String id, String state) {
        getWritableDatabase().delete("scans", "id=? AND state=?", new String[]{id, state});
    }

    interface Sender { JSONObject upload(JSONObject body) throws Exception; }

    // Store serializes senders with pairing changes and all other network operations.
    void drain(Sender sender, Runnable changed) throws Exception {
        List<Scan> pending = scans(getReadableDatabase(), WAITING);
        for (int i = pending.size() - 1; i >= 0; i--) {
            Scan scan = pending.get(i);
            JSONArray pages = new JSONArray();
            for (int page = 1; page <= scan.count; page++) {
                pages.put(Base64.encodeToString(page(scan.id, page), Base64.NO_WRAP));
            }
            try {
                JSONObject reply = sender.upload(new JSONObject().put("capture_id", scan.id).put("pages", pages));
                if (!scan.id.equalsIgnoreCase(reply.getString("capture_id"))
                        || reply.getLong("id") <= 0 || reply.getInt("page_count") != scan.count)
                    throw new IOException("Ungültige Empfangsbestätigung.");
                clear(scan.id, WAITING);
            } catch (Store.ApiError invalid) {
                if (invalid.code != 400 && invalid.code != 409 && invalid.code != 413 && invalid.code != 422)
                    throw invalid;
                transition(scan.id, WAITING, REJECTED);
            }
            changed.run();
        }
    }
}
