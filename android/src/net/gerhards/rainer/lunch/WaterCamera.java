package net.gerhards.rainer.lunch;

import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ResultReceiver;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;

/** Photograph the water meter and show the latest available previous reading. */
public final class WaterCamera extends PrivateCamera {
    static final String TORCH = "water_torch";
    static final boolean TORCH_DEFAULT = true;
    static final String PREVIOUS = "previousReading";
    static final String PREVIOUS_SOURCE = "previousReadingSource";
    private File file;

    @Override String module() { return "water"; }
    @Override String hint() { return "Den ganzen Zähler aus etwa 50 cm möglichst gerade aufnehmen."; }
    @Override boolean defaultLight() {
        return getSharedPreferences("water", 0).getBoolean(TORCH, TORCH_DEFAULT);
    }

    @Override boolean prepare() {
        file = Photo.captureFile(this, getIntent().getStringExtra("capture"));
        return file != null;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (isFinishing()) return;
        cameraStatus(state == null ? getIntent().getStringExtra(PREVIOUS) : state.getString(PREVIOUS));
        ResultReceiver source = getIntent().getParcelableExtra(PREVIOUS_SOURCE);
        if (source != null) {
            Bundle subscription = new Bundle();
            subscription.putParcelable(PREVIOUS_SOURCE, new ResultReceiver(new Handler(Looper.getMainLooper())) {
                @Override protected void onReceiveResult(int code, Bundle result) {
                    if (!isDestroyed()) cameraStatus(result.getString(PREVIOUS));
                }
            });
            source.send(0, subscription);
        }
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        out.putString(PREVIOUS, cameraStatus());
    }

    @Override void handleCapture(ByteBuffer data) throws IOException {
        try (FileOutputStream stream = new FileOutputStream(file)) {
            while (data.hasRemaining()) stream.getChannel().write(data);
        }
        successful();
    }
}
