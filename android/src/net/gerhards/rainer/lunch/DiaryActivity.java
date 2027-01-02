package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.location.*;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.util.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import org.json.*;

public final class DiaryActivity extends ModuleActivity {
    @Override String module() { return trackOnly() ? "tracks" : "timeline"; }

    private boolean trackOnly() { return getIntent().getBooleanExtra("tracks", false); }
    private static final DateTimeFormatter CLOCK = DateTimeFormatter.ofPattern("dd.MM. HH:mm", Locale.GERMANY);
    private static final int[] INTERVAL_SECONDS = {60, 120, 150, 300, 600};
    private SharedPreferences prefs;
    private LinearLayout body;
    private AppStyle ui;
    private TextView recording, status, charge, network, restAvailability;
    private BatteryChart chart;
    private CheckBox activityLog, activityFix, deepFix, deepDrive;
    private CheckBox samples;
    private TextView activityStatus, sampleStatus;
    private TextView trackStatus, trackHint, rentalHint;
    private LinearLayout trackCard;
    private Switch flightPause;
    private Button trackStart, trackStop;
    private CheckBox autoEnd;
    private LinearLayout gpsCard;
    private int pendingTrackMinutes;
    private Button start, stop, window, verifyHome, completeHome;
    private PlaceCapture placeCapture;
    private final Handler timer = new Handler(Looper.getMainLooper());
    private static final int GREEN = AppStyle.GREEN, INK = AppStyle.INK, AMBER = 0xffa3550b;
    private final Runnable update = new Runnable() {
        public void run() {
            refresh();
            timer.postDelayed(this, 5000);
        }
    };

    private int dp(int size) { return Math.round(size*getResources().getDisplayMetrics().density); }
    private TextView label(String text, int size) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(size);
        t.setTextColor(INK);
        t.setPadding(0,dp(size>18?16:6),0,dp(6));
        if (size>18) t.setTypeface(Typeface.DEFAULT_BOLD);
        body.addView(t);
        return t;
    }

    private Button action(String title, Runnable run) {
        return button(title, v -> run.run());
    }

    private Button button(String title, View.OnClickListener run) {
        Button b = ui.button(title,false,run);
        ui.add(body,b,9);
        return b;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = Diary.prefs(this);
        ui = new AppStyle(this);
        LinearLayout page=ui.page(trackOnly() ? "Tracks" : "Standort & Akku");
        body=ui.card(page,"Aufzeichnung");
        recording = label("",16);
        start = ui.button("",true,v -> duration());
        ui.add(body,start,10);
        stop = action("Aufzeichnung beenden",()->{
            Tracking.stop(this);
            refresh();
        });
        flightPause = new Switch(this);
        flightPause.setText("Flugpause für Standortscans");
        flightPause.setTextColor(INK);
        flightPause.setTextSize(15);
        flightPause.setMinHeight(dp(48));
        flightPause.setSwitchPadding(dp(10));
        flightPause.setChecked(Tracking.flightPaused(this));
        flightPause.setOnCheckedChangeListener((view, paused) -> {
            if (Tracking.flightPaused(this) == paused) return;
            Tracking.setFlightPaused(this, paused);
            refresh();
        });
        ui.add(body, flightPause, 8);
        label("Schalte die Flugpause nach der Landung aus, um Standortscans wieder zu erlauben. Sie wirkt unabhängig vom Android-Flugmodus. "
            + "Ohne Pause erkennt die App einen wahrscheinlichen Flug nach zwei passenden Messungen. Im Flug versucht sie etwa alle 20 Minuten "
            + "eine Messung mit 200 m Zielgenauigkeit. Am Boden gilt der normale Messtakt.", 14);
        body=trackCard=ui.card(page,"Trackmodus");
        trackStatus=label("",16);
        trackStart=ui.button("Track starten",true,v -> trackDuration());
        ui.add(body,trackStart,9);
        trackStop=action("Track beenden",()->{ Tracking.stopTrack(this); refresh(); });
        label("Für Spaziergänge und Wanderungen. GPS alle 2 Sekunden, bei Stillstand bis zu 2 Minuten. Ersetzt vorübergehend die Einzelmessungen und verbraucht mehr Akku. Nach dem Abgleich unter Tracks und in der Zeitachse.",14);
        autoEnd=new CheckBox(this);
        autoEnd.setText("Bei Fahrt im eigenen Fahrzeug beenden");
        autoEnd.setTextColor(INK);
        autoEnd.setChecked(prefs.getBoolean(AdaptiveTrack.AUTO_END,true));
        autoEnd.setOnClickListener(v -> {
            prefs.edit().putBoolean(AdaptiveTrack.AUTO_END,autoEnd.isChecked()).apply();
            Tracking.bluetoothLogChanged();
            refresh();
        });
        body.addView(autoEnd);
        trackHint=label("",14);
        if (!trackOnly()) action("Eigene Fahrzeuge",()->Vehicles.open(this));
        CheckBox rental=new CheckBox(this);
        rental.setText("Autofahrten auch ohne Bluetooth erkennen");
        rental.setTextColor(INK);
        rental.setChecked(prefs.getBoolean(AdaptiveTrack.RENTAL,false));
        rental.setOnClickListener(v -> {
            prefs.edit().putBoolean(AdaptiveTrack.RENTAL,rental.isChecked()).apply();
            Tracking.rentalChanged();
            refresh();
        });
        body.addView(rental);
        label("Optional für Mietwagen. Nach mindestens 3 Minuten plausibler Fahrt bleiben 60 Sekunden zum Widersprechen. „Weiter aufzeichnen“ oder Wegwischen schützt den restlichen Track vor dieser Erkennung. Busse können wie Autos wirken.",14);
        rentalHint=label("",14);
        body=gpsCard=ui.card(page,"GPS live");
        action("GPS live · ins Tagebuch aufzeichnen",()->startActivity(new Intent(this,GpsActivity.class).putExtra("record",true)));
        action("GPS live · nur anzeigen",()->startActivity(new Intent(this,GpsActivity.class)));
        body=ui.card(page,"Messprotokoll");
        status = label("",16);
        label("Die App speichert Standorte, Messdauer, Akkustand und Stromanschluss verschlüsselt in der Warteschlange und überträgt sie bei Kopplung an dein Family-Konto. Die Aufzeichnung läuft auch bei ausgeschaltetem Bildschirm.",14);
        body=ui.card(page,"Telefonakku");
        charge = label("",16);
        chart = new BatteryChart();
        body.addView(chart,new LinearLayout.LayoutParams(-1,dp(105)));
        label("Nur während der Aufzeichnung · letzte 24 Stunden. Grün ohne Kabel, Orange am Strom. Der Verbrauch umfasst das ganze Telefon.",14);
        body=ui.card(page,"Synchronisation");
        network = label("",15);
        completeHome = action("Heimnetz-Koordinaten ergänzen", () ->
            editArea(null,null,true,new Store(this).wifiGeneration()));
        action("Jetzt synchronisieren",()->{
            if (!new Store(this).paired()) { toast("Bitte zuerst auf der Startseite koppeln."); return; }
            SyncJob.requestNow(this);
            toast("Abgleich vorgemerkt");
        });
        action("Bekannte Orte", this::chooseWifiPlace);
        label("Die Standortpause braucht ein zugeordnetes WLAN und eine passende Standortmessung. Orte, WLAN-Namen und Bereiche werden mit deinem Webkonto abgeglichen.",14);
        verifyHome = action("Bekannten Ort prüfen", () -> {
            if (Tracking.flightPaused(this)) toast("Schalte für GPS-Messungen die Flugpause aus.");
            else if (allowWifiLocation()) WifiStay.verify(this);
        });
        CheckBox hourly = new CheckBox(this);
        hourly.setText("Etwa stündlich synchronisieren");
        hourly.setChecked(prefs.getBoolean("hourly",true));
        hourly.setOnCheckedChangeListener((v,on)->{
            prefs.edit().putBoolean("hourly",on).apply();
            if (new Store(this).canSync()) SyncJob.watch(this);
        });
        body.addView(hourly);
        CheckBox quick = new CheckBox(this);
        quick.setText("Standortdaten alle 5 Minuten synchronisieren");
        quick.setTextColor(INK);
        quick.setMinHeight(dp(48));
        quick.setChecked(prefs.getBoolean(DiaryUpload.ENABLED,false));
        quick.setOnCheckedChangeListener((v,on) ->
            prefs.edit().putBoolean(DiaryUpload.ENABLED,on).apply());
        body.addView(quick);
        label("Nur bei neuen Standortpunkten, Messungen, Ruhephasen oder Diagnosedaten im Heimnetz oder VPN. Frühestens nach 5 Minuten, ohne das Handy zu wecken. Im Ruhezustand kann es länger dauern.",14);
        label("Das konfigurierte Heimnetz und ein VPN lösen einen Abgleich aus. Ohne Verbindung bleiben Punkte auf dem Telefon.",14);
        body=ui.card(page,"Messungen");
        CheckBox homeTest = new CheckBox(this);
        homeTest.setText("Auch im Heimnetz messen (Doze-Test)");
        homeTest.setTextColor(INK);
        homeTest.setMinHeight(dp(48));
        homeTest.setChecked(prefs.getBoolean(WifiStay.HOME_TEST, false));
        CheckBox diagnostics = new CheckBox(this);
        diagnostics.setText("Erweiterte Android-Diagnose");
        diagnostics.setTextColor(INK);
        diagnostics.setMinHeight(dp(48));
        diagnostics.setChecked(PowerDiagnostics.enabled(this));
        diagnostics.setOnClickListener(v -> {
            prefs.edit().putBoolean(PowerDiagnostics.ENABLED, diagnostics.isChecked()).apply();
            Tracking.diagnosticsChanged(false);
            refresh();
        });
        homeTest.setOnCheckedChangeListener((view, checked) -> {
            prefs.edit().putBoolean(WifiStay.HOME_TEST, checked).apply();
            diagnostics.setChecked(PowerDiagnostics.enabled(this));
            Tracking.diagnosticsChanged(true);
            if (WifiStay.confirmedHome()) Tracking.wifiChanged(true, true);
            refresh();
        });
        body.addView(homeTest);
        label("Normalerweise pausiert GPS an erkannten Orten. Der Test hebt im bestätigten Heimnetz auch die Stillstandspause auf. Light Doze erlaubt Messversuche, In Deep Doze pausiert der Messtakt. Der Test kann mehr Akku verbrauchen.",14);
        body.addView(diagnostics);
        label("Während der Aufzeichnung werden Bildschirm, Entsperrung, Doze, Energiesparmodus, Akku und Bewegungsereignisse protokolliert und synchronisiert. Die Diagnose folgt dem Heimnetztest, bis du sie separat einstellst.",14);
        CheckBox wifiLog = new CheckBox(this);
        wifiLog.setText("WLAN-Verbindungen protokollieren");
        wifiLog.setTextColor(INK);
        wifiLog.setMinHeight(dp(48));
        wifiLog.setChecked(prefs.getBoolean(WifiDiagnostics.ENABLED,false));
        wifiLog.setOnCheckedChangeListener((view,on)->{
            prefs.edit().putBoolean(WifiDiagnostics.ENABLED,on).apply();
            Tracking.wifiLogChanged();
        });
        body.addView(wifiLog);
        label("Nur während der Aufzeichnung. Verbindung und Trennung werden mit einer Kennung pro WLAN-Name synchronisiert, sofern Android ihn freigibt. Gleiche Namen ergeben auf diesem Telefon dieselbe Kennung. Die Diagnose enthält weder WLAN-Namen noch Geräteadressen.",14);
        bluetoothLog=new CheckBox(this);
        bluetoothLog.setText("Bluetooth-Verbindungen protokollieren");
        bluetoothLog.setTextColor(INK);
        bluetoothLog.setMinHeight(dp(48));
        bluetoothLog.setChecked(prefs.getBoolean(BluetoothDiagnostics.ENABLED,false));
        bluetoothLog.setOnClickListener(v -> {
            if (bluetoothLog.isChecked() && !BluetoothDiagnostics.allowed(this)) {
                bluetoothLog.setChecked(false);
                requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT},65);
            } else setBluetoothLog(bluetoothLog.isChecked());
        });
        body.addView(bluetoothLog);
        label("Nur während der Aufzeichnung. Bei gekoppelten Geräten werden Verbindung und Trennung mit Uhrzeit, Geräteklasse und einer Kennung pro Gerät synchronisiert. Bei Autoradios lösen sie auch eine Standortmessung aus. Namen und Bluetooth-Adressen werden nicht gespeichert.",14);
        activityLog = new CheckBox(this);
        activityLog.setText("Aktivitätswechsel protokollieren");
        activityLog.setTextColor(INK);
        activityLog.setMinHeight(dp(48));
        activityLog.setOnClickListener(v -> {
            boolean on = activityLog.isChecked();
            if (on && !ActivityTransitions.allowed(this)) {
                requestPermissions(new String[]{Manifest.permission.ACTIVITY_RECOGNITION}, 61);
                return;
            }
            setActivityLog(on);
        });
        body.addView(activityLog);
        activityFix = new CheckBox(this);
        activityFix.setText("Bei Bewegungsbeginn und Fahrtende Standort messen");
        activityFix.setTextColor(INK);
        activityFix.setMinHeight(dp(48));
        activityFix.setOnClickListener(v -> {
            prefs.edit().putBoolean(ActivityTransitions.MEASURE,activityFix.isChecked()).apply();
            refresh();
        });
        body.addView(activityFix);
        label("Bei erkanntem Fahrtbeginn und Fahrtende wird auch an erkannten Orten eine möglichst genaue GPS-Position erfasst.",14);
        deepFix = new CheckBox(this);
        deepFix.setText("Einzelmessung bei Bewegung auch in Deep Doze");
        deepFix.setTextColor(INK);
        deepFix.setMinHeight(dp(48));
        deepFix.setOnClickListener(v ->
            prefs.edit().putBoolean(ActivityTransitions.DEEP,deepFix.isChecked()).apply());
        body.addView(deepFix);
        label(Build.VERSION.SDK_INT < 31 ? "Diese Option benötigt Android 12 oder neuer." :
            "Erlaubt auch Messungen bei Bewegung und Fahrzeugereignissen in Deep Doze. Kein zusätzlicher Wecker. Android kann die Messung verzögern oder verhindern.",14);
        deepDrive = new CheckBox(this);
        deepDrive.setText("Bei Autofahrten auch in Deep Doze messen");
        deepDrive.setTextColor(INK);
        deepDrive.setMinHeight(dp(48));
        deepDrive.setEnabled(Build.VERSION.SDK_INT >= 31);
        deepDrive.setOnClickListener(v -> {
            prefs.edit().putBoolean(ActivityTransitions.DEEP_DRIVE,deepDrive.isChecked()).apply();
            Tracking.deepDriveChanged();
        });
        body.addView(deepDrive);
        label(Build.VERSION.SDK_INT < 31 ? "Diese Option benötigt Android 12 oder neuer." :
            "Experimentell. Bei erkannter Autofahrt versucht die App auch in Deep Doze, den Messtakt einzuhalten. Android kann Messungen verzögern oder verhindern.",14);
        activityStatus = label("",14);
        label("Google Play-Dienste erkennen Fahrzeug, Gehen, Laufen, Radfahren und Stillstand. Während der Aufzeichnung werden Wechsel separat synchronisiert. Die regulären Messungen pausieren weiterhin an erkannten Orten.",14);
        samples=new CheckBox(this);
        samples.setText("Aktivität passiv protokollieren");
        samples.setTextColor(INK);
        samples.setMinHeight(dp(48));
        samples.setOnClickListener(v -> {
            if (samples.isChecked() && !ActivityTransitions.allowed(this)) {
                requestPermissions(new String[]{Manifest.permission.ACTIVITY_RECOGNITION},64);
            } else setSamples(samples.isChecked());
        });
        body.addView(samples);
        sampleStatus=label("",14);
        label("Nur zur Diagnose während der Aufzeichnung. Speichert vorhandene Einschätzungen der Google Play-Dienste mit Konfidenzwerten höchstens alle 2,5 Minuten. Meldungen können ausbleiben. Keine zusätzlichen Standortmessungen oder Wecker.",14);
        label("Messintervall für manuelle und automatische Aufzeichnungen",16);
        button(intervalLabel(Tracking.intervalSeconds(this)), v -> chooseInterval((Button) v));
        CheckBox rest = new CheckBox(this);
        rest.setText("GPS bei erkannter Ruhe pausieren");
        rest.setTextColor(INK);
        rest.setMinHeight(dp(48));
        rest.setEnabled(RestMonitor.supported(this));
        rest.setChecked(rest.isEnabled() && prefs.getBoolean("rest_enabled", true));
        rest.setOnCheckedChangeListener((view, checked) -> {
            prefs.edit().putBoolean("rest_enabled", checked).apply();
            Tracking.samplingChanged();
            refresh();
        });
        body.addView(rest);
        restAvailability = label("",14);
        restAvailability.setBackground(ui.surface(AppStyle.PAPER,12,0));
        restAvailability.setPadding(dp(12),dp(10),dp(12),dp(10));
        label("Kurze Besuche zwischen zwei Messungen können fehlen. Android kann Messungen verzögern.",14);
        choice("Zielgenauigkeit", "accuracy", new int[]{10,20,30}," m",20);
        body=ui.card(page,"Automatik");
        window = action("",this::configure);
        action("App-Berechtigungen öffnen",()->settings(Settings.ACTION_APPLICATION_DETAILS_SETTINGS));
        if (trackOnly()) {
            for (int i=1; i<page.getChildCount(); i++) {
                View section = page.getChildAt(i);
                if (section != trackCard) section.setVisibility(View.GONE);
            }
            autoEnd.setVisibility(View.GONE);
            trackHint.setVisibility(View.GONE);
        }
    }

    private String placeSummary(JSONArray rows) {
        StringBuilder text=new StringBuilder();
        for (WifiPlaces.Place p:WifiPlaces.parse(rows)) {
            text.append("\n").append(p.label()).append(" · ").append(p.networkLabel())
                .append(p.home?" · Heimnetz":"").append(p.pause?" · Pause an":" · Pause aus")
                .append("\n").append(p.lat).append(", ").append(p.lon).append(" · ").append(p.radius).append(" m");
        }
        return text.length()==0?" keine Orte":text.toString();
    }

    private void resolvePlaces(Store store,boolean web,long generation) {
        secureDialog().setTitle(web?"Alle Orte vom Server übernehmen?":"Alle Orte vom Telefon übernehmen?")
            .setMessage(web?"Die lokale Liste wird ersetzt.":"Die Liste im Web wird beim nächsten Abgleich ersetzt.")
            .setNegativeButton("Abbrechen",null)
            .setPositiveButton("Übernehmen",(d,i)->{
                try {
                    store.resolveWifi(web,generation);
                    if (web) wifiPlacesChanged();
                    else { SyncJob.requestNow(this); refresh(); }
                } catch (Exception changed) { toast("Bitte bekannte Orte erneut öffnen."); }
            }).show();
    }

    private void chooseWifiPlace() {
        Store store=new Store(this);
        long generation=store.wifiGeneration();
        if (store.wifiConflictNeedsRefresh()) {
            secureDialog().setTitle("Abgleich der bekannten Orte")
                .setMessage("Lade die vollständige Liste aus dem Web, bevor du den bestehenden Konflikt auflöst.")
                .setPositiveButton("Jetzt synchronisieren",(d,i)->SyncJob.requestNow(this))
                .setNegativeButton("Schließen",null).show();
            return;
        }
        if (store.wifiConflict()) {
            try {
                secureDialog().setTitle("Bekannte Orte auf beiden Seiten geändert")
                    .setMessage("Bitte eine vollständige Liste auswählen. Bis dahin bleiben beide erhalten.\n\nTelefon:"
                        +placeSummary(store.wifiPlaces())+"\n\nWeb:"+placeSummary(store.wifiRemote()))
                    .setPositiveButton("Web",(d,i)->resolvePlaces(store,true,generation))
                    .setNegativeButton("Telefon",(d,i)->resolvePlaces(store,false,generation))
                    .setNeutralButton("Später",null).show();
            } catch (JSONException changed) { toast("Bitte bekannte Orte erneut öffnen."); }
            return;
        }
        List<WifiPlaces.Place> places = WifiPlaces.list(this);
        Map<String,List<WifiPlaces.Place>> groups=new LinkedHashMap<>();
        for (WifiPlaces.Place p:places) groups.computeIfAbsent(p.poi,k->new ArrayList<>()).add(p);
        List<List<WifiPlaces.Place>> pois=new ArrayList<>(groups.values());
        boolean incomplete=incompleteHome();
        List<String> options=new ArrayList<>();
        for (List<WifiPlaces.Place> group:pois) {
            WifiPlaces.Place p=group.get(0);
            options.add(p.name+(p.home?" · Heimnetz":"")+"\n"+p.networkLabel()
                +" · "+group.size()+(group.size()==1?" Bereich":" Bereiche"));
        }
        if (incomplete) options.add("Heimnetz-Koordinaten ergänzen · "+WifiPlaces.displaySsid(prefs.getString("home",null)));
        options.add("Ort hinzufügen");
        secureDialog().setTitle("Bekannte Orte")
            .setItems(options.toArray(new String[0]),(dialog,index)->{
                if (index<pois.size()) chooseArea(pois.get(index), generation);
                else editArea(null,null,incomplete && index==pois.size(), generation);
            }).setNegativeButton("Schließen",null).show();
    }

    private void chooseArea(List<WifiPlaces.Place> group, long generation) {
        WifiPlaces.Place first=group.get(0);
        String[] items=new String[group.size()+2];
        items[0] = "Ort und WLANs bearbeiten";
        for (int i=0;i<group.size();i++) {
            WifiPlaces.Place p=group.get(i);
            items[i+1]=(p.area.isEmpty()?"Bereich "+(i+1):p.area)+" · "+p.radius+" m"
                +String.format(Locale.GERMANY,"\n%.5f° · %.5f°",p.lat,p.lon);
        }
        items[group.size()+1]="Bereich hinzufügen";
        secureDialog().setTitle(first.name)
            .setItems(items,(d,i)->{
                if (i == 0) editPlaceSettings(first, generation);
                else editArea(i<=group.size()?group.get(i-1):null,first,false,generation);
            })
            .setNeutralButton("Ort löschen",(d,i)->confirmPlaceRemoval(first,true,generation,()->{}))
            .setNegativeButton("Zurück",(d,i)->chooseWifiPlace()).show();
    }

    private EditText placeField(LinearLayout form, String title, String value, int type) {
        TextView fieldLabel = new TextView(this);
        fieldLabel.setText(title);
        EditText field = new EditText(this);
        field.setId(View.generateViewId());
        fieldLabel.setLabelFor(field.getId());
        field.setInputType(type);
        field.setSingleLine();
        field.setText(value);
        form.addView(fieldLabel);
        form.addView(field);
        return field;
    }

    private boolean incompleteHome() {
        return prefs.contains("home") && WifiPlaces.home(this) == null;
    }

    private LinearLayout placeForm() {
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        form.setPadding(dp(24), dp(12), dp(24), dp(8));
        return form;
    }

    private Button placeButton(LinearLayout parent, String label, Runnable action) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setText(label);
        button.setMinHeight(dp(48));
        if (action != null) button.setOnClickListener(v -> action.run());
        parent.addView(button);
        return button;
    }

    private final class PlaceSettings {
        private final EditText name;
        private final LinearLayout networks;
        private final Map<EditText,String> originals = new LinkedHashMap<>();
        private final CheckBox home;
        private final Switch pause;
        private final Button addNetwork;

        PlaceSettings(LinearLayout form, WifiPlaces.Place place, boolean completing) {
            name=placeField(form,"Ortsname",completing?"Zuhause":place==null?"":place.name,InputType.TYPE_CLASS_TEXT);
            networks = new LinearLayout(DiaryActivity.this);
            networks.setOrientation(LinearLayout.VERTICAL);
            form.addView(networks);
            addNetwork = placeButton(form,"Weiteres WLAN hinzufügen",()->addNetwork(null,true));
            placeButton(form,"Verbundenes WLAN übernehmen",this::useConnected);
            if (place != null) {
                for (String ssid : place.ssids) addNetwork(ssid,false);
            } else {
                addNetwork(completing ? prefs.getString("home",null) : null,false);
            }
            pause = new Switch(DiaryActivity.this);
            pause.setText("Standortmessung an diesem Ort pausieren");
            pause.setChecked(place == null || place.pause);
            pause.setMinHeight(dp(48));
            form.addView(pause);
            home = new CheckBox(DiaryActivity.this);
            home.setText("Als Heimnetz für die Synchronisation verwenden");
            home.setChecked(completing || (place != null && place.home));
            home.setEnabled(!completing);
            home.setMinHeight(dp(48));
            form.addView(home);
        }

        private void addNetwork(String raw, boolean focus) {
            if (originals.size() >= WifiPlaces.MAX_SSIDS) {
                toast("Pro Ort sind bis zu acht WLANs möglich.");
                return;
            }
            LinearLayout row = new LinearLayout(DiaryActivity.this);
            row.setOrientation(LinearLayout.VERTICAL);
            networks.addView(row);
            EditText field = placeField(row,"WLAN-Name (SSID)",WifiPlaces.displaySsid(raw),
                InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
            originals.put(field,raw);
            placeButton(row,"Dieses WLAN entfernen",()->{
                if (originals.size() == 1) {
                    originals.put(field,null);
                    field.setText("");
                } else {
                    originals.remove(field);
                    networks.removeView(row);
                    addNetwork.setEnabled(true);
                }
            });
            addNetwork.setEnabled(originals.size() < WifiPlaces.MAX_SSIDS);
            if (focus) field.requestFocus();
        }

        private void useConnected() {
            if (!allowWifiLocation()) return;
            String connected = SyncJob.wifi(DiaryActivity.this);
            if (connected == null) {
                toast("WLAN verbinden und Standort einschalten.");
                return;
            }
            String label = WifiPlaces.displaySsid(connected);
            EditText empty = null;
            for (EditText field : originals.keySet()) {
                String value = field.getText().toString();
                if (value.equals(label)) {
                    originals.put(field,connected);
                    return;
                }
                if (empty == null && value.isEmpty()) empty = field;
            }
            if (empty == null) addNetwork(connected,false);
            else {
                originals.put(empty,connected);
                empty.setText(label);
            }
        }

        private List<String> ssids() {
            List<String> values = new ArrayList<>();
            for (Map.Entry<EditText,String> original : originals.entrySet()) {
                String value = original.getKey().getText().toString();
                if (value.isEmpty()) continue;
                String raw = original.getValue();
                values.add(value.equals(WifiPlaces.displaySsid(raw)) ? raw : WifiPlaces.rawSsid(value));
            }
            return values;
        }

        WifiPlaces.Place entry(String id, String poi, String area, double lat, double lon, int radius) {
            return new WifiPlaces.Place(id,poi,area,name.getText().toString().trim(),
                ssids(),lat,lon,radius,home.isChecked(),pause.isChecked());
        }
    }

    private AlertDialog.Builder placeEditor(LinearLayout form, String title) {
        ScrollView scroll = new ScrollView(this);
        scroll.addView(form);
        return secureDialog().setTitle(title).setView(scroll)
            .setNegativeButton("Abbrechen", null).setPositiveButton("Speichern", null);
    }

    private void editPlaceSettings(WifiPlaces.Place place, long generation) {
        LinearLayout form = placeForm();
        PlaceSettings settings = new PlaceSettings(form,place,false);
        AlertDialog dialog = placeEditor(form,"Ort und WLANs bearbeiten").create();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            WifiPlaces.Place entry = settings.entry(place.id,place.poi,place.area,place.lat,place.lon,place.radius);
            saveKnownPlace(dialog,entry,generation);
        });
    }

    private void editArea(WifiPlaces.Place place, WifiPlaces.Place group, boolean completing, long generation) {
        LinearLayout form = placeForm();
        PlaceSettings settings = group == null ? new PlaceSettings(form,null,completing) : null;
        int decimal = InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_SIGNED
            | InputType.TYPE_NUMBER_FLAG_DECIMAL;
        EditText area=placeField(form,"Name des Bereichs (optional)",place==null?"":place.area,InputType.TYPE_CLASS_TEXT);
        EditText lat = placeField(form, "Breitengrad", place == null ? "" : Double.toString(place.lat), decimal);
        EditText lon = placeField(form, "Längengrad", place == null ? "" : Double.toString(place.lon), decimal);
        Button capture = placeButton(form,"Aktuelle GPS-Koordinaten übernehmen",null);
        TextView gpsStatus = new TextView(this);
        gpsStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        form.addView(gpsStatus);
        EditText radius = placeField(form, "Radius in Metern (25–1000)",
            Integer.toString(place != null ? place.radius : group != null ? group.radius : WifiPlaces.DEFAULT_RADIUS),
            InputType.TYPE_CLASS_NUMBER);
        AlertDialog.Builder builder = placeEditor(form, completing ? "Heimnetz-Koordinaten ergänzen"
            : group == null ? "Ort hinzufügen" : place == null ? "Bereich hinzufügen" : "Bereich bearbeiten");
        boolean lastArea = place != null && WifiPlaces.list(this).stream().filter(p->p.poi.equals(place.poi)).count()==1;
        if (place != null) builder.setNeutralButton(lastArea?"Ort löschen":"Bereich löschen",null);
        AlertDialog dialog = builder.create();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
        PlaceCapture request = new PlaceCapture(lat, lon, gpsStatus, capture);
        dialog.setOnDismissListener(d -> {
            request.stop();
            if (placeCapture == request) placeCapture = null;
        });
        capture.setOnClickListener(v -> {
            if (Tracking.flightPaused(this)) {
                gpsStatus.setText("Schalte für GPS-Messungen die Flugpause aus.");
            } else if (allowWifiLocation()) {
                placeCapture = request;
                request.start();
            }
        });
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            try {
                String id=place==null?UUID.randomUUID().toString():place.id;
                String areaName = area.getText().toString().trim();
                double latitude = decimalDegrees(lat);
                double longitude = decimalDegrees(lon);
                int meters = Integer.parseInt(radius.getText().toString().trim());
                WifiPlaces.Place entry = settings != null
                    ? settings.entry(id,id,areaName,latitude,longitude,meters)
                    : new WifiPlaces.Place(id,group.poi,areaName,group.name,group.ssids,
                        latitude,longitude,meters,group.home,group.pause);
                saveKnownPlace(dialog,entry,generation);
            } catch (IllegalArgumentException invalid) {
                toast("Koordinaten und Radius von 25 bis 1000 m prüfen.");
            }
        });
        if (place != null) dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(v ->
            confirmPlaceRemoval(place,lastArea,generation,dialog::dismiss));
    }

    private void saveKnownPlace(AlertDialog dialog, WifiPlaces.Place entry, long generation) {
        if (!WifiPlaces.validSsids(entry.ssids)) {
            toast("Gib ein bis acht verschiedene WLAN-Namen ein. Pro Name sind bis zu 64 UTF-8-Bytes ohne Zeilenumbruch erlaubt.");
            return;
        }
        try {
            WifiPlaces.save(this,entry,generation);
            dialog.dismiss();
            wifiPlacesChanged();
        } catch (ConcurrentModificationException changed) {
            toast("Die bekannten Orte wurden geändert. Bitte erneut öffnen.");
        } catch (IllegalArgumentException invalid) {
            toast("Ortsname (max. 80 Zeichen), Bereich (max. 60), Koordinaten und Radius von 25 bis 1000 m prüfen.");
        } catch (Exception failure) {
            toast("Der Ort konnte nicht gespeichert werden.");
        }
    }

    private void confirmPlaceRemoval(WifiPlaces.Place place, boolean whole, long generation, Runnable done) {
        secureDialog().setTitle(whole?"Ort löschen?":"Bereich löschen?")
            .setMessage(whole?place.name+" und alle zugehörigen Bereiche werden gelöscht.":place.label())
            .setNegativeButton("Abbrechen",null)
            .setPositiveButton("Löschen",(dialog,index)->{
                try {
                    if (whole) WifiPlaces.removePlace(this,place.poi,generation);
                    else WifiPlaces.remove(this,place.id,generation);
                    done.run();
                    wifiPlacesChanged();
                } catch (ConcurrentModificationException changed) {
                    toast("Die bekannten Orte wurden geändert. Bitte erneut öffnen.");
                } catch (Exception failure) {
                    toast(whole?"Der Ort konnte nicht gelöscht werden.":"Der Bereich konnte nicht gelöscht werden.");
                }
            }).show();
    }

    private void wifiPlacesChanged() {
        if (WifiPlaces.home(this) != null) prefs.edit().remove("home").apply();
        WifiStay.changed(this);
        if (new Store(this).canSync()) SyncJob.schedule(this);
        refresh();
    }

    private boolean allowWifiLocation() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
            return true;
        }
        toast("Bitte genauen Standort erlauben und erneut versuchen.");
        requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION,
            Manifest.permission.ACCESS_FINE_LOCATION}, 10);
        return false;
    }

    private static double decimalDegrees(EditText field) {
        return Double.parseDouble(field.getText().toString().trim().replace(',', '.'));
    }

    private final class PlaceCapture implements LocationListener {
        private final EditText lat, lon;
        private final TextView message;
        private final Button capture;
        private final LocationManager manager = getSystemService(LocationManager.class);
        private final Runnable timeout = this::finish;
        private Location best;
        private long started;

        PlaceCapture(EditText lat, EditText lon, TextView message, Button capture) {
            this.lat = lat;
            this.lon = lon;
            this.message = message;
            this.capture = capture;
        }

        void start() {
            if (started != 0) return;
            if (manager == null || !manager.isProviderEnabled(LocationManager.GPS_PROVIDER)) {
                message.setText("GPS einschalten oder Koordinaten eingeben.");
                return;
            }
            started = SystemClock.elapsedRealtimeNanos();
            capture.setEnabled(false);
            message.setText("GPS-Position wird gesucht …");
            try {
                manager.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000, 0, this, Looper.getMainLooper());
                timer.postDelayed(timeout, 40_000L);
            } catch (IllegalArgumentException | SecurityException unavailable) {
                finish();
            }
        }

        @Override public void onLocationChanged(Location location) {
            if (started == 0 || location.getElapsedRealtimeNanos() < started || !location.hasAccuracy()
                    || !Float.isFinite(location.getAccuracy()) || location.getAccuracy() <= 0) return;
            if (best == null || location.getAccuracy() < best.getAccuracy()) best = new Location(location);
            if (best.getAccuracy() <= 30) finish();
        }

        @Override public void onProviderDisabled(String provider) {
            if (started != 0) finish();
        }
        @Override public void onProviderEnabled(String provider) {}
        @Override public void onStatusChanged(String provider, int status, Bundle extras) {}

        private void finish() {
            Location location = best;
            stop();
            if (location == null || location.getAccuracy() > 150) {
                message.setText("Keine ausreichend genaue GPS-Position. Koordinaten können eingegeben werden.");
                return;
            }
            lat.setText(Double.toString(location.getLatitude()));
            lon.setText(Double.toString(location.getLongitude()));
            message.setText("GPS-Position übernommen · ±" + Math.round(location.getAccuracy()) + " m");
        }

        void pauseForFlight() {
            if (started == 0) return;
            stop();
            message.setText("GPS-Messung wegen Flugpause beendet.");
        }

        void stop() {
            if (started != 0) manager.removeUpdates(this);
            timer.removeCallbacks(timeout);
            started = 0;
            best = null;
            capture.setEnabled(true);
        }
    }

    private static String intervalLabel(int seconds) {
        return seconds % 60 == 0 ? seconds / 60 + " min"
                : String.format(Locale.GERMANY, "%.1f min", seconds / 60d);
    }

    private void chooseInterval(Button button) {
        String[] items = new String[INTERVAL_SECONDS.length];
        int current = Tracking.intervalSeconds(this);
        int selected = -1;
        for (int i = 0; i < INTERVAL_SECONDS.length; i++) {
            items[i] = intervalLabel(INTERVAL_SECONDS[i]);
            if (INTERVAL_SECONDS[i] == current) selected = i;
        }
        secureDialog().setTitle("Messintervall")
            .setSingleChoiceItems(items, selected, (dialog, index) -> {
                int seconds = INTERVAL_SECONDS[index];
                prefs.edit().putInt("interval_s", seconds).apply();
                Tracking.samplingChanged();
                button.setText(intervalLabel(seconds));
                dialog.dismiss();
                refresh();
            }).setNegativeButton("Abbrechen", null).show();
    }

    private void choice(String title, String key, int[] values, String unit, int fallback) {
        label(title,16);
        RadioGroup group = new RadioGroup(this);
        group.setOrientation(RadioGroup.HORIZONTAL);
        for (int value : values) {
            RadioButton radio = new RadioButton(this);
            radio.setId(View.generateViewId());
            radio.setText(value+unit);
            radio.setTextColor(INK);
            radio.setMinHeight(dp(48));
            radio.setOnClickListener(v -> {
                prefs.edit().putInt(key,value).apply();
                Tracking.samplingChanged();
            });
            group.addView(radio,new RadioGroup.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
            if (prefs.getInt(key, fallback) == value) group.check(radio.getId());
        }
        body.addView(group);
    }

    private void setSamples(boolean enabled) {
        prefs.edit().putBoolean(ActivitySamples.ENABLED,enabled).apply();
        ActivitySamples.refresh(this);
        refresh();
    }

    private void setActivityLog(boolean enabled) {
        SharedPreferences.Editor edit = prefs.edit().putBoolean(ActivityTransitions.ENABLED,enabled);
        if (!enabled) edit.remove(ActivityTransitions.MEASURE).remove(ActivityTransitions.DEEP);
        edit.apply();
        Tracking.activitySettingsChanged(this);
        refresh();
    }

    private CheckBox bluetoothLog;

    private void setBluetoothLog(boolean enabled) {
        prefs.edit().putBoolean(BluetoothDiagnostics.ENABLED,enabled).apply();
        bluetoothLog.setChecked(enabled);
        Tracking.bluetoothLogChanged();
    }

    @Override protected void onResume() {
        super.onResume();
        Tracking.resumeTrack(this);
        if (!trackOnly()) {
            if (bluetoothLog!=null && bluetoothLog.isChecked() && !BluetoothDiagnostics.allowed(this))
                setBluetoothLog(false);
            if (prefs.getBoolean(ActivityTransitions.ENABLED,false)) Tracking.activitySettingsChanged(this);
            ActivitySamples.refresh(this);
            if (prefs.getBoolean("window",false)) Tracking.schedule(this);
        }
        update.run();
    }
    @Override protected void onPause() {
        timer.removeCallbacks(update);
        if (placeCapture != null) placeCapture.stop();
        super.onPause();
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(code, permissions, grants);
        if (code==Vehicles.PERMISSION_REQUEST) {
            if (BluetoothDiagnostics.allowed(this)) {
                Tracking.bluetoothLogChanged();
                Vehicles.open(this);
            } else toast("Für die Fahrzeugauswahl bitte Geräte in der Nähe erlauben.");
            return;
        }
        if (code==67) {
            int minutes=pendingTrackMinutes;
            pendingTrackMinutes=0;
            if (minutes>0) beginTrack(minutes);
            return;
        }
        if (code == 65) {
            boolean allowed=BluetoothDiagnostics.allowed(this);
            setBluetoothLog(allowed);
            if (!allowed) toast("Ohne die Berechtigung für Geräte in der Nähe bleibt die Bluetooth-Diagnose aus.");
            return;
        }
        if (code == 64) {
            boolean allowed=ActivityTransitions.allowed(this);
            setSamples(allowed);
            if (!allowed) toast("Die passive Diagnose benötigt die Berechtigung für körperliche Aktivität.");
            return;
        }
        if (code == 61) {
            boolean allowed = ActivityTransitions.allowed(this);
            setActivityLog(allowed);
            if (!allowed) toast("Körperliche Aktivität nicht erlaubt. Die normale Aufzeichnung läuft unverändert.");
            return;
        }
        if (prefs.getBoolean("window",false)) Tracking.schedule(this);
        refresh();
    }

    private static String clock(long millis) {
        return Instant.ofEpochMilli(millis).atZone(ZoneId.systemDefault()).format(CLOCK);
    }
    private String hm(int m) { return String.format(Locale.GERMANY,"%02d:%02d",m/60,m%60); }

    private static String flightStatus(Context context) {
        if (Tracking.flightPaused(context)) return "\nFlugpause aktiv · Standortscans pausiert";
        return Tracking.flying(context) ? "\nWahrscheinlicher Flug · Messintervall etwa 20 Minuten" : "";
    }

    static String recordingStatus(Context context) {
        if (Tracking.trackActive(context)) return Tracking.trackInfo(context) + flightStatus(context);
        long now = System.currentTimeMillis();
        long manual = Tracking.manualUntil(context);
        long automatic = Tracking.automaticUntil(context);
        long end = Math.max(manual, automatic);
        boolean scheduled = Diary.prefs(context).getBoolean("window", false);
        boolean blocked = scheduled && !Tracking.canSchedule(context);
        long nextStart = scheduled && !blocked ? Tracking.nextStart(context) : 0L;
        StringBuilder text = new StringBuilder();
        if (end > now) {
            text.append("Aufzeichnung aktiv · lautlos");
            if (manual > now) text.append("\nManuell bis ").append(clock(manual));
            if (automatic > now) text.append("\nAutomatisch bis ").append(clock(automatic));
            if (!Tracking.flightPaused(context)) {
                long resting = RestMonitor.since(context);
                long nextFix = Tracking.nextFix(context);
                String place = WifiStay.label();
                if (WifiStay.testingHome()) text.append("\nDoze-Test im Heimnetz aktiv");
                if (Tracking.lightIdle()) text.append(Tracking.flying(context) ? "\nLight Doze" : "\nLight Doze · normales Messintervall");
                if (Tracking.dozing()) text.append("\n").append(Tracking.deepStatus());
                else if (!place.isEmpty()) text.append("\nBekannter Ort · ").append(place).append(" · GPS pausiert");
                else if (resting > 0) text.append("\nRuhephase seit ").append(clock(resting)).append(" · GPS pausiert");
                else if (nextFix > 0) text.append("\nNächste Messung · ")
                        .append(nextFix <= now + 1_000L ? "jetzt" : clock(nextFix));
                else text.append("\nKeine weitere Messung bis zum Ende vorgesehen");
            }
        } else if (nextStart > 0) {
            text.append("Aufzeichnung geplant");
        } else if (!blocked) {
            text.append("Aufzeichnung aus");
        }
        if (blocked) {
            if (text.length() > 0) text.append('\n');
            text.append("Automatik blockiert · Berechtigungen prüfen");
        }
        if (nextStart > 0) text.append("\nNächster automatischer Start · ").append(clock(nextStart));
        return text.append(flightStatus(context)).toString();
    }

    private void refresh() {
        activityLog.setChecked(ActivityTransitions.enabled(this));
        activityFix.setEnabled(activityLog.isChecked());
        activityFix.setChecked(activityLog.isChecked() && prefs.getBoolean(ActivityTransitions.MEASURE,false));
        deepFix.setEnabled(Build.VERSION.SDK_INT >= 31 && activityFix.isChecked());
        deepFix.setChecked(deepFix.isEnabled() && prefs.getBoolean(ActivityTransitions.DEEP,false));
        deepDrive.setChecked(deepDrive.isEnabled() && ActivityTransitions.deepDrive(this));
        activityStatus.setText(ActivityTransitions.status(this));
        samples.setChecked(prefs.getBoolean(ActivitySamples.ENABLED,false) && ActivityTransitions.allowed(this));
        sampleStatus.setText(ActivitySamples.status(this));
        long end = Tracking.until(this);
        boolean tracking=Tracking.trackActive(this);
        trackCard.setVisibility(new Store(this).module("tracks") ? View.VISIBLE : View.GONE);
        boolean paused = Tracking.flightPaused(this);
        flightPause.setChecked(paused);
        if (paused && placeCapture != null) placeCapture.pauseForFlight();
        recording.setText(tracking ? "Tagebuch · Einzelmessungen pausieren während des Tracks" + flightStatus(this)
            : recordingStatus(this));
        start.setVisibility(tracking ? View.GONE : View.VISIBLE);
        gpsCard.setVisibility(tracking ? View.GONE : View.VISIBLE);
        int pending=TrackStore.pending(this);
        trackStatus.setText(Tracking.trackInfo(this)+(pending==0 ? "" : "\nNoch lokal gespeicherte Tracks: "+pending));
        trackStart.setText(tracking ? "Track verlängern" : "Track starten");
        trackStop.setVisibility(tracking ? View.VISIBLE : View.GONE);
        boolean rentalActive=prefs.getBoolean(AdaptiveTrack.RENTAL,false);
        rentalHint.setVisibility(rentalActive?View.VISIBLE:View.GONE);
        rentalHint.setText(!ActivityTransitions.allowed(this) ? "Ohne Berechtigung für körperliche Aktivität bleibt die Erkennung aus." :
            prefs.getString(AdaptiveTrack.KEEP,"").equals(prefs.getString(TrackStore.ID,null)) ?
            "Für diesen Track ausgesetzt." : "Bei unsicheren Messungen läuft der Track weiter.");
        trackHint.setText(!autoEnd.isChecked() ? "Erkennung über eigene Fahrzeuge aus." :
            !Vehicles.hasAny(this) ? "Für die Bluetooth-Erkennung zuerst ein eigenes Fahrzeug auswählen." :
            !BluetoothDiagnostics.allowed(this) ? "Für das automatische Ende bitte Geräte in der Nähe erlauben." :
            !ActivityTransitions.allowed(this) ? "Für das automatische Ende wird die Berechtigung für körperliche Aktivität benötigt." :
            "Nur bei Bluetooth-Verbindung zu einem ausgewählten Fahrzeug und bestätigter Fahrt. Eine Verbindung allein genügt nicht.");
        Store store = new Store(this);
        StringJoiner info = new StringJoiner("\n");
        long fix = prefs.getLong("fix",0);
        if (fix>0) info.add("Letzter Standort "+clock(fix)+" · ±"+Math.round(prefs.getFloat("radius",0))+" m");
        if (prefs.getBoolean("miss",false)) info.add("Zuletzt kein frischer Standort");
        if (prefs.contains("error")) info.add(prefs.getString("error",""));
        int count=store.queued();
        if (prefs.contains("durationMs")) info.add(String.format(Locale.GERMANY,
            "Letzter Ortungsversuch · %.2f s",prefs.getLong("durationMs",0)/1000d));
        if (prefs.contains("last_delay_ms")) {
            long delay=prefs.getLong("last_delay_ms",0);
            long missed=prefs.getLong("last_skipped",0);
            info.add("Letzter Messstart · "+(delay<1000?"pünktlich":(delay/1000)+" s verspätet")
                +(missed>0?" · "+missed+" ausgelassen":""));
        }
        int events=store.events();
        if (PowerDiagnostics.enabled(this) || events>0) info.add("Android-Diagnose · "+events+" ausstehend");
        if (prefs.getBoolean("diagnostic_error",false)) info.add("Diagnoseprotokoll möglicherweise unvollständig");
        int logs=store.measurements();
        int rests=store.rests();
        info.add("Nur lokal · "+count+(count==1?" Standortpunkt":" Standortpunkte"));
        info.add(logs+(logs==1?" Messprotokoll":" Messprotokolle")+" ausstehend");
        info.add(rests+(rests==1?" Phase":" Phasen")+" ausstehend");
        if (store.wifiConflict()) info.add("Bekannte Orte auf beiden Seiten geändert · unter „Bekannte Orte“ prüfen");
        if (!store.paired()) info.add("Noch nicht gekoppelt");
        status.setText(info.toString());
        WifiPlaces.Place home = WifiPlaces.home(this);
        String homeLabel = home == null
            ? (prefs.contains("home") ? WifiPlaces.displaySsid(prefs.getString("home", null)) + " · Koordinaten fehlen" : "noch nicht eingerichtet")
            : home.name + " · " + home.networkLabel();
        network.setText("Heimnetz · " + homeLabel + "\n" +
            (store.paired() ? store.status() : "Noch nicht gekoppelt"));
        completeHome.setVisibility(home == null && prefs.contains("home") ? View.VISIBLE : View.GONE);
        verifyHome.setVisibility(WifiPlaces.list(this).isEmpty() ? View.GONE : View.VISIBLE);
        start.setText(Tracking.manualUntil(this)>0?"Manuell verlängern":"Manuell starten");
        stop.setVisibility(!tracking && end>0?View.VISIBLE:View.GONE);
        String period = prefs.getBoolean("all_day",false) ? "Ganztägig"
                : hm(prefs.getInt("from",480))+" – "+hm(prefs.getInt("to",1320));
        window.setText(!prefs.getBoolean("window",false)?"Zeitfenster einrichten":
            period+(Tracking.canSchedule(this)?" · ändern":" · blockiert"));
        String sensorStatus = RestMonitor.sensorStatus(this);
        if (RestMonitor.failed(this)) {
            sensorStatus += "\nRuheerkennung nicht aktiv · normales Intervall";
        } else if (RestMonitor.usesAlternative(this)) {
            sensorStatus += "\nRuheerkennung mit „Significant Motion“ verfügbar. Die App vergleicht Standorte und prüft bei möglicher Ruhe 3 Sekunden lang die Beschleunigung. "
                +"Deutliche Bewegung startet GPS erneut. Kurze Wege können unbemerkt bleiben.";
        } else if (!RestMonitor.supported(this)) {
            sensorStatus += "\nNormales Messintervall. Die WLAN-Pause funktioniert unabhängig davon.";
        }
        restAvailability.setText(sensorStatus + "\n\n" + RestMonitor.alternatives(this));
        chart.load();
    }

    private void settings(String action) {
        try { startActivity(new Intent(action,Uri.parse("package:"+getPackageName()))); }
        catch (ActivityNotFoundException e) { toast("Bitte die Android-Einstellungen öffnen."); }
    }
    private void toast(String message) { Toast.makeText(this,message,Toast.LENGTH_LONG).show(); }
    private boolean permissions() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=0) {
            toast("Bitte genauen Standort erlauben und danach erneut starten.");
            requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION,
                Manifest.permission.ACCESS_FINE_LOCATION},10);
            return false;
        }
        if (Build.VERSION.SDK_INT>=33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=0) {
            toast("Für die Stopp-Taste bitte Benachrichtigungen erlauben und erneut starten.");
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},11);
            return false;
        }
        if (!Tracking.ready(this)) {
            toast("Bitte Benachrichtigungen in den App-Einstellungen freigeben.");
            return false;
        }
        return true;
    }

    private void trackDuration() {
        if (!permissions()) return;
        boolean active=Tracking.trackActive(this);
        long available=active ? prefs.getLong(TrackStore.START,0)+5*3600000L-prefs.getLong(TrackStore.END,0)
                              : 4*3600000L;
        ArrayList<String> labels=new ArrayList<>();
        int[] minutes={30,60,120,240};
        for (int n:minutes) if (n*60000L<=available)
            labels.add(n==30 ? "30 Minuten" : n==60 ? "1 Stunde" : n/60+" Stunden");
        if (labels.isEmpty()) { toast("Maximal 5 Stunden pro Track. Danach einen neuen Track starten."); return; }
        secureDialog().setTitle(active ? "Track verlängern um" : "Track aufzeichnen für")
            .setItems(labels.toArray(new String[0]),(dialog,index)->{
                if (!active && !ActivityTransitions.allowed(this)) {
                    pendingTrackMinutes=minutes[index];
                    requestPermissions(new String[]{Manifest.permission.ACTIVITY_RECOGNITION},67);
                } else beginTrack(minutes[index]);
            }).show();
    }

    private void beginTrack(int minutes) {
        if (!ActivityTransitions.allowed(this))
            toast("Ohne Aktivitätserkennung erfolgt kein automatisches Ende bei einer Autofahrt.");
        if (!Tracking.startTrack(this,minutes)) toast("Track konnte nicht gestartet oder verlängert werden.");
        refresh();
    }

    private void duration() {
        if (!permissions()) return;
        int[] hours = {1,2,4,8,12};
        secureDialog().setTitle(Tracking.manualUntil(this)>0?"Verlängern um":"Aufzeichnen für")
            .setItems(new String[]{"1 Stunde","2 Stunden","4 Stunden","8 Stunden","12 Stunden"},
            (dialog,index)->{
                long base = Math.max(Tracking.manualUntil(this),System.currentTimeMillis());
                if (!Tracking.start(this,base+hours[index]*3600000L)) toast("Start nicht möglich.");
                refresh();
            }).show();
    }

    private void configure() {
        int[] limits = {prefs.getInt("from",480),prefs.getInt("to",1320)};
        int[] mask = {prefs.getInt("days",127)};
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        CheckBox allDay = new CheckBox(this);
        allDay.setText("Ganztägig");
        allDay.setMinHeight(dp(48));
        allDay.setChecked(prefs.getBoolean("all_day",false));
        form.addView(allDay);
        Button[] timeButtons = new Button[2];
        for (int i=0;i<2;i++) {
            int k=i;
            Button b = new Button(this);
            timeButtons[i] = b;
            String prefix = i==0?"Von ":"Bis ";
            b.setText(prefix+hm(limits[k]));
            b.setEnabled(!allDay.isChecked());
            b.setOnClickListener(v->protectDialog(new TimePickerDialog(this,(picker,h,m)->{
                limits[k]=h*60+m;
                b.setText(prefix+hm(limits[k]));
            },limits[k]/60,limits[k]%60,true)).show());
            form.addView(b);
        }
        allDay.setOnCheckedChangeListener((view, checked) -> {
            for (Button button : timeButtons) button.setEnabled(!checked);
        });
        String[] days={"Montag","Dienstag","Mittwoch","Donnerstag","Freitag","Samstag","Sonntag"};
        for (int i=0;i<7;i++) {
            int bit=1<<i;
            CheckBox day=new CheckBox(this);
            day.setText(days[i]);
            day.setChecked((mask[0]&bit)!=0);
            day.setOnCheckedChangeListener((v,on)->mask[0]=on?mask[0]|bit:mask[0]&~bit);
            form.addView(day);
        }
        ScrollView scroll=new ScrollView(this);
        scroll.addView(form);
        AlertDialog dialog=secureDialog().setTitle("Zeitfenster · Ortszeit")
            .setView(scroll).setNeutralButton("Ausschalten",(d,i)->{
                prefs.edit().putBoolean("window",false).apply();
                Tracking.schedule(this);
                refresh();
            }).setNegativeButton("Abbrechen",null).setPositiveButton("Aktivieren",null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if (mask[0]==0 || (!allDay.isChecked() && limits[0]==limits[1])) {
                toast("Tage und Zeitraum wählen.");
                return;
            }
            SharedPreferences.Editor change = prefs.edit().putInt("days",mask[0])
                .putBoolean("all_day",allDay.isChecked()).putBoolean("window",true);
            if (!allDay.isChecked()) change.putInt("from",limits[0]).putInt("to",limits[1]);
            change.apply();
            Tracking.schedule(this);
            dialog.dismiss();
            refresh();
            if (!permissions()) return;
            if (Build.VERSION.SDK_INT>=29 && checkSelfPermission(Manifest.permission.ACCESS_BACKGROUND_LOCATION)!=0) {
                toast("Für automatische Starts Standort „Immer zulassen“ wählen.");
                if (Build.VERSION.SDK_INT==29) requestPermissions(new String[]{Manifest.permission.ACCESS_BACKGROUND_LOCATION},12);
                else settings(Settings.ACTION_APPLICATION_DETAILS_SETTINGS);
                return;
            }
            if (!Tracking.canSchedule(this) && Build.VERSION.SDK_INT>=31) {
                toast("Für automatische Starts Alarme erlauben.");
                settings(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM);
            }
        });
    }

    private final class BatteryChart extends View {
        final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
        final List<JSONArray> rows = new ArrayList<>();
        BatteryChart() { super(DiaryActivity.this); }
        void load() {
            rows.clear();
            try {
                JSONArray data = new JSONArray(prefs.getString("battery","[]"));
                for (int i=0;i<data.length();i++) {
                    JSONArray r=data.getJSONArray(i);
                    if (r.getLong(0)>=System.currentTimeMillis()-86400000L) rows.add(r);
                }
            } catch (JSONException e) { rows.clear(); }
            String text="Noch keine Akkumessung";
            if (!rows.isEmpty()) {
                JSONArray first=rows.get(0), last=rows.get(rows.size()-1);
                int loss=0;
                long duration=0;
                for (int i=1;i<rows.size();i++) {
                    JSONArray a=rows.get(i-1), b=rows.get(i);
                    long dt=b.optLong(0)-a.optLong(0);
                    if (a.optLong(3)==b.optLong(3) && dt>0 && dt<=1200000 && !a.optBoolean(2) && !b.optBoolean(2)) {
                        duration+=dt;
                        loss+=a.optInt(1)-b.optInt(1);
                    }
                }
                text=clock(first.optLong(0))+" · "+first.optInt(1)+" %\n"+
                    clock(last.optLong(0))+" · "+last.optInt(1)+" %";
                if (duration>=1800000) text+=String.format(Locale.GERMANY,
                    "\nØ %.1f Prozentpunkte pro Stunde ohne Stromanschluss",loss*3600000d/duration);
            }
            charge.setText(text);
            setVisibility(rows.isEmpty()?GONE:VISIBLE);
            invalidate();
        }
        @Override protected void onDraw(Canvas canvas) {
            if (rows.isEmpty()) return;
            long base=rows.get(0).optLong(0);
            long span=Math.max(1,rows.get(rows.size()-1).optLong(0)-base);
            pen.setTextSize(dp(12));
            for (int level=0;level<=100;level+=50) {
                float y=dp(12)+(getHeight()-dp(24))*(100-level)/100f;
                pen.setColor(INK);
                canvas.drawText(level+"%",0,y+dp(4),pen);
                pen.setColor(0xffd5ded5);
                pen.setStrokeWidth(dp(1));
                canvas.drawLine(dp(42),y,getWidth(),y,pen);
            }
            float px=0,py=0;
            long previous=0, session=0;
            for (JSONArray r:rows) {
                long t=r.optLong(0);
                float x=dp(42)+(getWidth()-dp(46))*((t-base)/(float)span);
                float y=dp(12)+(getHeight()-dp(24))*(100-r.optInt(1))/100f;
                pen.setColor(r.optBoolean(2)?AMBER:GREEN);
                pen.setStrokeWidth(dp(3));
                if (session==r.optLong(3) && previous>0 && t-previous<=1200000) canvas.drawLine(px,py,x,y,pen);
                canvas.drawCircle(x,y,dp(3),pen);
                px=x; py=y; previous=t; session=r.optLong(3);
            }
        }
    }
}
