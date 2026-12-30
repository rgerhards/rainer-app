package net.gerhards.rainer.lunch;

import android.media.Image;
import android.os.Bundle;
import android.os.SystemClock;

import java.nio.ByteBuffer;

/** Automatic capture once a complete paper outline has held steady in the viewfinder. */
public final class ReceiptCamera extends PrivateCamera {
    private Store store;
    private float[] anchor;
    private long checkedAt, stableSince;
    private boolean processing;

    @Override public void onCreate(Bundle state) {
        store = new Store(this, true);
        super.onCreate(state);
        cameraStatus("Automatische Aufnahme");
    }

    @Override String module() { return "purchases"; }
    @Override String hint() { return "Bon glatt auf eine dunkle Fläche legen. Alle Ränder ins Bild nehmen."; }
    @Override String shutterLabel() { return "Manuell aufnehmen"; }
    @Override boolean documentScan() { return true; }
    @Override boolean processingCapture() { return processing; }

    @Override void resetDetection() {
        anchor = null;
        checkedAt = stableSince = 0;
    }

    @Override void manualCaptureOnly() {
        cameraStatus("Manuelle Aufnahme verfügbar");
    }

    @Override void analyze(Image image) {
        long now = SystemClock.elapsedRealtime();
        if (now - checkedAt < 140) return;
        checkedAt = now;
        float[] corners = ReceiptImage.bounds(image);
        if (!ReceiptImage.stable(anchor, corners)) {
            anchor = corners;
            stableSince = now;
        }
        cameraStatus(corners == null ? "Den ganzen Bon ins Bild nehmen" : "Bon erkannt. Ruhig halten …");
        if (corners != null && now - stableSince >= 750) shoot();
    }

    @Override void handleCapture(ByteBuffer data) {
        processing = true;
        cameraStatus("Bon wird aufbereitet …");
        byte[] raw = new byte[data.remaining()];
        data.get(raw);
        new Thread(() -> {
            try {
                store.addReceiptPage(ReceiptImage.optimize(raw));
                runOnUiThread(() -> { if (!isDestroyed() && !isFinishing()) successful(); });
            } catch (Exception failure) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing()) fail("Bonseite konnte nicht gespeichert werden.");
                });
            }
        }, "receipt-image").start();
    }
}
