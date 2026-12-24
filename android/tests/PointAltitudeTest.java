package net.gerhards.rainer.lunch;

import android.location.Location;
import org.json.JSONArray;
import org.json.JSONObject;

// API 35 emulator only. Include as an activity in the disposable test APK.
public final class PointAltitudeTest extends android.app.Activity {
    @Override public void onCreate(android.os.Bundle state) {
        super.onCreate(state);
        new Thread(() -> {
            try {
                Location fix = new Location("test");
                JSONObject empty = new JSONObject();
                PointAltitude.capture(empty, fix);
                fix.setAltitude(240.125);
                fix.setVerticalAccuracyMeters(3.5f);
                JSONObject raw = new JSONObject().put("lat",49).put("lon",9);
                PointAltitude.capture(raw, fix);
                fix.setMslAltitudeMeters(-2.25);
                fix.setMslAltitudeAccuracyMeters(4);
                JSONObject nativeHeight = new JSONObject();
                PointAltitude.capture(nativeHeight, fix);
                PointAltitude.prepareUpload(this, new JSONArray().put(empty).put(raw).put(nativeHeight));
                if (empty.length() != 0 || raw.getDouble("altitude_wgs84_m") != 240.125
                        || raw.getDouble("vertical_accuracy_m") != 3.5
                        || !raw.getBoolean("msl_calculated")
                        || Math.abs(raw.getDouble("altitude_msl_m") - 191) > 3
                        || raw.getDouble("msl_accuracy_m") < 3.5
                        || nativeHeight.getDouble("altitude_msl_m") != -2.25
                        || nativeHeight.getDouble("msl_accuracy_m") != 4
                        || nativeHeight.getBoolean("msl_calculated")) throw new AssertionError();
                android.util.Log.i("HeightTest","PASS");
            } catch (Throwable failure) {
                android.util.Log.e("HeightTest","FAIL",failure);
            } finally { finish(); }
        }).start();
    }
}
