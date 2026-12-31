package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.drawable.Drawable;
import android.media.MediaMetadataRetriever;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.Chronometer;
import android.widget.EditText;
import android.widget.ImageButton;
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
    private static final int MAX_TEXT = 500;
    private static final DateTimeFormatter DATE = DateTimeFormatter
            .ofPattern("dd.MM.yyyy 'um' HH:mm:ss", Locale.GERMANY).withZone(ZoneId.of("Europe/Berlin"));

    private final RemindersActivity activity;
    private final Store store;
    private final AppStyle style;
    private final LinearLayout card, composer, recordings;
    private final TextView status;
    private final Chronometer elapsed;
    private final EditText input;
    private final ImageButton cancel, capture, send;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable timeLimit = () -> stop(Stop.LOCAL);
    private final Runnable keepDraft = this::persistDraft;
    private final BroadcastReceiver profiles = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { render(); }
    };
    private MediaRecorder recorder;
    private RandomAccessFile output;
    private VoiceRecording active;
    private VoiceRecording origin;
    private VoiceTaskReview review;
    private AlertDialog deleteConfirmation;
    private String message = "";
    private boolean busy, foreground, dictated, changingText, draftDirty;

    private enum Stop { LOCAL, TRANSCRIBE, EVALUATE }
    private enum Icon { MIC, STOP, SEND, CANCEL }

    TaskVoiceCapture(RemindersActivity activity, Store store, AppStyle style, LinearLayout page) {
        this.activity = activity;
        this.store = store;
        this.style = style;
        card = style.card(page, "Neue Aufgabe");
        composer = style.column();
        composer.setBackground(style.surface(AppStyle.CARD, 14, AppStyle.LINE));
        composer.setPadding(style.dp(12), style.dp(8), style.dp(8), style.dp(8));
        style.add(card, composer, 8);

        input = new EditText(activity);
        input.setHint("Aufgabe eingeben oder diktieren");
        input.setTextColor(AppStyle.INK);
        input.setHintTextColor(AppStyle.MUTED);
        input.setTextSize(17);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
                | InputType.TYPE_TEXT_FLAG_MULTI_LINE);
        input.setMinLines(2);
        input.setMaxLines(5);
        input.setGravity(Gravity.TOP | Gravity.START);
        input.setBackground(null);
        input.setPadding(0, 0, style.dp(4), 0);
        style.add(composer, input, 0);
        restoreDraft();

        LinearLayout actions = new LinearLayout(activity);
        actions.setGravity(Gravity.END);
        cancel = iconButton("Diktat verwerfen", Icon.CANCEL, false, view -> cancelRecording());
        cancel.setVisibility(View.GONE);
        LinearLayout.LayoutParams cancelSize = new LinearLayout.LayoutParams(style.dp(52), style.dp(52));
        cancelSize.setMarginEnd(style.dp(8));
        actions.addView(cancel, cancelSize);
        capture = iconButton("Diktat starten", Icon.MIC, false, view -> {
            if (recorder == null) requestCapture();
            else stop(Stop.TRANSCRIBE);
        });
        actions.addView(capture, new LinearLayout.LayoutParams(style.dp(52), style.dp(52)));
        send = iconButton("Zur Prüfung senden", Icon.SEND, true, view -> submit());
        LinearLayout.LayoutParams sendSize = new LinearLayout.LayoutParams(style.dp(52), style.dp(52));
        sendSize.setMarginStart(style.dp(8));
        actions.addView(send, sendSize);
        style.add(composer, actions, 8);

        status = style.text("", 15, AppStyle.MUTED, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        style.add(card, status, 6);
        elapsed = new Chronometer(activity);
        elapsed.setTextColor(AppStyle.MUTED);
        elapsed.setTextSize(15);
        elapsed.setFormat("Aufnahmezeit %s");
        elapsed.setVisibility(View.GONE);
        style.add(card, elapsed, 2);
        recordings = style.column();
        style.add(card, recordings, 0);
        input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence value, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable value) { changed(); }
        });
        IntentFilter filter = new IntentFilter(Store.PROFILE_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) activity.registerReceiver(profiles, filter, Context.RECEIVER_NOT_EXPORTED);
        else activity.registerReceiver(profiles, filter);
    }

    void resume() {
        foreground = true;
        render();
    }

    void pause() {
        foreground = false;
        stop(Stop.LOCAL);
        persistDraft();
    }

    private void render() {
        boolean available = store.module("tasks");
        card.setVisibility(available ? View.VISIBLE : View.GONE);
        boolean canRecord = available && store.canSync();
        if (!canRecord) {
            release();
            dismissDialogs();
            clearComposer();
            recordings.removeAllViews();
            composer.setVisibility(View.GONE);
            status.setText("Für den Aufgabenentwurf ist eine neue Kopplung erforderlich.");
            return;
        }
        composer.setVisibility(View.VISIBLE);
        input.setEnabled(!busy);
        updateActions();
        recordings.removeAllViews();
        for (VoiceRecording recording : store.voiceRecordings()) {
            String date = DATE.format(Instant.ofEpochMilli(recording.recordedAt));
            LinearLayout row = style.card(recordings, "Aufnahme vom " + date);
            Button send = style.button("Zur Auswertung senden", true, view -> propose(recording, recording, ""));
            send.setContentDescription("Aufnahme vom " + date + " zur Auswertung senden");
            send.setEnabled(!busy && recorder == null);
            style.add(row, send, 8);
            Button copy = style.button("Diktat in Text übernehmen", false, view -> transcribe(recording, false));
            copy.setContentDescription("Aufnahme vom " + date + " in Text übernehmen");
            copy.setEnabled(!busy && recorder == null);
            style.add(row, copy, 6);
            Button delete = style.button("Aufnahme löschen", false, view -> confirmDelete(recording));
            delete.setContentDescription("Aufnahme vom " + date + " löschen");
            delete.setEnabled(!busy && recorder == null);
            style.add(row, delete, 6);
        }
    }

    private ImageButton iconButton(String description, Icon icon, boolean primary, View.OnClickListener action) {
        ImageButton button = new ImageButton(activity);
        button.setContentDescription(description);
        button.setTooltipText(description);
        button.setImageDrawable(new ComposerIcon(icon, primary ? AppStyle.CARD : AppStyle.GREEN));
        button.setBackground(style.ripple(primary ? AppStyle.GREEN : AppStyle.MINT, 26, 0));
        button.setPadding(style.dp(12), style.dp(12), style.dp(12), style.dp(12));
        button.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
        button.setOnClickListener(action);
        button.setFocusable(true);
        return button;
    }

    private void updateActions() {
        boolean recording = recorder != null;
        cancel.setVisibility(recording ? View.VISIBLE : View.GONE);
        elapsed.setVisibility(recording ? View.VISIBLE : View.GONE);
        String label = recording ? "Diktat beenden" : "Diktat starten";
        if (!label.contentEquals(capture.getContentDescription())) {
            capture.setContentDescription(label);
            capture.setTooltipText(label);
            capture.setImageDrawable(new ComposerIcon(recording ? Icon.STOP : Icon.MIC,
                    recording ? AppStyle.AMBER : AppStyle.GREEN));
            capture.setBackground(style.ripple(recording ? AppStyle.AMBER_PAPER : AppStyle.MINT, 26, 0));
        }
        capture.setEnabled(!busy);
        capture.setImageAlpha(busy ? 120 : 255);
        send.setEnabled(!busy && (recording || !text().isEmpty()));
        send.setImageAlpha(send.isEnabled() ? 255 : 120);
        String help = "Experimentelles Diktat. Beim Stoppen wird die Aufnahme online verschriftlicht. "
                + "Offline bleibt sie auf diesem Gerät.";
        String value = message.isEmpty() ? help : message;
        if (!value.contentEquals(status.getText())) status.setText(value);
    }

    private String text() { return input.getText().toString().trim(); }

    private void restoreDraft() {
        JSONObject saved = store.voiceComposer();
        String text = saved.optString("text");
        if (text.isEmpty()) return;
        try {
            long recordedAt = saved.getLong("recorded_at");
            origin = new VoiceRecording(recordedAt, UUID.fromString(saved.getString("id")));
            dictated = saved.optBoolean("dictated");
            input.setText(text);
            input.setSelection(input.length());
        } catch (Exception invalid) {
            origin = null;
            dictated = false;
        }
    }

    private void changed() {
        if (changingText) return;
        if (text().isEmpty()) {
            origin = null;
            dictated = false;
        } else if (origin == null) {
            origin = new VoiceRecording(System.currentTimeMillis(), UUID.randomUUID());
        }
        if (!busy && recorder == null) message = "";
        draftDirty = true;
        handler.removeCallbacks(keepDraft);
        handler.postDelayed(keepDraft, 400);
        updateActions();
    }

    private void clearComposer() {
        handler.removeCallbacks(keepDraft);
        changingText = true;
        input.setText("");
        changingText = false;
        origin = null;
        dictated = false;
        draftDirty = false;
    }

    private boolean persistDraft() {
        handler.removeCallbacks(keepDraft);
        if (!draftDirty) return true;
        try {
            store.voiceComposer(draft(input.getText().toString(), origin, dictated));
            draftDirty = false;
            return true;
        } catch (Exception failure) {
            message = "Der Entwurf konnte nicht auf diesem Gerät gespeichert werden.";
            render();
            return false;
        }
    }

    private static JSONObject draft(String text, VoiceRecording origin, boolean dictated) throws Exception {
        return origin == null ? null : new JSONObject().put("text", text).put("id", origin.id.toString())
                .put("recorded_at", origin.recordedAt).put("dictated", dictated);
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
                        || what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED)) stop(Stop.LOCAL);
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
            elapsed.setBase(SystemClock.elapsedRealtime());
            elapsed.start();
            handler.postDelayed(timeLimit, VoiceRecording.MAX_MILLIS - 250);
            message = "Diktat läuft · bis zu 20 Sekunden.";
        } catch (IOException | RuntimeException failure) {
            release();
            message = "Das Mikrofon konnte nicht gestartet werden.";
        } finally {
            if (temporary != null && temporary.exists()) temporary.delete();
        }
        render();
    }

    private void stop(Stop action) {
        if (recorder == null) return;
        VoiceRecording finished = finishRecording();
        if (finished == null || action == Stop.LOCAL) return;
        if (!SyncJob.reachable(activity)) return;
        if (action == Stop.TRANSCRIBE || !text().isEmpty()) transcribe(finished, action == Stop.EVALUATE);
        else propose(finished, finished, "");
    }

    private void cancelRecording() {
        if (recorder == null) return;
        release();
        message = "Diktat verworfen.";
        render();
    }

    private VoiceRecording finishRecording() {
        VoiceRecording finished = active;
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
            finished = null;
            message = "Die Aufnahme konnte nicht gespeichert werden. Sprich etwas länger und versuche es erneut.";
        } finally {
            release();
        }
        render();
        return finished;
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
        elapsed.stop();
        elapsed.setVisibility(View.GONE);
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
        handler.removeCallbacks(keepDraft);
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

    private void submit() {
        if (!visible() || busy) return;
        InputMethodManager keyboard = activity.getSystemService(InputMethodManager.class);
        if (keyboard != null) keyboard.hideSoftInputFromWindow(input.getWindowToken(), 0);
        if (recorder != null) {
            stop(Stop.EVALUATE);
        } else if (origin != null && !text().isEmpty() && persistDraft()) {
            propose(origin, null, text());
        }
    }

    private void transcribe(VoiceRecording recording, boolean evaluateAfter) {
        if (!visible() || busy) return;
        busy = true;
        message = "Diktat wird in Text umgewandelt …";
        render();
        new Thread(() -> {
            try {
                JSONObject result = store.voiceRecording(recording, true);
                String transcript = result.isNull("text") ? "" : result.optString("text").trim();
                if (transcript.isEmpty()) throw new Store.ApiError(0,
                        result.optString("error", "Im Diktat wurde kein Text erkannt. Die Aufnahme bleibt gespeichert."));
                activity.runOnUiThread(() -> applyTranscript(recording, transcript, evaluateAfter));
            } catch (Exception failure) {
                activity.runOnUiThread(() -> {
                    busy = false;
                    if (activity.isDestroyed()) return;
                    message = error(failure, "Das Diktat konnte nicht übernommen werden. Die Aufnahme bleibt gespeichert.");
                    render();
                });
            }
        }, "task-voice-transcription").start();
    }

    private void applyTranscript(VoiceRecording recording, String transcript, boolean evaluateAfter) {
        busy = false;
        if (activity.isDestroyed()) return;
        if (!visible()) {
            render();
            return;
        }
        String text = text();
        String combined = text.isEmpty() ? transcript : text + "\n" + transcript;
        VoiceRecording source = dictated && origin != null ? origin : recording;
        try {
            // Commit the combined text before removing its source audio.
            store.voiceComposer(draft(combined, source, true));
        } catch (Exception failure) {
            message = "Der Text konnte nicht gespeichert werden. Die Aufnahme bleibt gespeichert.";
            render();
            return;
        }
        changingText = true;
        input.setText(combined);
        input.setSelection(input.length());
        changingText = false;
        draftDirty = false;
        origin = source;
        dictated = true;
        boolean removed = store.deleteVoiceRecording(recording);
        message = removed ? "Diktat in den Text übernommen."
                : "Diktat übernommen. Die gespeicherte Aufnahme konnte nicht gelöscht werden.";
        render();
        if (evaluateAfter && foreground) propose(origin, null, combined);
    }

    private void propose(VoiceRecording source, VoiceRecording recording, String text) {
        if (!visible()) return;
        if (recording == null && text.codePointCount(0, text.length()) > MAX_TEXT) {
            message = "Kürze den Text vor dem Senden auf höchstens 500 Zeichen.";
            render();
            return;
        }
        busy = true;
        message = "Aufgabenvorschlag wird erstellt …";
        render();
        new Thread(() -> {
            try {
                JSONObject result = recording == null ? store.analyzeVoiceText(text, source.recordedAt)
                        : store.voiceRecording(recording, false);
                JSONObject proposal = result.optJSONObject("draft");
                if (proposal == null) throw new Store.ApiError(0, result.optString("error",
                        "Ein Aufgabenvorschlag konnte nicht erstellt werden."));
                activity.runOnUiThread(() -> {
                    busy = false;
                    message = "";
                    if (activity.isDestroyed()) return;
                    render();
                    if (!visible()) return;
                    review = new VoiceTaskReview(activity, style, result.optString("text", text), proposal,
                            (form, values) -> save(source.id, recording, form, values));
                });
            } catch (Exception failure) {
                activity.runOnUiThread(() -> {
                    busy = false;
                    message = error(failure, "Ein Aufgabenvorschlag konnte nicht erstellt werden.");
                    if (!activity.isDestroyed()) render();
                });
            }
        }, "task-voice-analysis").start();
    }

    private void save(UUID id, VoiceRecording recording, VoiceTaskReview form, JSONObject values) {
        busy = true;
        render();
        new Thread(() -> {
            try {
                store.saveVoiceTask(id, recording, values);
                activity.runOnUiThread(() -> {
                    busy = false;
                    if (activity.isDestroyed()) return;
                    form.dismiss();
                    if (recording == null && origin != null && id.equals(origin.id)) clearComposer();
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

    private static final class ComposerIcon extends Drawable {
        private final Icon icon;
        private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);

        ComposerIcon(Icon icon, int color) {
            this.icon = icon;
            pen.setColor(color);
            pen.setStrokeCap(Paint.Cap.ROUND);
            pen.setStrokeJoin(Paint.Join.ROUND);
            pen.setStrokeWidth(1.9f);
        }

        @Override public int getIntrinsicWidth() { return 24; }
        @Override public int getIntrinsicHeight() { return 24; }

        @Override public void draw(Canvas canvas) {
            canvas.save();
            canvas.translate(getBounds().left, getBounds().top);
            canvas.scale(getBounds().width() / 24f, getBounds().height() / 24f);
            pen.setStyle(Paint.Style.STROKE);
            switch (icon) {
                case MIC:
                    canvas.drawRoundRect(9, 3, 15, 14, 3, 3, pen);
                    canvas.drawArc(6, 6, 18, 18, 0, 180, false, pen);
                    canvas.drawLine(12, 18, 12, 21, pen);
                    canvas.drawLine(9, 21, 15, 21, pen);
                    break;
                case STOP:
                    pen.setStyle(Paint.Style.FILL);
                    canvas.drawRoundRect(6, 6, 18, 18, 2, 2, pen);
                    break;
                case SEND:
                    canvas.drawLine(12, 19, 12, 5, pen);
                    canvas.drawLine(12, 5, 6, 11, pen);
                    canvas.drawLine(12, 5, 18, 11, pen);
                    break;
                case CANCEL:
                    canvas.drawLine(6, 6, 18, 18, pen);
                    canvas.drawLine(18, 6, 6, 18, pen);
                    break;
            }
            canvas.restore();
        }

        @Override public void setAlpha(int alpha) { pen.setAlpha(alpha); invalidateSelf(); }
        @Override public void setColorFilter(ColorFilter filter) { pen.setColorFilter(filter); invalidateSelf(); }
        @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
    }
}
