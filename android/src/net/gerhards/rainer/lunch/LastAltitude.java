package net.gerhards.rainer.lunch;

import android.content.Context;
import android.content.SharedPreferences;
import android.location.Location;
import android.location.altitude.AltitudeConverter;
import android.os.Build;

import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ForkJoinPool;

/** Receives existing fixes only. Never starts or extends a location request. */
final class LastAltitude {
    private static volatile LastAltitude preview;
    private final long time;
    private final long meters;
    private final boolean seaLevel;

    private LastAltitude(long time, long meters, boolean seaLevel) {
        this.time = time;
        this.meters = meters;
        this.seaLevel = seaLevel;
    }

    private static boolean hasSeaLevel(Location fix) {
        return Build.VERSION.SDK_INT >= 34 && fix.hasMslAltitude()
                && Double.isFinite(fix.getMslAltitudeMeters());
    }

    static boolean available(Location fix) {
        return fix != null && fix.getTime() > 0 && (hasSeaLevel(fix)
                || (fix.hasAltitude() && Double.isFinite(fix.getAltitude())));
    }

    static synchronized void clearPreview() { preview = null; }

    static void remember(Context context, Location fix, boolean record) {
        if (!available(fix)) return;
        Context app = context.getApplicationContext();
        Store account = new Store(app);
        String scope = account.scope();
        Location copy = new Location(fix);
        ForkJoinPool.commonPool().execute(() -> {
            if (Build.VERSION.SDK_INT >= 34 && !hasSeaLevel(copy)) {
                try {
                    new AltitudeConverter().addMslAltitudeToLocation(app, copy);
                } catch (IOException | IllegalArgumentException unavailable) {
                    // Label the ellipsoid height explicitly if offline conversion fails.
                }
            }
            boolean msl = hasSeaLevel(copy);
            double meters = msl ? copy.getMslAltitudeMeters() : copy.getAltitude();
            LastAltitude sample = new LastAltitude(copy.getTime(), Math.round(meters), msl);
            if (scope.equals(account.scope()) && account.module("timeline")) sample.publish(app, record);
        });
    }

    private void publish(Context context, boolean record) {
        synchronized (LastAltitude.class) {
            if (!record) {
                if (preview == null || time >= preview.time) preview = this;
                return;
            }
            SharedPreferences prefs = Diary.prefs(context);
            if (time <= prefs.getLong("altitude_time", 0)) return;
            prefs.edit().putLong("altitude_time", time).putLong("altitude_m", meters)
                    .putBoolean("altitude_msl", seaLevel).apply();
        }
    }

    static synchronized String label(Context context) {
        SharedPreferences prefs = Diary.prefs(context);
        long time = prefs.getLong("altitude_time", 0);
        LastAltitude sample = preview;
        if (sample == null || sample.time < time) {
            if (time == 0) return "Noch keine Höhe gemessen";
            sample = new LastAltitude(time, prefs.getLong("altitude_m", 0),
                    prefs.getBoolean("altitude_msl", false));
        }
        String measured = new SimpleDateFormat("dd.MM.yyyy HH:mm", Locale.GERMANY)
                .format(new Date(sample.time));
        return "Letzte Höhe · ca. " + sample.meters
                + (sample.seaLevel ? " m ü. M." : " m (GPS, WGS84)") + " · " + measured;
    }
}
