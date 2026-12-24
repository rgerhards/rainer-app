package net.gerhards.rainer.lunch;

import android.content.Context;
import android.location.Location;
import android.location.altitude.AltitudeConverter;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;

/** Heights belong to the exact fix being queued, never to the home screen cache. */
final class PointAltitude {
    private PointAltitude() {}

    static void capture(JSONObject point, Location fix) throws JSONException {
        if (fix.hasAltitude() && Double.isFinite(fix.getAltitude())) {
            point.put("altitude_wgs84_m", fix.getAltitude());
            if (fix.hasVerticalAccuracy()) {
                accuracy(point, "vertical_accuracy_m", fix.getVerticalAccuracyMeters());
            }
        }
        if (Build.VERSION.SDK_INT >= 34) putSeaLevel(point, fix, false);
    }

    private static void accuracy(JSONObject point, String field, float value) throws JSONException {
        if (Float.isFinite(value) && value >= 0) point.put(field, value);
    }

    private static void putSeaLevel(JSONObject point, Location fix, boolean calculated) throws JSONException {
        if (!fix.hasMslAltitude() || !Double.isFinite(fix.getMslAltitudeMeters())) return;
        point.put("altitude_msl_m", fix.getMslAltitudeMeters());
        point.put("msl_calculated", calculated);
        if (fix.hasMslAltitudeAccuracy()) {
            accuracy(point, "msl_accuracy_m", fix.getMslAltitudeAccuracyMeters());
        }
    }

    // Runs on the sync worker. Reuse Android's offline model across the batch.
    static void prepareUpload(Context context, JSONArray rows) throws JSONException {
        if (Build.VERSION.SDK_INT < 34) return;
        AltitudeConverter converter = null;
        for (int i = 0; i < rows.length(); i++) {
            JSONObject point = rows.getJSONObject(i);
            if (!point.has("altitude_wgs84_m") || point.has("altitude_msl_m")) continue;
            Location fix = new Location("diary");
            fix.setLatitude(point.getDouble("lat"));
            fix.setLongitude(point.getDouble("lon"));
            fix.setAltitude(point.getDouble("altitude_wgs84_m"));
            if (point.has("vertical_accuracy_m")) {
                fix.setVerticalAccuracyMeters((float) point.getDouble("vertical_accuracy_m"));
            }
            try {
                if (converter == null) converter = new AltitudeConverter();
                converter.addMslAltitudeToLocation(context, fix);
                putSeaLevel(point, fix, true);
            } catch (IOException | IllegalArgumentException unavailable) {
                // A failed conversion must not prevent the original fix from syncing.
            }
        }
    }
}
