package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.widget.EditText;
import android.widget.CheckBox;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ResultReceiver;
import android.view.Gravity;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import java.io.IOException;
import java.math.BigDecimal;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.json.JSONObject;

/** Photograph the display and save a reading only after explicit confirmation. */
public final class WaterActivity extends ModuleActivity {
    @Override String module() { return "water"; }
    private static final int TAKE_PHOTO = 1;
    private static final String FRAMING = "Den ganzen Zähler aus etwa 50 cm gerade fotografieren. Die Anzeige sollte gut lesbar sein. Auch Fotos ohne erkannten Stand werden im Web gespeichert.";
    private boolean external;
    private EditText input, note;
    private CheckBox pool, cistern, watering;

    private AppStyle ui;
    private TextView status, previous;
    private LinearLayout details;
    private AlertDialog enlarged;
    private Session session;
    private String captureName;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null) {
            captureName = saved.getString("capture");
            external = saved.getBoolean("external");
        }
        Object retained = getLastNonConfigurationInstance();
        session = retained instanceof Session ? (Session) retained : new Session(getApplicationContext());

        ui = new AppStyle(this);
        LinearLayout page = ui.page("Wasserzähler ablesen");
        LinearLayout panel = ui.card(page, null);
        status = ui.text("", 16, AppStyle.MUTED, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(panel, status, 0);
        previous = ui.text("", 17, AppStyle.INK, true);
        previous.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(panel, previous, 8);
        details = ui.column();
        ui.add(panel, details, 0);

        session.updated = this::render;
        session.previousUpdated = this::renderPreviousReading;
        render();
        session.refreshPreviousReading();
    }

    @Override protected void onSaveInstanceState(Bundle saved) {
        saved.putString("capture", captureName);
        saved.putBoolean("external", external);
        rememberReview();
        super.onSaveInstanceState(saved);
    }

    @Override public Object onRetainNonConfigurationInstance() {
        return session;
    }

    @Override protected void onDestroy() {
        session.updated = null;
        session.previousUpdated = null;
        if (enlarged != null) enlarged.dismiss();
        if (!isChangingConfigurations()) {
            Photo.clearCapture(this, captureName);
            session.close();
        }
        super.onDestroy();
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(code,permissions,grants);
        if (code!=701) return;
        if (grants.length>0 && grants[0]==0) takePhoto();
        else {
            session.error="Für die Aufnahme bitte den Kamerazugriff in den Android-Einstellungen erlauben.";
            render();
        }
    }

    private void rememberReview() {
        if (input == null) return;
        session.draft = input.getText().toString();
        session.pool = pool.isChecked();
        session.cistern = cistern.isChecked();
        session.watering = watering.isChecked();
        session.note = note.getText().toString();
    }

    private void takePhoto() {
        rememberReview();
        if (checkSelfPermission(android.Manifest.permission.CAMERA)!=0) {
            requestPermissions(new String[]{android.Manifest.permission.CAMERA},701);
            return;
        }
        if (captureName != null) return;
        captureName = Photo.captureName();
        try {
            Intent camera=external ? Photo.waterCameraIntent(this,captureName)
                    : new Intent(this,WaterCamera.class).putExtra("capture",captureName)
                            .putExtra(WaterCamera.PREVIOUS, session.previousReading)
                            .putExtra(WaterCamera.PREVIOUS_SOURCE, session.previousSource());
            startActivityForResult(camera, TAKE_PHOTO);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            Photo.clearCapture(this, captureName);
            captureName = null;
            session.error = "Auf diesem Gerät ist keine Kamera-App verfügbar.";
        }
        render();
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent response) {
        super.onActivityResult(requestCode, resultCode, response);
        if (requestCode != TAKE_PHOTO) return;
        String name = captureName;
        captureName = null;
        session.cameraPrevious = null;
        if (resultCode == RESULT_OK && !isFinishing()) {
            session.prepare(name);
        } else {
            Photo.clearCapture(this, name);
            if (response!=null && response.hasExtra("error")) {
                session.error=response.getStringExtra("error");
                external=true;
            }
            render();
        }
    }

    private void render() {
        input = note = null;
        pool = cistern = watering = null;
        details.removeAllViews();
        renderPreviousReading();
        if (!session.client.available() && session.phase != Phase.SAVED) {
            status.setText("Für die Fotoablesung muss das Gerät auf der Startseite gekoppelt sein.");
            return;
        }
        if (captureName != null) {
            status.setText("Kamera geöffnet …");
            return;
        }
        status.setText(session.error.isEmpty() ? session.phase.hint : session.error);
        if (session.value != null && session.phase!=Phase.REVIEW) {
            String value = session.value.setScale(3).toPlainString().replace('.', ',');
            ui.add(details, ui.text(value + " m³", 34, AppStyle.INK, true), 8);
        }
        if (session.preview != null) {
            ImageView image = new ImageView(this);
            image.setImageBitmap(session.preview);
            image.setScaleType(ImageView.ScaleType.FIT_CENTER);
            image.setContentDescription("Zählerfoto vergrößern");
            image.setOnClickListener(v -> enlarge());
            LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(-1, ui.dp(215));
            layout.topMargin = ui.dp(12);
            details.addView(image, layout);
        }

        switch (session.phase) {
            case READY:
                cameraButton(external?"Systemkamera öffnen":"Foto aufnehmen", true);
                LinearLayout settings=ui.card(details,"Einstellungen");
                CheckBox torch=new CheckBox(this);
                torch.setText("Fotolicht automatisch einschalten");
                torch.setTextColor(AppStyle.INK);
                torch.setChecked(getSharedPreferences("water",0)
                        .getBoolean(WaterCamera.TORCH,WaterCamera.TORCH_DEFAULT));
                torch.setOnCheckedChangeListener((v,on)->getSharedPreferences("water",0).edit()
                        .putBoolean(WaterCamera.TORCH,on).apply());
                ui.add(settings,torch,0);
                ui.add(settings,ui.text("Das Licht lässt sich in der Vorschau umschalten.",14,AppStyle.MUTED,false),4);
                break;
            case PREPARING:
            case ANALYZING:
            case SAVING:
                LinearLayout.LayoutParams progress = new LinearLayout.LayoutParams(ui.dp(42), ui.dp(42));
                progress.gravity = Gravity.CENTER_HORIZONTAL;
                progress.topMargin = ui.dp(12);
                details.addView(new ProgressBar(this), progress);
                break;
            case REVIEW:
                ui.add(details,ui.button("Foto vergrößern",false,v->enlarge()),6);
                input=new EditText(this);
                input.setId(View.generateViewId());
                TextView label=ui.text("Zählerstand in m³",16,AppStyle.INK,true);
                label.setLabelFor(input.getId());
                ui.add(details,label,14);
                input.setSingleLine(true);
                input.setInputType(android.text.InputType.TYPE_CLASS_NUMBER | android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);
                input.setKeyListener(android.text.method.DigitsKeyListener.getInstance("0123456789,."));
                input.setRawInputType(android.text.InputType.TYPE_CLASS_NUMBER | android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);
                input.setTextColor(AppStyle.INK);
                input.setTextSize(26);
                input.setHint("z. B. 123,456");
                input.setText(session.draft);
                input.setSelectAllOnFocus(true);
                ui.add(details,input,0);
                ui.add(details, ui.text("Zusatzverbraucher", 16, AppStyle.INK, true), 16);
                ui.add(details, ui.text("Am Tag der Ablesung oder am Vortag", 14, AppStyle.MUTED, false), 2);
                pool = extra("Pool", session.pool);
                cistern = extra("Zisterne", session.cistern);
                watering = extra("Gießen", session.watering);
                note = new EditText(this);
                note.setId(View.generateViewId());
                TextView noteLabel = ui.text("Bemerkung (optional)", 16, AppStyle.INK, true);
                noteLabel.setLabelFor(note.getId());
                ui.add(details, noteLabel, 10);
                note.setTextColor(AppStyle.INK);
                note.setTextSize(16);
                note.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
                        | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE);
                note.setMinHeight(ui.dp(48));
                note.setMaxLines(5);
                note.setText(session.note);
                ui.add(details, note, 0);
                ui.add(details,ui.button("Zählerstand speichern",true,v->{
                    String raw=input.getText().toString().trim().replace(',','.');
                    if (!raw.matches("[0-9]{1,7}([.][0-9]{1,3})?")) {
                        input.setError("Bitte einen Stand mit bis zu drei Nachkommastellen eingeben.");
                        input.requestFocus();
                        return;
                    }
                    rememberReview();
                    session.note = session.note.trim();
                    if (session.note.codePointCount(0, session.note.length()) > 2000) {
                        note.setError("Die Bemerkung darf höchstens 2.000 Zeichen enthalten.");
                        note.requestFocus();
                        return;
                    }
                    session.draft=raw.replace('.',',');
                    session.value=new BigDecimal(raw);
                    session.confirm();
                }),12);
                cameraButton("Neues Foto aufnehmen", false);
                break;
            case UPLOAD_RETRY:
                ui.add(details, ui.button("Foto erneut senden", true, v -> session.recognize()), 12);
                cameraButton("Neues Foto aufnehmen", false);
                break;
            case SAVE_RETRY:
                ui.add(details, ui.button("Speichern erneut versuchen", true, v -> session.confirm()), 12);
                break;
            case RETAKE:
                ui.add(details, ui.text(FRAMING, 16, AppStyle.MUTED, false), 12);
                cameraButton("Neues Foto aufnehmen", true);
                break;
            case NO_METER:
            case SAVED:
                ui.add(details, ui.button("Fertig", true, v -> finish()), 12);
                break;
        }
    }

    private void renderPreviousReading() {
        boolean show = session.phase == Phase.SAVED || session.client.available();
        previous.setVisibility(show ? View.VISIBLE : View.GONE);
        if (show) previous.setText(session.previousReading);
        if (enlarged != null) enlarged.setTitle(show ? session.previousReading : null);
    }

    private CheckBox extra(String label, boolean checked) {
        CheckBox option = new CheckBox(this);
        option.setText(label);
        option.setTextColor(AppStyle.INK);
        option.setTextSize(16);
        option.setMinHeight(ui.dp(48));
        option.setChecked(checked);
        ui.add(details, option, 0);
        return option;
    }

    private void enlarge() {
        if (session.preview==null) return;
        android.widget.HorizontalScrollView across=new android.widget.HorizontalScrollView(this);
        android.widget.ScrollView down=new android.widget.ScrollView(this);
        ImageView zoom=new ImageView(this);
        zoom.setImageBitmap(session.preview);
        zoom.setContentDescription("Zählerfoto");
        int width=Math.max(session.preview.getWidth(),getResources().getDisplayMetrics().widthPixels*2);
        int height=width*session.preview.getHeight()/session.preview.getWidth();
        down.addView(zoom,new android.widget.FrameLayout.LayoutParams(width,height));
        across.addView(down);
        enlarged = new AlertDialog.Builder(this).setTitle(session.previousReading).setView(across)
                .setPositiveButton("Schließen",null).show();
        enlarged.setOnDismissListener(dialog -> enlarged = null);
        across.post(()->{ across.scrollTo((width-across.getWidth())/2,0);
            down.scrollTo(0,(height-down.getHeight())/2); });
    }

    private void cameraButton(String label, boolean primary) {
        ui.add(details, ui.button(label, primary, v -> takePhoto()), 12);
    }

    private enum Phase {
        READY(FRAMING),
        PREPARING("Foto wird vorbereitet …"),
        ANALYZING("Zählerstand wird erkannt …"),
        REVIEW("Foto gespeichert. Bitte den erkannten Stand prüfen und bei Bedarf korrigieren."),
        SAVING("Ablesung wird gespeichert …"),
        UPLOAD_RETRY("Das Foto konnte nicht übertragen werden."),
        SAVE_RETRY("Speichern konnte nicht bestätigt werden. Bitte erneut versuchen."),
        RETAKE("Zählerstand nicht lesbar."),
        NO_METER("Für den Aufnahmezeitpunkt ist kein Wasserzähler hinterlegt."),
        SAVED("Ablesung gespeichert.");

        final String hint;

        Phase(String hint) { this.hint = hint; }
    }

    // Keep an in-progress capture across rotation without putting photos or tickets in saved instance state.
    private static final class Session {
        private final Context context;
        private final Store.WaterClient client;
        private final ExecutorService worker = Executors.newFixedThreadPool(2);
        private final Handler main = new Handler(Looper.getMainLooper());
        private boolean closed;
        private Runnable updated;
        private Runnable previousUpdated;
        private String previousReading;
        private boolean previousStarted, previousFinished;
        private ResultReceiver cameraPrevious;
        private Phase phase = Phase.READY;
        private String error = "";
        private byte[] jpeg;
        private Bitmap preview;
        private BigDecimal value;
        private String ticket, captureId;
        private String draft="";
        private boolean pool, cistern, watering;
        private String note = "";

        Session(Context context) {
            this.context = context;
            Store store = new Store(context);
            client = store.waterClient();
            previousReading = store.cachedWaterLabel();
        }

        ResultReceiver previousSource() {
            if (previousFinished) return null;
            // The camera subscribes after creating its views, even if the request has already finished.
            return new ResultReceiver(main) {
                @Override protected void onReceiveResult(int code, Bundle data) {
                    if (closed) return;
                    cameraPrevious = data.getParcelable(WaterCamera.PREVIOUS_SOURCE);
                    if (previousFinished) sendPreviousToCamera();
                }
            };
        }

        private void sendPreviousToCamera() {
            if (cameraPrevious == null) return;
            Bundle result = new Bundle();
            result.putString(WaterCamera.PREVIOUS, previousReading);
            cameraPrevious.send(0, result);
            cameraPrevious = null;
        }

        void refreshPreviousReading() {
            if (previousStarted || !client.available()) return;
            previousStarted = true;
            worker.execute(() -> {
                try {
                    String label = client.previousReading();
                    deliver(() -> {
                        previousReading = label;
                        finishPreviousReading();
                    });
                } catch (Exception unavailable) {
                    deliver(this::finishPreviousReading);
                }
            });
        }

        private void finishPreviousReading() {
            previousFinished = true;
            if (previousUpdated != null) previousUpdated.run();
            sendPreviousToCamera();
        }

        void close() {
            closed = true;
            cameraPrevious = null;
            worker.shutdown();
            clearPhoto();
        }

        private void clearPhoto() {
            jpeg = null;
            preview = null;
            value = null;
            ticket = null;
        }

        private void show(Phase next, String message) {
            phase = next;
            error = message;
            if (updated != null) updated.run();
        }

        private void deliver(Runnable result) {
            main.post(() -> {
                if (!closed) result.run();
            });
        }

        void prepare(String name) {
            clearPhoto();
            captureId=java.util.UUID.randomUUID().toString();
            draft="";
            show(Phase.PREPARING, "");
            worker.execute(() -> {
                try {
                    byte[] photo = Photo.waterCameraJpeg(context, name);
                    Bitmap image=Photo.waterPreview(photo);
                    deliver(() -> {
                        jpeg = photo;
                        preview = image;
                        recognize();
                    });
                } catch (IOException | RuntimeException unreadable) {
                    deliver(() -> show(Phase.RETAKE, "Das Kamerafoto konnte nicht geladen werden."));
                } finally {
                    Photo.clearCapture(context, name);
                }
            });
        }

        void recognize() {
            if (jpeg == null || phase == Phase.ANALYZING) return;
            byte[] photo = jpeg;
            show(Phase.ANALYZING, "");
            worker.execute(() -> {
                try {
                    JSONObject response = client.recognize(photo,captureId);
                    BigDecimal recognized = response.isNull("value") ? null : readValue(response);
                    String confirmation = response.getString("ticket");
                    if (confirmation.isEmpty() || response.isNull("ticket")) throw new IOException("Ticket fehlt.");
                    deliver(() -> {
                        ticket = confirmation;
                        value = recognized;
                        jpeg = null;
                        draft=recognized==null?"":recognized.setScale(3).toPlainString().replace('.',',');
                        if (!response.optBoolean("has_meter",true))
                            show(Phase.NO_METER,"Foto gespeichert. Bitte den Wasserzähler im Web zuordnen.");
                        else show(Phase.REVIEW,recognized==null?"Foto gespeichert. Bitte den Stand von Hand eingeben.":"");
                    });
                } catch (Exception failure) {
                    deliver(() -> {
                        switch (statusCode(failure)) {
                            case 413:
                            case 400:
                            case 422:
                                jpeg = null;
                                show(Phase.RETAKE, "Foto nicht angenommen. Bitte erneut aufnehmen.");
                                break;
                            case 409:
                                clearPhoto();
                                show(Phase.NO_METER, "");
                                break;
                            default:
                                show(Phase.UPLOAD_RETRY, networkError(failure));
                        }
                    });
                }
            });
        }

        void confirm() {
            if (ticket == null || phase == Phase.SAVING) return;
            String confirmation = ticket;
            String number=value.toPlainString();
            show(Phase.SAVING, "");
            worker.execute(() -> {
                try {
                    BigDecimal saved = readValue(client.confirm(confirmation, number, pool, cistern, watering, note));
                    deliver(() -> {
                        clearPhoto();
                        value = saved;
                        show(Phase.SAVED, "");
                    });
                } catch (Exception failure) {
                    deliver(() -> {
                        int code = statusCode(failure);
                        if (code == 400 || code == 409) {
                            show(Phase.REVIEW,"Foto gespeichert. Bitte den Stand und die bisherigen Ablesungen prüfen. Die Ablesung lässt sich auch im Web abschließen.");
                        } else {
                            show(Phase.SAVE_RETRY, networkError(failure));
                        }
                    });
                }
            });
        }

        private static BigDecimal readValue(JSONObject reply) throws Exception {
            String number = reply.getString("value");
            if (!number.matches("[0-9]{1,7}(\\.[0-9]{1,3})?")) throw new IOException("Ungültiger Zählerstand.");
            return new BigDecimal(number);
        }

        private static int statusCode(Exception failure) {
            return failure instanceof Store.ApiError ? ((Store.ApiError) failure).code : 0;
        }

        private String networkError(Exception failure) {
            if (statusCode(failure) == 404) return "Die Fotoablesung ist auf dem Server nicht verfügbar.";
            if (!SyncJob.reachable(context)) return "Bitte stelle die Verbindung zum Heimnetz oder VPN wieder her.";
            return "";
        }
    }
}
