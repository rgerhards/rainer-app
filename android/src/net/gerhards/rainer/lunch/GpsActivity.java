package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.location.GnssStatus;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.Locale;
import java.util.concurrent.TimeUnit;

public final class GpsActivity extends Activity {
    private static final String PROVIDER = LocationManager.GPS_PROVIDER;
    private static final String UNAVAILABLE = "Nicht verfügbar";
    private static final int REQUEST_LOCATION = 52;
    private static final long UPDATE_MS = 1_000L;
    private static final long STALE_MS = 5_000L;
    private static final int PAPER = Color.rgb(249, 246, 238);
    private static final int WHITE = Color.rgb(255, 253, 247);
    private static final int INK = Color.rgb(30, 47, 42);
    private static final int MUTED = Color.rgb(82, 98, 91);
    private static final int GREEN = Color.rgb(29, 82, 66);

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!resumed) return;
            render();
            handler.postDelayed(this, UPDATE_MS);
        }
    };
    private final LocationListener listener = new LocationListener() {
        @Override public void onLocationChanged(Location location) {
            if (!listening) return;
            if (record) {
                long now = SystemClock.elapsedRealtime();
                long durationMs = now - lastLiveCallback;
                if (Diary.live(GpsActivity.this, location, durationMs, firstLiveCallback)) {
                    lastLiveCallback=now;
                    firstLiveCallback=false;
                }
            }
            if (fix == null || location.getElapsedRealtimeNanos() >= fix.getElapsedRealtimeNanos()) {
                fix = location;
                if (LastAltitude.available(location)) lastHeightFix = location;
                renderPosition();
                render();
            }
        }

        @Override public void onProviderDisabled(String provider) {
            fix = null;
            satellitesAt = 0L;
            if (resumed) {
                renderPosition();
                render();
            }
        }

        @Override public void onProviderEnabled(String provider) {
            if (resumed) render();
        }

        @Override public void onStatusChanged(String provider, int status, Bundle extras) {}
    };
    private final GnssStatus.Callback gnss = new GnssStatus.Callback() {
        @Override public void onSatelliteStatusChanged(GnssStatus report) {
            if (!listening) return;
            visibleSatellites = report.getSatelliteCount();
            usedSatellites = 0;
            for (int index = 0; index < visibleSatellites; index++) {
                if (report.usedInFix(index)) usedSatellites++;
            }
            satellitesAt = SystemClock.elapsedRealtime();
            renderSatellites();
        }

        @Override public void onStopped() {
            satellitesAt = 0L;
            if (resumed) renderSatellites();
        }
    };
    private LocationManager locations;
    private Location fix;
    private boolean record;
    private boolean resumed;
    private boolean listening;
    private boolean monitoringSatellites;
    private boolean askedForPermission;
    private int visibleSatellites;
    private int usedSatellites;
    private long satellitesAt;
    private long lastLiveCallback;
    private Location lastHeightFix;
    private boolean firstLiveCallback;
    private TextView status;
    private Button action;
    private TextView altitude;
    private TextView verticalAccuracy;
    private TextView horizontalAccuracy;
    private TextView satellites;
    private TextView latitude;
    private TextView longitude;
    private TextView speed;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        locations = getSystemService(LocationManager.class);
        askedForPermission = state != null && state.getBoolean("askedForPermission");
        record = getIntent().getBooleanExtra("record",false);
        buildScreen();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("askedForPermission", askedForPermission);
        super.onSaveInstanceState(state);
    }

    @Override protected void onResume() {
        super.onResume();
        if (record) Diary.screen(this,true);
        resumed = true;
        startListening();
        renderPosition();
        tick.run();
    }

    @Override protected void onPause() {
        resumed = false;
        handler.removeCallbacks(tick);
        if (monitoringSatellites) locations.unregisterGnssStatusCallback(gnss);
        if (listening) {
            long endedAt = SystemClock.elapsedRealtime();
            locations.removeUpdates(listener);
            if (record) Diary.liveEnd(this, endedAt - lastLiveCallback);
        }
        listening = false;
        monitoringSatellites = false;
        LastAltitude.remember(this, lastHeightFix, record);
        lastHeightFix = null;
        fix = null;
        satellitesAt = 0L;
        if (record) Diary.screen(this,false);
        super.onPause();
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code == REQUEST_LOCATION && resumed) {
            startListening();
            render();
        }
    }

    private boolean hasPermission() {
        return checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasGps() {
        return locations != null && locations.getAllProviders().contains(PROVIDER);
    }

    private void startListening() {
        if (listening || !hasPermission() || !hasGps()) return;
        try {
            if (record) {
                lastLiveCallback = SystemClock.elapsedRealtime();
                firstLiveCallback=true;
            }
            locations.requestLocationUpdates(PROVIDER, UPDATE_MS, 0f, listener, Looper.getMainLooper());
            listening = true;
        } catch (IllegalArgumentException | SecurityException error) {
            return;
        }
        try {
            monitoringSatellites = locations.registerGnssStatusCallback(gnss, handler);
        } catch (UnsupportedOperationException | SecurityException error) {
            // Some devices provide fixes without exposing live satellite data.
        }
    }

    private void requestGpsPermission() {
        if (askedForPermission && !shouldShowRequestPermissionRationale(Manifest.permission.ACCESS_FINE_LOCATION)) {
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", getPackageName(), null)));
            return;
        }
        askedForPermission = true;
        requestPermissions(new String[]{
                Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION
        }, REQUEST_LOCATION);
    }

    private void render() {
        action.setVisibility(View.GONE);
        if (!hasGps()) {
            status.setText("Dieses Gerät stellt kein GPS zur Verfügung.");
        } else if (!hasPermission()) {
            status.setText("Für die GPS-Anzeige ist der genaue Standort erforderlich.");
            showAction("Genauen Standort erlauben", this::requestGpsPermission);
        } else if (!locations.isProviderEnabled(PROVIDER)) {
            status.setText("GPS ist ausgeschaltet.");
            showAction("Standorteinstellungen öffnen",
                    () -> startActivity(new Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)));
        } else if (!listening) {
            status.setText("GPS konnte nicht gestartet werden.");
            showAction("Erneut versuchen", () -> {
                startListening();
                render();
            });
        } else if (fix == null) {
            status.setText("Warte auf GPS-Position …");
        } else {
            long ageMs = Math.max(0L, TimeUnit.NANOSECONDS.toMillis(
                    SystemClock.elapsedRealtimeNanos() - fix.getElapsedRealtimeNanos()));
            status.setText(String.format(Locale.GERMANY, "%s · vor %d s",
                    quality(fix, ageMs), ageMs / 1_000L));
        }
        renderSatellites();
    }

    private void showAction(String label, Runnable callback) {
        action.setText(label);
        action.setOnClickListener(view -> callback.run());
        action.setVisibility(View.VISIBLE);
    }

    private static String quality(Location fix, long ageMs) {
        if (ageMs > STALE_MS) return "Veralteter Fix";
        if (!fix.hasAccuracy()) return "GPS-Position";
        if (fix.getAccuracy() <= 10f) return "Genau";
        if (fix.getAccuracy() <= 30f) return "Mäßig genau";
        return "Ungenau";
    }

    private void renderPosition() {
        if (fix == null) {
            altitude.setText(UNAVAILABLE);
            verticalAccuracy.setText(UNAVAILABLE);
            horizontalAccuracy.setText(UNAVAILABLE);
            latitude.setText(UNAVAILABLE);
            longitude.setText(UNAVAILABLE);
            speed.setText(UNAVAILABLE);
            return;
        }
        boolean hasMsl = Build.VERSION.SDK_INT >= 34 && fix.hasMslAltitude();
        if (hasMsl) {
            altitude.setText(format("%.1f m über mittlerem Meeresspiegel", fix.getMslAltitudeMeters()));
        } else if (fix.hasAltitude()) {
            altitude.setText(format("%.1f m über WGS84-Ellipsoid", fix.getAltitude()));
        } else {
            altitude.setText(UNAVAILABLE);
        }
        if (hasMsl && fix.hasMslAltitudeAccuracy()) {
            verticalAccuracy.setText(format("± %.1f m (Meeresspiegel)", fix.getMslAltitudeAccuracyMeters()));
        } else if (fix.hasVerticalAccuracy()) {
            verticalAccuracy.setText(format("± %.1f m (WGS84)", fix.getVerticalAccuracyMeters()));
        } else {
            verticalAccuracy.setText(UNAVAILABLE);
        }
        horizontalAccuracy.setText(fix.hasAccuracy() ? format("± %.1f m", fix.getAccuracy()) : UNAVAILABLE);
        latitude.setText(format("%.6f°", fix.getLatitude()));
        longitude.setText(format("%.6f°", fix.getLongitude()));
        speed.setText(fix.hasSpeed() ? format("%.1f km/h", fix.getSpeed() * 3.6) : UNAVAILABLE);
    }

    private void renderSatellites() {
        if (satellitesAt == 0L || SystemClock.elapsedRealtime() - satellitesAt > STALE_MS) {
            satellites.setText(UNAVAILABLE);
        } else {
            satellites.setText(String.format(Locale.GERMANY, "%d genutzt · %d sichtbar",
                    usedSatellites, visibleSatellites));
        }
    }

    private void buildScreen() {
        getWindow().setStatusBarColor(PAPER);
        getWindow().setNavigationBarColor(PAPER);
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        ScrollView root = new ScrollView(this);
        root.setBackgroundColor(PAPER);
        root.setFillViewport(true);
        if (Build.VERSION.SDK_INT >= 35) {
            root.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return insets;
            });
        }
        LinearLayout page = column();
        page.setPadding(dp(20), dp(12), dp(20), dp(28));
        root.addView(page);
        setContentView(root);

        Button back = new Button(this);
        back.setText("Zurück");
        back.setAllCaps(false);
        back.setMinHeight(dp(48));
        back.setOnClickListener(view -> finish());
        page.addView(back, new LinearLayout.LayoutParams(-2, -2));
        heading(page, "GPS live", 34, 12);
        status = text("", 17, GREEN);
        add(page, status, 5);
        add(page, text(record ? "Tagebuch aktiv · ab 5 m, bei ungenauem GPS mehr. Am selben Ort alle 5 Minuten. Zurück beendet die Live-Aufzeichnung." : "Nur Anzeige · keine zusätzlichen Tagebuchpunkte.", 15, MUTED), 6);
        action = new Button(this);
        action.setAllCaps(false);
        action.setMinHeight(dp(48));
        action.setVisibility(View.GONE);
        add(page, action, 10);

        LinearLayout position = panel(page, "Position");
        altitude = metric(position, "Höhe");
        latitude = metric(position, "Breitengrad");
        longitude = metric(position, "Längengrad");
        speed = metric(position, "Geschwindigkeit");

        LinearLayout reception = panel(page, "Empfang");
        horizontalAccuracy = metric(reception, "Horizontale Genauigkeit");
        verticalAccuracy = metric(reception, "Vertikale Genauigkeit");
        satellites = metric(reception, "Satelliten");
    }

    private LinearLayout panel(LinearLayout page, String title) {
        LinearLayout panel = column();
        panel.setPadding(dp(16), dp(12), dp(16), dp(16));
        GradientDrawable background = new GradientDrawable();
        background.setColor(WHITE);
        background.setCornerRadius(dp(18));
        panel.setBackground(background);
        heading(panel, title, 21, 0);
        add(page, panel, 16);
        return panel;
    }

    private TextView metric(LinearLayout panel, String label) {
        add(panel, text(label, 15, MUTED), 10);
        TextView value = text(UNAVAILABLE, 18, INK);
        add(panel, value, 0);
        return value;
    }

    private void heading(LinearLayout parent, String label, int size, int margin) {
        TextView heading = text(label, size, INK);
        heading.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        if (Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
        add(parent, heading, margin);
    }

    private TextView text(String label, int size, int color) {
        TextView view = new TextView(this);
        view.setText(label);
        view.setTextColor(color);
        view.setTextSize(size);
        return view;
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private void add(LinearLayout parent, View view, int margin) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(margin);
        parent.addView(view, params);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private static String format(String pattern, double value) {
        return String.format(Locale.GERMANY, pattern, value);
    }
}
