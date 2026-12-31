package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.media.MediaMetadataRetriever;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.UUID;
import org.json.JSONObject;

final class TaskVoiceCapture {
    static final int REQUEST_MICROPHONE = 14;
    private static final DateTimeFormatter DATE = DateTimeFormatter
            .ofPattern("dd.MM.yyyy 'um' HH:mm:ss", Locale.GERMANY).withZone(ZoneId.of("Europe/Berlin"));

    private final RemindersActivity activity;
    private final Store store;
    private final AppStyle style;
    private final LinearLayout card, recordings;
    private final TextView status;
    private final Button capture;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable timeLimit = this::stop;
    private final BroadcastReceiver profiles = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { render(); }
    };
    private MediaRecorder recorder;
    private RandomAccessFile output;
    private VoiceRecording active;
    private VoiceTaskReview review;
    private AlertDialog deleteConfirmation;
    private String message = "";
    private boolean busy;

    TaskVoiceCapture(RemindersActivity activity, Store store, AppStyle style, LinearLayout page) {
        this.activity = activity;
        this.store = store;
        this.style = style;
        card = style.card(page, "Sprachaufnahme für eine Aufgabe");
        status = style.text("", 15, AppStyle.MUTED, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        style.add(card, status, 5);
        capture = style.button("Aufnahme starten", true, view -> {
            if (recorder == null) requestCapture();
            else stop();
        });
        style.add(card, capture, 8);
        recordings = style.column();
        style.add(card, recordings, 0);
        IntentFilter filter = new IntentFilter(Store.PROFILE_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) activity.registerReceiver(profiles, filter, Context.RECEIVER_NOT_EXPORTED);
        else activity.registerReceiver(profiles, filter);
    }

    void render() {
        boolean available = store.module("tasks");
        card.setVisibility(available ? View.VISIBLE : View.GONE);
        boolean canRecord = available && store.canSync();
        if (!canRecord) {
            release();
            dismissDialogs();
            recordings.removeAllViews();
            capture.setVisibility(View.GONE);
            status.setText("Für Sprachaufnahmen ist eine neue Kopplung erforderlich.");
            return;
        }
        capture.setVisibility(View.VISIBLE);
        status.setText(message.isEmpty()
                ? "Bis zu 20 Sekunden. Jede Aufnahme wird lokal gespeichert und nur auf Wunsch gesendet." : message);
        capture.setText(recorder == null ? "Aufnahme starten" : "Aufnahme beenden");
        capture.setEnabled(!busy);
        recordings.removeAllViews();
        for (VoiceRecording recording : store.voiceRecordings()) {
            String date = DATE.format(Instant.ofEpochMilli(recording.recordedAt));
            LinearLayout row = style.card(recordings, "Aufnahme vom " + date);
            Button send = style.button("Zur Auswertung senden", true, view -> analyze(recording));
            send.setContentDescription("Aufnahme vom " + date + " zur Auswertung senden");
            send.setEnabled(!busy && recorder == null);
            style.add(row, send, 8);
            Button delete = style.button("Aufnahme löschen", false, view -> confirmDelete(recording));
            delete.setContentDescription("Aufnahme vom " + date + " löschen");
            delete.setEnabled(!busy && recorder == null);
            style.add(row, delete, 6);
        }
    }

    private void requestCapture() {
        if (!visible()) return;
        if (!activity.getPackageManager().hasSystemFeature(PackageManager.FEATURE_MICROPHONE)) {
            message = "Dieses Gerät hat kein Mikrofon.";
            render();
        } else if (activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            activity.requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQUEST_MICROPHONE);
        } else start();
    }

    void permissionResult(int[] grants) {
        if (grants.length > 0 && grants[0] == PackageManager.PERMISSION_GRANTED) start();
        else {
            message = "Erlaube den Mikrofonzugriff in den Android-Einstellungen, um aufzunehmen.";
            render();
        }
    }

    private void start() {
        if (active != null || busy || !visible()) return;
        File temporary = null;
        try {
            temporary = File.createTempFile("task-voice-", ".tmp", activity.getCacheDir());
            output = new RandomAccessFile(temporary, "rw");
            // MediaRecorder can seek through the descriptor while the file has no directory entry.
            if (!temporary.delete()) throw new IOException("Temporäre Datei konnte nicht geschützt werden.");
            MediaRecorder input = Build.VERSION.SDK_INT >= 31 ? new MediaRecorder(activity) : new MediaRecorder();
            recorder = input;
            input.setAudioSource(MediaRecorder.AudioSource.MIC);
            input.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            input.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            input.setAudioChannels(1);
            input.setAudioSamplingRate(16000);
            input.setAudioEncodingBitRate(32000);
            input.setOutputFile(output.getFD());
            input.setMaxDuration(VoiceRecording.MAX_MILLIS);
            input.setMaxFileSize(VoiceRecording.MAX_BYTES - 8192);
            input.setOnInfoListener((source, what, extra) -> {
                if (source == recorder && (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_DURATION_REACHED
                        || what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED)) stop();
            });
            input.setOnErrorListener((source, what, extra) -> {
                if (source != recorder) return;
                release();
                message = "Die Aufnahme wurde unterbrochen.";
                render();
            });
            input.prepare();
            active = new VoiceRecording(System.currentTimeMillis(), UUID.randomUUID());
            input.start();
            handler.postDelayed(timeLimit, VoiceRecording.MAX_MILLIS - 250);
            message = "Aufnahme läuft.";
        } catch (IOException | RuntimeException failure) {
            release();
            message = "Das Mikrofon konnte nicht gestartet werden.";
        } finally {
            if (temporary != null && temporary.exists()) temporary.delete();
        }
        render();
    }

    void stop() {
        if (recorder == null) return;
        handler.removeCallbacks(timeLimit);
        try {
            try { recorder.stop(); }
            catch (RuntimeException stopped) {
                // Automatic termination at a recording limit can race this call.
            }
            recorder.release();
            recorder = null;
            long size = output.length();
            if (size <= 0 || size > VoiceRecording.MAX_BYTES || !validDuration())
                throw new IOException("Keine verwertbare Aufnahme.");
            byte[] audio = new byte[(int) size];
            output.seek(0);
            output.readFully(audio);
            store.addVoiceRecording(active, audio);
            message = "Aufnahme auf diesem Gerät gespeichert.";
        } catch (Exception failure) {
            message = "Die Aufnahme konnte nicht gespeichert werden. Sprich etwas länger und versuche es erneut.";
        } finally {
            release();
        }
        render();
    }

    private boolean validDuration() throws IOException {
        MediaMetadataRetriever metadata = new MediaMetadataRetriever();
        try {
            metadata.setDataSource(output.getFD());
            String value = metadata.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
            long duration = value == null ? 0 : Long.parseLong(value);
            return duration > 0 && duration <= VoiceRecording.MAX_MILLIS
                    && "yes".equals(metadata.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO));
        } finally {
            metadata.release();
        }
    }

    private void release() {
        handler.removeCallbacks(timeLimit);
        if (recorder != null) {
            recorder.release();
            recorder = null;
        }
        if (output != null) {
            try { output.close(); }
            catch (IOException ignored) {}
            output = null;
        }
        active = null;
    }

    void close() {
        activity.unregisterReceiver(profiles);
        release();
        dismissDialogs();
    }

    private void dismissDialogs() {
        if (review != null) review.dismiss();
        if (deleteConfirmation != null) deleteConfirmation.dismiss();
    }

    private void confirmDelete(VoiceRecording recording) {
        deleteConfirmation = activity.secureDialog().setTitle("Aufnahme löschen?")
                .setMessage("Die Aufnahme wird von diesem Gerät gelöscht.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Löschen", (dialog, button) -> {
                    message = store.deleteVoiceRecording(recording) ? "Aufnahme gelöscht."
                            : "Die Aufnahme konnte nicht gelöscht werden.";
                    render();
                }).show();
    }

    private void analyze(VoiceRecording recording) {
        if (!visible()) return;
        busy = true;
        message = "Aufnahme wird ausgewertet …";
        render();
        new Thread(() -> {
            try {
                JSONObject result = store.analyzeVoiceRecording(recording);
                JSONObject draft = result.optJSONObject("draft");
                if (draft == null) throw new Store.ApiError(0, result.optString("error",
                        "Die Aufnahme konnte nicht ausgewertet werden."));
                activity.runOnUiThread(() -> {
                    busy = false;
                    message = "";
                    if (activity.isDestroyed()) return;
                    render();
                    if (!visible()) return;
                    review = new VoiceTaskReview(activity, style, result.optString("text"), draft,
                            (form, values) -> save(recording, form, values));
                });
            } catch (Exception failure) {
                activity.runOnUiThread(() -> {
                    busy = false;
                    message = error(failure, "Die Aufnahme konnte nicht ausgewertet werden.");
                    if (!activity.isDestroyed()) render();
                });
            }
        }, "task-voice-analysis").start();
    }

    private void save(VoiceRecording recording, VoiceTaskReview form, JSONObject values) {
        busy = true;
        render();
        new Thread(() -> {
            try {
                store.saveVoiceTask(recording, values);
                activity.runOnUiThread(() -> {
                    busy = false;
                    if (activity.isDestroyed()) return;
                    form.dismiss();
                    message = "Aufgabe gespeichert.";
                    render();
                });
            } catch (Exception failure) {
                activity.runOnUiThread(() -> {
                    busy = false;
                    if (activity.isDestroyed()) return;
                    form.failed(error(failure, "Die Aufgabe konnte nicht gespeichert werden."));
                    render();
                });
            }
        }, "task-voice-save").start();
    }

    private boolean visible() {
        return !activity.isFinishing() && !activity.isDestroyed() && activity.isAppUnlocked()
                && store.canSync() && store.module("tasks");
    }

    private static String error(Exception failure, String fallback) {
        return failure instanceof Store.ApiError ? failure.getMessage() : fallback;
    }
}
