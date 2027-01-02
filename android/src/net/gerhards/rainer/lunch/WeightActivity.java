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
import org.json.JSONException;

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
    static final String FRAMING = "Du kannst die ganze Waage im Stehen oder die kg-Anzeige aus der Nähe fotografieren. Halte die Anzeige möglichst gerade.";
    private static final String PHOTO_PRIVACY = "Waagenfotos werden zur Verbesserung der Erkennung befristet gespeichert: "
            + "Fehlversuche und Korrekturen 30 Tage, bestätigte Treffer 3 Tage. Die Fotos kannst du im Web verwalten und löschen.";
    private final BroadcastReceiver readings = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { renderReadings(); }
    };
    private AppStyle ui;
    private TextView previous, status, calculation, difference;
    private EditText input;
    private LinearLayout details, sync;
    private PreviousReading lastKnown;
    private int reviewTare;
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
        calculation = null;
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
                ui.add(details, ui.text(PHOTO_PRIVACY, 15, AppStyle.MUTED, false), 8);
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
        TextView label = ui.text("Waagenanzeige in kg", 16, AppStyle.INK, true);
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
        calculation = ui.text("", 16, AppStyle.INK, true);
        ui.add(details, calculation, 6);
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
            if (WeightValue.net(value, reviewTare).signum() <= 0) {
                input.setError("Die Waagenanzeige muss größer als der Abzug sein.");
                input.requestFocus();
                return;
            }
            session.save(value, reviewTare);
        }), 12);
        cameraButton("Neues Foto aufnehmen", false);
    }

    private void cameraButton(String label, boolean primary) {
        ui.add(details, ui.button(label, primary, v -> takePhoto()), 12);
    }

    private void renderReadings() {
        lastKnown = lastReading(session.store);
        previous.setText(lastKnown.label());
        reviewTare = session.store.weightTare();
        renderDifference();
        // Only this panel is refreshed so incoming sync cannot overwrite an input in progress.
        sync.removeAllViews();
        JSONObject rows = session.store.weightOutbox();
        JSONObject latest = session.store.cachedWeight();
        sync.setVisibility(session.store.canSync() ? View.VISIBLE : View.GONE);
        JSONObject change = session.store.weightTareChange();
        ui.add(sync, ui.button("Tara ändern · " + reviewTare + " g", false, v -> editTare()), 0);
        if (change.optBoolean("conflict")) {
            ui.add(sync, ui.text("Die Tara wurde im Web oder auf einem anderen Gerät geändert. "
                    + "Du kannst deinen vorgemerkten Abzug von " + change.optInt("tare_grams")
                    + " g prüfen und erneut speichern.", 15, AppStyle.AMBER, false), 8);
            ui.add(sync, ui.button("Tara vom Server behalten", false, v -> {
                try { session.store.discardWeightTare(change.optString("id")); }
                catch (Exception failed) { status.setText("Die Vormerkung konnte nicht entfernt werden."); }
            }), 6);
        } else if (change.has("id")) {
            ui.add(sync, ui.text("Die Tara wartet auf den Abgleich.", 15, AppStyle.MUTED, false), 8);
        }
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
            ui.add(sync, ui.text("Nicht übernommen: " + reading(row, true), 15, AppStyle.INK, true), 8);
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

    private void editTare() {
        JSONObject change = session.store.weightTareChange();
        long version = session.store.cachedWeight().optLong("tare_version", 0);
        EditText grams = new EditText(this);
        grams.setId(View.generateViewId());
        grams.setSaveEnabled(false);
        grams.setSingleLine(true);
        grams.setInputType(InputType.TYPE_CLASS_NUMBER);
        grams.setText(Integer.toString(change.optInt("tare_grams", reviewTare)));
        grams.setSelectAllOnFocus(true);
        LinearLayout form = ui.column();
        form.setPadding(ui.dp(24), ui.dp(8), ui.dp(24), 0);
        TextView label = ui.text("Abzug für Handy und Schlafanzug in Gramm", 16, AppStyle.INK, false);
        label.setLabelFor(grams.getId());
        ui.add(form, label, 0);
        ui.add(form, grams, 4);
        android.app.AlertDialog dialog = secureDialog().setTitle("Tara einstellen")
                .setView(form).setNegativeButton("Abbrechen", null).setPositiveButton("Speichern", null).show();
        dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            int amount = WeightValue.tare(grams.getText().toString());
            if (amount < 0) {
                grams.setError("Bitte einen Wert von 0 bis 9.999 g eingeben.");
                return;
            }
            try {
                session.store.queueWeightTare(amount, version, change.optString("id"));
                dialog.dismiss();
                renderReadings();
            } catch (Exception failed) {
                dialog.dismiss();
                status.setText("Die Tara konnte nicht gespeichert werden. Bitte öffne die Einstellung erneut.");
            }
        });
    }

    static String previousWeight(Store store) {
        return lastReading(store).label();
    }

    private void renderDifference() {
        if (input == null || difference == null) return;
        BigDecimal raw = WeightValue.parse(input.getText().toString());
        BigDecimal value = raw == null ? null : WeightValue.net(raw, reviewTare);
        calculation.setText(raw == null ? "Abzug: " + reviewTare + " g"
                : WeightValue.display(raw) + " kg − " + reviewTare + " g = "
                + WeightValue.display(value) + " kg netto");
        BigDecimal old = readingValue(lastKnown.row, lastKnown.local);
        if (value == null || value.signum() <= 0 || old == null) {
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
            String reading = reading(row, local);
            if (reading.isEmpty()) return "Letztes Gewicht noch nicht verfügbar";
            return "Letztes Gewicht: " + reading + (local ? " · Abgleich ausstehend" : "");
        }
    }

    private static BigDecimal readingValue(JSONObject row, boolean queued) {
        BigDecimal value = WeightValue.parse(row.optString("kilograms"));
        return value != null && queued ? WeightValue.net(value, row.optInt("tare_grams", 0)) : value;
    }

    private static String reading(JSONObject row, boolean queued) {
        BigDecimal value = readingValue(row, queued);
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
        final ExecutorService diagnostics = Executors.newSingleThreadExecutor();
        final Handler main = new Handler(Looper.getMainLooper());
        final WeightOcr ocr = new WeightOcr();
        Phase phase = Phase.READY;
        Runnable updated;
        boolean closed, refreshed;
        String error = "", draft = "", id;
        long measuredAt;
        Bitmap preview, reviewImage;
        byte[] jpeg;
        JSONObject analysis;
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
            diagnostics.shutdown();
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
            String photoId = id;
            worker.execute(() -> {
                try {
                    byte[] photo = Photo.weightCameraJpeg(context, name);
                    putDiagnostic(photoId, measured, photo, analysis("", "Erkennung nicht abgeschlossen."), "");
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
            analysis = null;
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
            JSONObject result;
            try { result = new JSONObject(reading); }
            catch (JSONException unavailable) { result = new JSONObject(); }
            BigDecimal value = WeightValue.parse(result.optString("value"));
            String reason = result.optString("reason", "Erkennung nicht verfügbar.");
            analysis = analysis(value == null ? "" : value.toPlainString(), reason);
            try {
                if (result.optJSONArray("crop") != null) analysis.put("crop", result.optJSONArray("crop"));
            } catch (JSONException invalid) { throw new IllegalStateException(invalid); }
            queueDiagnostic("");
            if (value != null) draft = WeightValue.display(value);
            show(Phase.REVIEW, value == null ? "Gewicht nicht eindeutig erkannt. Bitte den Wert prüfen oder eingeben." : "");
        }

        private static JSONObject analysis(String detected, String reason) {
            try {
                return new JSONObject().put("detected", detected).put("crop", JSONObject.NULL).put("reason", reason);
            } catch (JSONException invalid) { throw new IllegalStateException(invalid); }
        }

        private void queueDiagnostic(String confirmed) {
            if (jpeg == null || analysis == null) return;
            String photoId = id;
            long measured = measuredAt;
            byte[] photo = jpeg;
            JSONObject result = analysis;
            diagnostics.execute(() -> putDiagnostic(photoId, measured, photo, result, confirmed));
        }

        private void putDiagnostic(String photoId, long measured, byte[] photo, JSONObject result, String confirmed) {
            try { store.queueWeightPhoto(photoId, Instant.ofEpochMilli(measured), photo, result, confirmed); }
            catch (Exception unavailable) { /* A diagnostic failure must not block weight capture. */ }
        }

        void save(BigDecimal value, int tare) {
            String requestId = id;
            long measured = measuredAt;
            String timestamp = Instant.ofEpochMilli(measured).toString();
            byte[] photo = jpeg;
            JSONObject result = analysis;
            show(Phase.SAVING, "");
            diagnostics.execute(() -> {
                try {
                    store.queueWeight(requestId, value.toPlainString(), tare, timestamp);
                    if (photo != null && result != null)
                        putDiagnostic(requestId, measured, photo, result, value.toPlainString());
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
