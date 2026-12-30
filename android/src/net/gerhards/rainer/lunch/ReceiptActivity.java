package net.gerhards.rainer.lunch;

import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class ReceiptActivity extends ModuleActivity {
    private static final int CAPTURE = 701, CAMERA_PERMISSION = 702;
    static final String SCAN = "scan";
    static final String SYNCED = "net.gerhards.rainer.lunch.RECEIPTS_SYNCED";
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("d. MMM yyyy, HH:mm", Locale.GERMANY);
    private final ExecutorService local = Executors.newSingleThreadExecutor();
    private final ExecutorService remote = Executors.newSingleThreadExecutor();
    private final List<JSONObject> online = new ArrayList<>();
    private final BroadcastReceiver receiptChanges = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (!busy) readLocal(null);
            if (!loading) refresh(0, false);
        }
    };

    private AppStyle ui;
    private Store store;
    private LinearLayout content;
    private TextView status;
    private boolean busy, loading, cameraOpen, onlineLoaded, zoom;
    private boolean reread;
    private Runnable afterReread;
    private String localMessage = "", onlineMessage = "";
    private long nextBefore;
    private ReceiptQueue.Scan draft;
    private List<ReceiptQueue.Scan> pending = new ArrayList<>();
    private ReceiptQueue.Scan selectedLocal;
    private JSONObject selectedRemote;
    private int selectedPage = 1;
    private Bitmap preview;
    private boolean previewLoading, previewUnclear, previewFailed;
    private int previewGeneration;

    @Override String module() { return "purchases"; }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new Store(this, true);
        if (isFinishing()) return;
        if (state != null) cameraOpen = state.getBoolean("cameraOpen");
        ui = new AppStyle(this);
        LinearLayout page = ui.page("Belegeingang", this::onBackPressed);
        status = ui.text("", 16, AppStyle.AMBER, false);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(page, status, 10);
        content = ui.column();
        ui.add(page, content, 0);
        boolean startScan = state == null && getIntent().getBooleanExtra(SCAN, false);
        readLocal(() -> {
            if (startScan && draft == null) takePhoto();
            refresh(0, true);
        });
    }

    @Override protected void onStart() {
        super.onStart();
        IntentFilter filter = new IntentFilter(SYNCED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(receiptChanges, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(receiptChanges, filter);
    }

    @Override protected void onStop() {
        unregisterReceiver(receiptChanges);
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("cameraOpen", cameraOpen);
        super.onSaveInstanceState(state);
    }

    @Override protected void onDestroy() {
        local.shutdown();
        remote.shutdown();
        super.onDestroy();
    }

    private boolean active() {
        return !isFinishing() && !isDestroyed() && store.canOpenReceipts();
    }

    private void readLocal(Runnable afterward) {
        if (busy) {
            reread = true;
            if (afterward != null) afterReread = afterward;
            return;
        }
        updateLocal(queue -> {}, afterward);
    }

    interface QueueChange { void run(ReceiptQueue queue) throws Exception; }

    private void updateLocal(QueueChange change, Runnable afterward) {
        if (busy || !active()) return;
        busy = true;
        render();
        perform(local, () -> {
            try (ReceiptQueue queue = store.receiptQueue()) {
                change.run(queue);
                return queue.scans();
            }
        }, rows -> {
            busy = false;
            pending = new ArrayList<>();
            draft = null;
            for (ReceiptQueue.Scan row : rows) {
                if (row.draft()) draft = row;
                else pending.add(row);
            }
            if (afterward != null) afterward.run();
            readAgain();
            render();
        }, () -> {
            busy = false;
            localMessage = "Die lokale Belegablage ist momentan nicht verfügbar.";
            readAgain();
            render();
        });
    }

    private void readAgain() {
        if (!reread || busy) return;
        reread = false;
        Runnable next = afterReread;
        afterReread = null;
        readLocal(next);
    }

    private void refresh(long before, boolean sendPending) {
        if (loading || !active()) return;
        loading = true;
        onlineMessage = "";
        render();
        perform(remote, () -> {
            JSONObject reply = store.receiptInbox(before, sendPending);
            JSONArray scans = reply.getJSONArray("scans");
            ArrayList<JSONObject> rows = new ArrayList<>();
            for (int i = 0; i < scans.length(); i++) rows.add(scans.getJSONObject(i));
            return new Inbox(rows, reply.optLong("next_before"));
        }, response -> {
            loading = false;
            if (before == 0) online.clear();
            online.addAll(response.rows);
            nextBefore = response.before;
            onlineLoaded = true;
            if (sendPending) readLocal(null);
            render();
        }, () -> {
            loading = false;
            onlineMessage = "Belegeingang derzeit nicht erreichbar. Für den Abgleich Heimnetz oder VPN verbinden.";
            if (sendPending) readLocal(null);
            render();
        });
    }

    private static final class Inbox {
        final List<JSONObject> rows;
        final long before;
        Inbox(List<JSONObject> rows, long before) { this.rows = rows; this.before = before; }
    }

    private void takePhoto() {
        if (!active() || busy || cameraOpen || draft != null && draft.count >= ReceiptQueue.MAX_PAGES) return;
        localMessage = "";
        if (checkSelfPermission(android.Manifest.permission.CAMERA) != 0) {
            requestPermissions(new String[]{android.Manifest.permission.CAMERA}, CAMERA_PERMISSION);
            return;
        }
        cameraOpen = true;
        startActivityForResult(new Intent(this, ReceiptCamera.class), CAPTURE);
        render();
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code != CAMERA_PERMISSION) return;
        if (grants.length > 0 && grants[0] == 0) takePhoto();
        else {
            localMessage = "Zum Scannen den Kamerazugriff in den Android-Einstellungen erlauben.";
            render();
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent response) {
        super.onActivityResult(requestCode, resultCode, response);
        if (requestCode != CAPTURE) return;
        cameraOpen = false;
        if (response != null && response.hasExtra("error")) localMessage = response.getStringExtra("error");
        if (resultCode == RESULT_OK) {
            readLocal(() -> {
                if (draft != null) openPage(draft, null, draft.count);
            });
        }
        render();
    }

    private void submit(ReceiptQueue.Scan scan) {
        updateLocal(queue -> {
            queue.submit(scan.id);
            SyncJob.schedule(getApplicationContext());
        }, () -> {
            closePreview();
            localMessage = "";
            refresh(0, true);
        });
    }

    private void retry(ReceiptQueue.Scan scan) {
        updateLocal(queue -> {
            queue.retry(scan.id);
            SyncJob.requestNow(getApplicationContext());
        }, () -> refresh(0, true));
    }

    private void confirmDiscard(ReceiptQueue.Scan scan) {
        new AlertDialog.Builder(this).setTitle("Bon verwerfen?")
                .setMessage("Die auf diesem Gerät gespeicherten Seiten werden gelöscht.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Verwerfen", (dialog, which) -> updateLocal(queue -> queue.discard(scan), this::closePreview))
                .show();
    }

    private void openPage(ReceiptQueue.Scan scan, JSONObject serverScan, int page) {
        if (!active()) return;
        selectedLocal = scan;
        selectedRemote = serverScan;
        selectedPage = page;
        preview = null;
        zoom = previewUnclear = previewFailed = false;
        previewLoading = true;
        int generation = ++previewGeneration;
        render();
        perform(scan == null ? remote : local, () -> {
            byte[] jpeg;
            if (scan != null) {
                try (ReceiptQueue queue = store.receiptQueue()) { jpeg = queue.page(scan.id, page); }
            } else jpeg = store.receiptPage(serverScan.getLong("id"), page);
            Bitmap bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length);
            if (bitmap == null) throw new IOException("Belegbild nicht lesbar.");
            return new Page(bitmap, scan != null && scan.draft() && ReceiptImage.mayBeUnreadable(bitmap));
        }, result -> {
            if (generation != previewGeneration) return;
            preview = result.image;
            previewUnclear = result.unclear;
            previewLoading = false;
            render();
        }, () -> {
            if (generation != previewGeneration) return;
            previewLoading = false;
            previewFailed = true;
            render();
        });
    }

    private static final class Page {
        final Bitmap image;
        final boolean unclear;
        Page(Bitmap image, boolean unclear) { this.image = image; this.unclear = unclear; }
    }

    private void closePreview() {
        ++previewGeneration;
        selectedLocal = null;
        selectedRemote = null;
        preview = null;
        render();
    }

    @Override public void onBackPressed() {
        if (selectedLocal != null || selectedRemote != null) closePreview();
        else super.onBackPressed();
    }

    private void render() {
        if (content == null || !active()) return;
        status.setText(localMessage);
        status.setVisibility(localMessage.isEmpty() ? View.GONE : View.VISIBLE);
        content.removeAllViews();
        if (selectedLocal != null || selectedRemote != null) renderPreview();
        else renderInbox();
    }

    private void renderInbox() {
        if (draft == null) {
            action(content, "Bon scannen", true, !busy && !cameraOpen, this::takePhoto);
        } else {
            LinearLayout panel = ui.card(content, "Bon prüfen");
            ui.add(panel, ui.text(pageCount(draft.count), 16, AppStyle.MUTED, false), 6);
            action(panel, "Vorschau öffnen", true, !busy, () -> openPage(draft, null, 1));
            draftActions(panel, draft);
        }
        if (!pending.isEmpty()) {
            LinearLayout outbox = ui.card(content, "Auf diesem Gerät");
            for (ReceiptQueue.Scan scan : pending) {
                String state = scan.rejected() ? "Übertragung fehlgeschlagen" : "Wartet auf Übertragung";
                action(outbox, state + " · " + pageCount(scan.count) + "\n" + date(Instant.ofEpochMilli(scan.created)),
                        false, !busy, () -> openPage(scan, null, 1));
            }
        }
        LinearLayout inbox = ui.card(content, "Übertragene Bons");
        if (!onlineMessage.isEmpty()) ui.add(inbox, ui.text(onlineMessage, 16, AppStyle.MUTED, false), 8);
        else if (loading) ui.add(inbox, ui.text("Belegeingang wird geladen …", 16, AppStyle.MUTED, false), 8);
        else if (onlineLoaded && online.isEmpty()) ui.add(inbox, ui.text("Noch keine Bons im Belegeingang.", 16, AppStyle.MUTED, false), 8);
        action(inbox, "Aktualisieren", false, !loading, () -> refresh(0, true));
        for (JSONObject scan : online) {
            String state = "completed".equals(scan.optString("status")) ? "Abgeschlossen" : "Offen";
            String label = date(scan.optString("created_at")) + "\n" + pageCount(scan.optInt("page_count")) + " · " + state;
            action(inbox, label, false, true, () -> openPage(null, scan, 1));
        }
        if (nextBefore > 0) action(inbox, "Ältere Bons laden", false, !loading, () -> refresh(nextBefore, false));
    }

    private void renderPreview() {
        int count = selectedLocal != null ? selectedLocal.count : selectedRemote.optInt("page_count");
        LinearLayout panel = ui.card(content, "Seite " + selectedPage + " von " + count);
        if (previewLoading) ui.add(panel, ui.text("Seite wird geladen …", 16, AppStyle.MUTED, false), 8);
        else if (previewFailed) {
            ui.add(panel, ui.text("Die Seite konnte nicht geladen werden.", 16, AppStyle.AMBER, false), 8);
            action(panel, "Erneut versuchen", false, true, () -> openPage(selectedLocal, selectedRemote, selectedPage));
        } else if (preview != null) renderImage(panel);
        if (selectedPage > 1)
            action(panel, "Vorherige Seite", false, !busy, () -> openPage(selectedLocal, selectedRemote, selectedPage - 1));
        if (selectedPage < count)
            action(panel, "Nächste Seite", false, !busy, () -> openPage(selectedLocal, selectedRemote, selectedPage + 1));
        if (selectedLocal != null && selectedLocal.draft()) {
            ReceiptQueue.Scan scan = selectedLocal;
            int position = selectedPage;
            action(panel, "Diese Seite entfernen", false, !busy, () -> {
                if (scan.count == 1) confirmDiscard(scan);
                else updateLocal(queue -> queue.removeDraftPage(scan, position), () -> {
                    if (draft == null) closePreview();
                    else openPage(draft, null, Math.min(position, draft.count));
                });
            });
            draftActions(panel, scan);
        } else if (selectedLocal != null && selectedLocal.rejected()) {
            ReceiptQueue.Scan scan = selectedLocal;
            action(panel, "Upload erneut versuchen", true, !busy, () -> { closePreview(); retry(scan); });
            action(panel, "Bon verwerfen", false, !busy, () -> confirmDiscard(scan));
        }
    }

    private void renderImage(LinearLayout panel) {
        if (previewUnclear) ui.add(panel, ui.text("Der Text könnte unscharf sein. Bitte die Lesbarkeit prüfen.",
                16, AppStyle.AMBER, true), 10);
        action(panel, zoom ? "Ansicht verkleinern" : "Lesbarkeit vergrößern", false, true, () -> {
            zoom = !zoom;
            render();
        });
        int canvasDp = Math.max(100, Math.min(getResources().getConfiguration().screenWidthDp, 600) - 70);
        int width = ui.dp(zoom ? canvasDp * 2 : canvasDp);
        int height = Math.round((float) width * preview.getHeight() / preview.getWidth());
        if (!zoom) height = Math.min(height, ui.dp(440));
        ImageView image = new ImageView(this);
        image.setImageBitmap(preview);
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        image.setContentDescription("Gescanntes Bild, Seite " + selectedPage);
        HorizontalScrollView viewport = new HorizontalScrollView(this);
        viewport.addView(image, new HorizontalScrollView.LayoutParams(width, height));
        ui.add(panel, viewport, 10);
    }

    private void draftActions(LinearLayout panel, ReceiptQueue.Scan scan) {
        if (scan.count < ReceiptQueue.MAX_PAGES)
            action(panel, "Weitere Seite scannen", false, !busy && !cameraOpen, this::takePhoto);
        action(panel, "Fertig · Bon speichern", true, !busy && !cameraOpen, () -> submit(scan));
        action(panel, "Bon verwerfen", false, !busy && !cameraOpen, () -> confirmDiscard(scan));
    }

    private void action(LinearLayout parent, String label, boolean primary, boolean enabled, Runnable callback) {
        Button button = ui.button(label, primary, view -> callback.run());
        button.setEnabled(enabled);
        ui.add(parent, button, 8);
    }

    private static String pageCount(int count) { return count == 1 ? "1 Seite" : count + " Seiten"; }

    private static String date(Instant time) { return DATE.format(time.atZone(ZoneId.systemDefault())); }

    private static String date(String time) {
        try { return date(Instant.parse(time)); }
        catch (RuntimeException missing) { return "Bon"; }
    }

    private <T> void perform(ExecutorService executor, Callable<T> operation, Consumer<T> success, Runnable fail) {
        executor.execute(() -> {
            try {
                T result = operation.call();
                runOnUiThread(() -> { if (active()) success.accept(result); });
            } catch (Exception failure) {
                runOnUiThread(() -> { if (active()) fail.run(); });
            }
        });
    }
}
