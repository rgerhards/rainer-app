package net.gerhards.rainer.lunch;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.Build;
import android.os.Bundle;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;

/** Photograph the scale inside the protected app. */
public final class WeightCamera extends PrivateCamera {
    private File file;
    private Store store;
    private final BroadcastReceiver readings = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { showPrevious(); }
    };

    @Override String module() { return "health"; }
    @Override String hint() { return "Die kg-Anzeige mittig und möglichst gerade fotografieren."; }

    @Override boolean prepare() {
        file = Photo.captureFile(this, getIntent().getStringExtra("capture"));
        return file != null;
    }

    @Override protected void onStart() {
        super.onStart();
        store = new Store(this, true);
        IntentFilter filter = new IntentFilter(Store.WEIGHT_CHANGED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(readings, filter, Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(readings, filter);
        showPrevious();
    }

    @Override protected void onStop() {
        unregisterReceiver(readings);
        super.onStop();
    }

    private void showPrevious() {
        cameraStatus(WeightActivity.previousWeight(store));
    }

    @Override void handleCapture(ByteBuffer data) throws IOException {
        long measuredAt = System.currentTimeMillis();
        try (FileOutputStream stream = new FileOutputStream(file)) {
            while (data.hasRemaining()) stream.getChannel().write(data);
        }
        setResult(RESULT_OK, new Intent().putExtra("measuredAt", measuredAt));
        finish();
    }
}
