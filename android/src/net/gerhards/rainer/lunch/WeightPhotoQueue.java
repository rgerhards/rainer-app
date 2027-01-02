package net.gerhards.rainer.lunch;

import android.content.Context;
import android.util.AtomicFile;
import android.util.Base64;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Arrays;
import java.util.UUID;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;

import org.json.JSONObject;

/** Separate encrypted files keep diagnostic JPEGs out of the weight outbox. */
final class WeightPhotoQueue {
    private static final Object LOCK = new Object();
    private final File folder;
    private final String account;

    WeightPhotoQueue(Context context, String account) {
        this.account = UUID.fromString(account).toString();
        folder = new File(root(context), this.account);
    }

    private static File root(Context context) {
        return new File(context.getNoBackupFilesDir(), "weight-diagnostics");
    }

    static void prune(Context context) {
        synchronized (LOCK) {
            File[] accounts = root(context).listFiles();
            if (accounts == null) return;
            long now = System.currentTimeMillis();
            for (File account : accounts) {
                File[] files = account.listFiles();
                if (files == null) continue;
                for (File file : files) {
                    if (file.getName().endsWith(".enc") && file.lastModified() <= now)
                        new AtomicFile(file).delete();
                    else if (file.getName().endsWith(".enc.new") && file.lastModified() <= now)
                        file.delete();
                }
            }
        }
    }

    void put(String id, Instant measuredAt, byte[] jpeg, JSONObject analysis, String confirmed) throws Exception {
        String detected = analysis.optString("detected");
        boolean success = !confirmed.isEmpty() && !detected.isEmpty()
                && WeightValue.parse(confirmed).compareTo(WeightValue.parse(detected)) == 0;
        long expiry = measuredAt.plus(success ? 3 : 30, ChronoUnit.DAYS).toEpochMilli();
        if (expiry <= System.currentTimeMillis()) return;
        JSONObject body = new JSONObject().put("client_id", id).put("measured_at", measuredAt.toString())
                .put("photo", Base64.encodeToString(jpeg, Base64.NO_WRAP)).put("detected", detected)
                .put("confirmed", confirmed).put("crop", analysis.opt("crop")).put("version", "2")
                .put("reason", analysis.optString("reason"));
        File path = new File(folder, UUID.fromString(id) + ".enc");
        synchronized (LOCK) {
            if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("Fotoablage fehlt.");
            Cipher cipher = cipher(path, null);
            byte[] data = cipher.doFinal(body.toString().getBytes(StandardCharsets.UTF_8));
            AtomicFile file = new AtomicFile(path);
            FileOutputStream out = file.startWrite();
            try {
                out.write(cipher.getIV());
                out.write(data);
                file.finishWrite(out);
            } catch (IOException failure) {
                file.failWrite(out);
                throw failure;
            }
            // Use the file timestamp as an expiry so cleanup also works for parked accounts.
            if (!path.setLastModified(expiry)) {
                file.delete();
                throw new IOException("Fotoablauf konnte nicht gespeichert werden.");
            }
        }
    }

    private Cipher cipher(File file, byte[] seal) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        if (seal == null) cipher.init(Cipher.ENCRYPT_MODE, Store.trackKey());
        else cipher.init(Cipher.DECRYPT_MODE, Store.trackKey(), new GCMParameterSpec(128, seal, 0, 12));
        cipher.updateAAD(("weight-photo/" + account + "/" + file.getName()).getBytes(StandardCharsets.UTF_8));
        return cipher;
    }

    interface Sender { JSONObject upload(JSONObject body) throws Exception; }

    void drain(Sender sender) throws Exception {
        File[] paths = folder.listFiles((dir, name) -> name.endsWith(".enc"));
        if (paths == null) return;
        for (File path : paths) {
            AtomicFile file = new AtomicFile(path);
            byte[] seal;
            synchronized (LOCK) {
                if (!path.exists()) continue;
                if (path.lastModified() <= System.currentTimeMillis()) {
                    file.delete();
                    continue;
                }
                seal = file.readFully();
            }
            try {
                byte[] json = cipher(path, seal).doFinal(seal, 12, seal.length - 12);
                if (!sender.upload(new JSONObject(new String(json, StandardCharsets.UTF_8))).getBoolean("saved"))
                    throw new IOException("Ungültige Foto-Empfangsbestätigung.");
            } catch (Store.ApiError invalid) {
                if (invalid.code != 400 && invalid.code != 409 && invalid.code != 413) throw invalid;
            } catch (javax.crypto.BadPaddingException | IllegalArgumentException corrupt) {
                // An unreadable diagnostic file must not block other photos.
            }
            synchronized (LOCK) {
                if (path.exists() && Arrays.equals(seal, file.readFully())) file.delete();
            }
        }
    }
}
