package net.gerhards.rainer.lunch;

import android.Manifest;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.text.method.DigitsKeyListener;
import android.view.View;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.IOException;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.Iterator;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Photograph the scale or enter a reading, with explicit confirmation before queueing. */
public final class WeightActivity extends ModuleActivity {
    private static final int CAMERA_PERMISSION = 701;
    private static final int TAKE_PHOTO = 1;
    private static final String FRAMING = "Die kg-Anzeige mittig und möglichst gerade fotografieren.";
    private final BroadcastReceiver readings = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { renderReadings(); }
    };
    private AppStyle ui;
    private TextView previous, status, difference;
    private EditText input;
    private LinearLayout details, sync;
    private PreviousReading lastKnown;
    private Session session;
    private String capture;

    @Override String module() { return "health"; }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        Object retained = getLastNonConfigurationInstance();
        session = retained instanceof Session ? (Session) retained : new Session(getApplicationContext());
        if (saved != null && session.store.scope().equals(saved.getString("scope"))) {
            capture = saved.getString("capture");
        }
        ui = new AppStyle(this);
        LinearLayout page = ui.page("Gewicht erfassen");
        LinearLayout panel = ui.card(page, null);
        previous = ui.text("", 17, AppStyle.INK, true);
        status = ui.text("", 16, AppStyle.MUTED, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(panel, previous, 0);
        ui.add(panel, status, 8);
        details = ui.column();
        ui.add(panel, details, 0);
        sync = ui.card(page, null);
        sync.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        session.updated = this::render;
        render();
        if (!isFinishing()) session.refresh();
    }

    @Override protected void onStart() {
        super.onStart();
        IntentFilter filter = new IntentFilter(Store.WEIGHT_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(readings, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(readings, filter);
        renderReadings();
    }

    @Override protected void onStop() {
        unregisterReceiver(readings);
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle saved) {
        super.onSaveInstanceState(saved);
        rememberInput();
        saved.putString("capture", capture);
        saved.putString("scope", session.store.scope());
    }

    @Override public Object onRetainNonConfigurationInstance() { return session; }

    @Override protected void onDestroy() {
        session.updated = null;
        if (!isChangingConfigurations()) {
            Photo.clearCapture(this, capture);
            session.close();
        }
        super.onDestroy();
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code != CAMERA_PERMISSION) return;
        if (grants.length > 0 && grants[0] == PackageManager.PERMISSION_GRANTED) takePhoto();
        else {
            session.error = "Bitte den Kamerazugriff in den Android-Einstellungen erlauben oder das Gewicht von Hand eingeben.";
            render();
        }
    }

    private void takePhoto() {
        rememberInput();
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_PERMISSION);
            return;
        }
        if (capture != null) return;
        capture = Photo.captureName();
        startActivityForResult(new Intent(this, WeightCamera.class).putExtra("capture", capture), TAKE_PHOTO);
        render();
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent response) {
        super.onActivityResult(requestCode, resultCode, response);
        if (requestCode != TAKE_PHOTO) return;
        String name = capture;
        capture = null;
        if (resultCode == RESULT_OK && response != null && !isFinishing()) {
            session.prepare(name, response.getLongExtra("measuredAt", System.currentTimeMillis()));
        } else {
            Photo.clearCapture(this, name);
            if (response != null && response.hasExtra("error")) session.error = response.getStringExtra("error");
            render();
        }
    }

    private void rememberInput() {
        if (input != null) session.draft = input.getText().toString();
    }

    private void render() {
        input = null;
        difference = null;
        details.removeAllViews();
        renderReadings();
        if (!session.store.canSync()) {
            status.setText("Bitte das Gerät auf der Startseite erneut koppeln.");
            return;
        }
        if (capture != null) {
            status.setText("Kamera geöffnet …");
            return;
        }
        status.setText(session.error.isEmpty() ? session.phase.hint : session.error);
        switch (session.phase) {
            case READY:
                cameraButton("Foto aufnehmen", true);
                ui.add(details, ui.button("Gewicht von Hand eingeben", false,
                        v -> session.manual(System.currentTimeMillis())), 8);
                break;
            case REVIEW:
                review();
                break;
            case SAVED:
                ui.add(details, ui.button("Fertig", true, v -> finish()), 12);
                break;
            case READING:
            case SAVING:
                break;
        }
    }

    private void review() {
        if (session.preview != null) {
            ImageView image = new ImageView(this);
            image.setImageBitmap(session.reviewImage);
            image.setScaleType(ImageView.ScaleType.FIT_CENTER);
            image.setContentDescription("Foto der Waagenanzeige");
            LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, ui.dp(210));
            layout.topMargin = ui.dp(12);
            details.addView(image, layout);
            if (!session.recognizer.isEmpty()) {
                String zoomLabel = session.zoom == 1 ? "Anzeige vergrößern und erneut lesen" : "Ganzes Foto erneut lesen";
                ui.add(details, ui.button(zoomLabel, false, v -> {
                    rememberInput();
                    session.readPhoto(session.zoom == 1 ? 2 : 1);
                }), 8);
            }
        }
        input = new EditText(this);
        input.setId(View.generateViewId());
        input.setSaveEnabled(false);
        TextView label = ui.text("Gewicht in kg", 16, AppStyle.INK, true);
        label.setLabelFor(input.getId());
        ui.add(details, label, 12);
        input.setSingleLine(true);
        input.setKeyListener(DigitsKeyListener.getInstance("0123456789,."));
        input.setRawInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        input.setTextColor(AppStyle.INK);
        input.setTextSize(26);
        input.setMinHeight(ui.dp(48));
        input.setHint("z. B. 82,4");
        input.setText(session.draft);
        input.setSelectAllOnFocus(true);
        ui.add(details, input, 0);
        difference = ui.text("", 15, AppStyle.MUTED, false);
        ui.add(details, difference, 4);
        input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence value, int start, int before, int count) {
                renderDifference();
            }
            @Override public void afterTextChanged(Editable value) {}
        });
        renderDifference();
        ui.add(details, ui.button("Gewicht speichern", true, v -> {
            rememberInput();
            BigDecimal value = WeightValue.parse(session.draft);
            if (value == null) {
                input.setError("Bitte ein Gewicht zwischen 0,001 und 999,999 kg eingeben.");
                input.requestFocus();
                return;
            }
            session.save(value);
        }), 12);
        cameraButton("Neues Foto aufnehmen", false);
    }

    private void cameraButton(String label, boolean primary) {
        ui.add(details, ui.button(label, primary, v -> takePhoto()), 12);
    }

    private void renderReadings() {
        lastKnown = lastReading(session.store);
        previous.setText(lastKnown.label());
        renderDifference();
        // Only this panel is refreshed so incoming sync cannot overwrite an input in progress.
        sync.removeAllViews();
        JSONObject rows = session.store.weightOutbox();
        JSONObject latest = session.store.cachedWeight();
        sync.setVisibility(rows.length() == 0 && !latest.has("connected") ? View.GONE : View.VISIBLE);
        if (latest.has("connected") && !latest.optBoolean("connected")) {
            ui.add(sync, ui.text("Google Health ist noch nicht verbunden.", 15, AppStyle.MUTED, false), 0);
        } else if (latest.has("write_authorized") && !latest.optBoolean("write_authorized")) {
            ui.add(sync, ui.text("Google Health: Schreibzugriff lässt sich im Web freigeben.", 15, AppStyle.MUTED, false), 0);
        }
        int waiting = 0;
        for (Iterator<String> ids = rows.keys(); ids.hasNext();) {
            String id = ids.next();
            JSONObject row = rows.optJSONObject(id);
            if (!row.optBoolean("rejected")) {
                waiting++;
                continue;
            }
            ui.add(sync, ui.text("Nicht übernommen: " + reading(row), 15, AppStyle.INK, true), 8);
            ui.add(sync, ui.button("Vormerkung entfernen", false, v -> secureDialog()
                    .setMessage("Soll diese lokale Vormerkung entfernt werden?")
                    .setNegativeButton("Abbrechen", null)
                    .setPositiveButton("Entfernen", (dialog, which) -> session.discard(id))
                    .show()), 6);
        }
        if (waiting == 1) ui.add(sync, ui.text("1 Gewicht wartet auf den Abgleich.", 15, AppStyle.MUTED, false), 8);
        else if (waiting > 1) ui.add(sync, ui.text(waiting + " Gewichte warten auf den Abgleich.",
                15, AppStyle.MUTED, false), 8);
    }

    static String previousWeight(Store store) {
        return lastReading(store).label();
    }

    private void renderDifference() {
        if (input == null || difference == null) return;
        BigDecimal value = WeightValue.parse(input.getText().toString());
        BigDecimal old = WeightValue.parse(lastKnown.row.optString("kilograms"));
        if (value == null || old == null) {
            difference.setVisibility(View.GONE);
            return;
        }
        BigDecimal delta = value.subtract(old);
        boolean unusual = delta.abs().compareTo(BigDecimal.valueOf(3)) >= 0;
        difference.setTextColor(unusual ? AppStyle.AMBER : AppStyle.MUTED);
        String signed = (delta.signum() > 0 ? "+" : "") + WeightValue.display(delta);
        difference.setText(signed + " kg zur letzten Messung."
                + (unusual ? " Bitte prüfe besonders das Komma und die Einheit." : ""));
        difference.setVisibility(View.VISIBLE);
    }

    private static PreviousReading lastReading(Store store) {
        JSONObject latest = store.cachedWeight();
        Instant time = WeightValue.time(latest.optString("measured_at"));
        boolean local = false;
        JSONObject queued = store.weightOutbox();
        for (Iterator<String> ids = queued.keys(); ids.hasNext();) {
            JSONObject row = queued.optJSONObject(ids.next());
            Instant measured = WeightValue.time(row.optString("measured_at"));
            if (row.optBoolean("rejected") || measured == null || time != null && !measured.isAfter(time)) continue;
            latest = row;
            time = measured;
            local = true;
        }
        return new PreviousReading(latest, local);
    }

    private static final class PreviousReading {
        private final JSONObject row;
        private final boolean local;

        PreviousReading(JSONObject row, boolean local) {
            this.row = row;
            this.local = local;
        }

        String label() {
            String reading = reading(row);
            if (reading.isEmpty()) return "Letztes Gewicht noch nicht verfügbar";
            return "Letztes Gewicht: " + reading + (local ? " · Abgleich ausstehend" : "");
        }
    }

    private static String reading(JSONObject row) {
        BigDecimal value = WeightValue.parse(row.optString("kilograms"));
        Instant time = WeightValue.time(row.optString("measured_at"));
        if (value == null || time == null) return "";
        return WeightValue.display(value) + " kg · " + WeightValue.date(time);
    }

    private enum Phase {
        READY(FRAMING),
        READING("Waagenanzeige wird gelesen …"),
        REVIEW("Bitte den Wert prüfen und bei Bedarf korrigieren."),
        SAVING("Gewicht wird gespeichert …"),
        SAVED("Gewicht gespeichert. Der Abgleich erfolgt bei Verbindung zum Heimnetz oder VPN.");

        final String hint;
        Phase(String hint) { this.hint = hint; }
    }

    private static final class Session {
        final Context context;
        final Store store;
        final ExecutorService worker = Executors.newFixedThreadPool(2);
        final Handler main = new Handler(Looper.getMainLooper());
        final WeightOcr ocr = new WeightOcr();
        Phase phase = Phase.READY;
        Runnable updated;
        boolean closed, refreshed;
        String error = "", draft = "", id;
        long measuredAt;
        Bitmap preview, reviewImage;
        byte[] jpeg;
        String recognizer = "";
        int zoom = 1;

        Session(Context context) {
            this.context = context;
            store = new Store(context, true);
        }

        void refresh() {
            if (refreshed) return;
            refreshed = true;
            worker.execute(() -> {
                try { store.refreshWeight(); }
                catch (Exception offline) { /* A cached reading remains available. */ }
            });
        }

        void close() {
            closed = true;
            ocr.close();
            worker.shutdown();
            clearPhoto();
        }

        void show(Phase next, String message) {
            phase = next;
            error = message;
            if (updated != null) updated.run();
        }

        void deliver(Runnable event) {
            main.post(() -> {
                if (!closed) event.run();
            });
        }

        void manual(long measured) {
            id = UUID.randomUUID().toString();
            measuredAt = measured;
            draft = "";
            clearPhoto();
            show(Phase.REVIEW, "Bitte das Gewicht in kg eingeben.");
        }

        void prepare(String name, long measured) {
            id = UUID.randomUUID().toString();
            measuredAt = measured;
            draft = "";
            clearPhoto();
            show(Phase.READING, "");
            worker.execute(() -> {
                try {
                    byte[] photo = Photo.weightCameraJpeg(context, name);
                    Bitmap image = Photo.waterPreview(photo);
                    String script;
                    try { script = WeightOcr.script(context); }
                    catch (IOException unavailable) { script = ""; }
                    String bundled = script;
                    deliver(() -> {
                        preview = image;
                        jpeg = photo;
                        recognizer = bundled;
                        readPhoto(1);
                    });
                } catch (IOException | RuntimeException unreadable) {
                    deliver(() -> show(Phase.REVIEW, "Foto nicht lesbar. Bitte das Gewicht eingeben oder ein neues Foto aufnehmen."));
                } finally {
                    Photo.clearCapture(context, name);
                }
            });
        }

        private void clearPhoto() {
            preview = null;
            reviewImage = null;
            jpeg = null;
            recognizer = "";
        }

        void readPhoto(int nextZoom) {
            zoom = nextZoom;
            int width = preview.getWidth() / zoom, height = preview.getHeight() / zoom;
            reviewImage = zoom == 1 || width == 0 || height == 0 ? preview : Bitmap.createBitmap(preview,
                    (preview.getWidth() - width) / 2, (preview.getHeight() - height) / 2, width, height);
            if (recognizer.isEmpty()) recognized("");
            else {
                show(Phase.READING, "");
                ocr.start(context, jpeg, recognizer, zoom, this::recognized);
            }
        }

        void recognized(String reading) {
            BigDecimal value = WeightValue.parse(reading);
            if (value != null) draft = WeightValue.display(value);
            show(Phase.REVIEW, value == null ? "Gewicht nicht eindeutig erkannt. Bitte den Wert prüfen oder eingeben." : "");
        }

        void save(BigDecimal value) {
            String requestId = id;
            String timestamp = Instant.ofEpochMilli(measuredAt).toString();
            show(Phase.SAVING, "");
            worker.execute(() -> {
                try {
                    store.queueWeight(requestId, value.toPlainString(), timestamp);
                    deliver(() -> {
                        clearPhoto();
                        id = null;
                        draft = "";
                        show(Phase.SAVED, "");
                    });
                } catch (Exception failed) {
                    deliver(() -> show(Phase.REVIEW, "Gewicht konnte lokal nicht gespeichert werden. Bitte erneut versuchen."));
                }
            });
        }

        void discard(String id) {
            worker.execute(() -> {
                try {
                    store.discardRejectedWeight(id);
                } catch (Exception failed) {
                    deliver(() -> {
                        error = "Vormerkung konnte nicht entfernt werden.";
                        if (updated != null) updated.run();
                    });
                }
            });
        }
    }
}
