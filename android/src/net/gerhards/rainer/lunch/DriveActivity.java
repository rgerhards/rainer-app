package net.gerhards.rainer.lunch;

import android.Manifest;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.location.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.util.*;

public final class DriveActivity extends ModuleActivity implements LocationListener {
    @Override String module() { return "timeline"; }
    private AppStyle ui;
    private Store store;
    private SharedPreferences prefs;
    private TextView title, status, info;
    private Button start, refresh;
    private LinearLayout results;
    private CheckBox dc, ewe, favorites, nearby;
    private DriveRoute route;
    private JSONArray stops;
    private LocationManager gps;
    private boolean driving, listening, visible;
    private double progress=Double.NaN;
    private long last;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final SharedPreferences.OnSharedPreferenceChangeListener pauseChanges=(prefs,key)->{
        if (!Tracking.FLIGHT_PAUSED.equals(key) || !driving) return;
        if (Tracking.flightPaused(this)) {
            unlisten();
            unavailable("Standortmessungen pausiert");
        } else listen();
    };
    private final Runnable stale=()->{
        if (driving) unavailable("Warte auf einen aktuellen Standort.");
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store=new Store(this,true);
        gps=getSystemService(LocationManager.class);
        prefs=getSharedPreferences("drive-settings" + new Store(this).scope(),MODE_PRIVATE);
        ui=new AppStyle(this);
        LinearLayout page=ui.page("Fahrtmodus");
        title=ui.text("Gespeicherte Fahrt",20,AppStyle.INK,true);
        ui.add(page,title,8);
        info=ui.text("Lade Fahrt …",14,AppStyle.MUTED,false);
        ui.add(page,info,5);
        status=ui.text("",16,AppStyle.GREEN,true);
        ui.add(page,status,8);
        start=ui.button("Fahrt starten",true,v->{
            if(driving) { stop(); return; }
            if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)!=PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION,
                    Manifest.permission.ACCESS_FINE_LOCATION},51);
            } else begin();
        });
        start.setEnabled(false);
        ui.add(page,start,10);
        variants=ui.button("Strecke wechseln",false,v->chooseVariant());
        ui.add(page,variants,6);
        library=ui.button("Routenbibliothek",false,v->libraryDialog());
        ui.add(page,library,6);
        refresh=ui.button("Aktuelle Webroute herunterladen",false,v->load("download","",""));
        ui.add(page,refresh,6);
        results=ui.column();
        ui.add(page,results,0);
        LinearLayout options=ui.card(page,"Auswahl");
        dc=option(options,"Schnellladen · DC ab 50 kW","dc",true);
        ewe=option(options,"Nur EWE Go","ewe",false);
        favorites=option(options,"Nur Favoriten","favorites",false);
        nearby=option(options,"Höchstens 3 km Umweg","nearby",true);
        live=option(options,"Live-Belegung · MobiData BW","live",true);
        ui.add(page,ui.text("Plane die Strecke im Web unter Zeitachse → Ladeplanung. Lade sie vor der Abfahrt im Heimnetz oder VPN. Im Fahrtmodus werden bis zu drei Ladeorte auf den nächsten 100 km angezeigt. Bei aktiver Live-Abfrage gehen nur die öffentlichen Stationskoordinaten direkt an MobiData BW. Ohne Netz bleibt die Strecke verfügbar.",14,AppStyle.MUTED,false),10);
        ui.add(page,ui.text("Entfernungen sind Schätzungen. Angaben zur maximalen Leistung laut Bundesnetzagentur.de (CC BY 4.0), zusammengefasst. Belegung für den gesamten Standort. Strecke © OpenStreetMap-Mitwirkende.",13,AppStyle.MUTED,false),10);
        load("open","","");
    }

    private CheckBox option(LinearLayout parent,String text,String key,boolean initial) {
        CheckBox box=new CheckBox(this);
        box.setText(text); box.setTextColor(AppStyle.INK); box.setMinHeight(ui.dp(48));
        box.setChecked(prefs.getBoolean(key,initial));
        box.setOnCheckedChangeListener((v,checked)->{
            prefs.edit().putBoolean(key,checked).apply();
            render();
        });
        ui.add(parent,box,2);
        return box;
    }

    private final java.util.concurrent.ExecutorService network=java.util.concurrent.Executors.newFixedThreadPool(2);
    private static final java.util.concurrent.ExecutorService storage=java.util.concurrent.Executors.newSingleThreadExecutor();
    private final Map<String,String> reports=new HashMap<>();
    private final Map<String,Long> fetched=new HashMap<>();
    private final Set<String> pending=new HashSet<>();
    private volatile Set<String> wanted=Collections.emptySet();
    private final Runnable tick=this::render;
    private Button library,variants;
    private CheckBox live;
    private JSONArray entries=new JSONArray(), alternatives;
    private JSONObject main;
    private String selected="";
    private int variant;

    private void libraryDialog() {
        String[] names=new String[entries.length()];
        for(int i=0;i<names.length;i++) {
            JSONObject row=entries.optJSONObject(i);
            names[i]=row.optString("alias",row.optString("name"))+" · "+km(row.optDouble("distance"))
                +(row.optInt("count")>0?" · "+row.optInt("count")+(row.optInt("count")==1?" Alternative":" Alternativen"):"");
        }
        new android.app.AlertDialog.Builder(this).setTitle("Routenbibliothek")
            .setItems(names,(dialog,i)->{
                JSONObject row=entries.optJSONObject(i);
                String id=row.optString("id");
                new android.app.AlertDialog.Builder(this).setTitle(names[i])
                    .setItems(new String[]{"Öffnen","Umbenennen","Vom Gerät löschen"},(d,action)->{
                        if(action==0) load("select",id,"");
                        else if(action==1) {
                            EditText edit=new EditText(this);
                            edit.setSingleLine();
                            edit.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(100)});
                            edit.setText(row.optString("alias",row.optString("name")));
                            new android.app.AlertDialog.Builder(this).setTitle("Name auf diesem Gerät").setView(edit)
                                .setPositiveButton("Speichern",(a,b)->load("rename",id,edit.getText().toString()))
                                .setNegativeButton("Abbrechen",null).show();
                        } else new android.app.AlertDialog.Builder(this).setMessage(names[i]+" mit allen Varianten löschen?")
                            .setPositiveButton("Löschen",(a,b)->load("remove",id,""))
                            .setNegativeButton("Abbrechen",null).show();
                    }).show();
            }).setNegativeButton("Schließen",null).show();
    }

    private void chooseVariant() {
        String[] names=new String[alternatives.length()+1];
        for(int i=0;i<names.length;i++) {
            JSONObject p=i==0?main:alternatives.optJSONObject(i-1);
            names[i]=(i==0?"Hauptroute":"Über "+p.optString("via"))+" · "+km(p.optDouble("distance_m"))
                +" · ca. "+Math.round(p.optDouble("duration_s")/60)+" Min.";
        }
        new android.app.AlertDialog.Builder(this).setTitle("Strecke wählen")
            .setSingleChoiceItems(names,variant,(d,i)->{
                d.dismiss();
                load("variant",selected,Integer.toString(i));
            }).show();
    }

    private static DriveRoute parseRoute(JSONObject plan) throws JSONException {
        JSONArray line=plan.getJSONArray("route");
        if(line.length()<2) throw new JSONException("Strecke fehlt");
        double[] lat=new double[line.length()],lon=new double[line.length()];
        for(int i=0;i<line.length();i++) {
            JSONArray p=line.getJSONArray(i);
            lat[i]=p.getDouble(0); lon[i]=p.getDouble(1);
        }
        plan.getJSONArray("stops");
        return new DriveRoute(lat,lon,plan.getDouble("distance_m"));
    }

    private void controls(boolean ready) {
        library.setText("Routenbibliothek · "+entries.length());
        library.setEnabled(ready && !driving && entries.length()>0);
        variants.setVisibility(alternatives!=null && alternatives.length()>0?View.VISIBLE:View.GONE);
        variants.setEnabled(ready);
        start.setEnabled(ready && route!=null);
        refresh.setEnabled(ready && !driving);
    }

    private void load(String action,String id,String value) {
        controls(false);
        boolean resume=driving;
        if(resume) unlisten();
        status.setText(action.equals("download")?"Fahrt wird heruntergeladen …":"Bibliothek wird geöffnet …");
        storage.execute(()->{
            try {
                DriveLibrary lib=new DriveLibrary(store);
                boolean missing=false;
                if(action.equals("download")) {
                    JSONObject data=store.fetch("fahrt");
                    if(data.getJSONArray("route").length()==0) missing=true;
                    else {
                        parseRoute(data);
                        JSONArray more=data.optJSONArray("alternatives");
                        if(more!=null) for(int j=0;j<more.length();j++) parseRoute(more.getJSONObject(j));
                        lib.save(data);
                    }
                } else if(action.equals("select")) lib.select(id);
                else if(action.equals("rename")) lib.rename(id,value);
                else if(action.equals("remove")) lib.remove(id);
                JSONObject data=action.equals("variant") && id.equals(lib.selected)?main:lib.current();
                int index=action.equals("variant")?Integer.parseInt(value):0;
                JSONObject plan=index==0?data:data.getJSONArray("alternatives").getJSONObject(index-1);
                DriveRoute loaded=plan==null?null:parseRoute(plan);
                String name=data==null?"":lib.label();
                boolean emptyWeb=missing;
                runOnUiThread(()->{
                    if(isDestroyed()) return;
                    entries=lib.rows; selected=lib.selected;
                    main=data; variant=index;
                    alternatives=data==null?null:data.optJSONArray("alternatives");
                    route=loaded; stops=plan==null?null:plan.optJSONArray("stops");
                    title.setText(plan==null?"Noch keine Fahrt":name+(index==0?"":" · über "+plan.optString("via")));
                    info.setText(plan==null?"Plane eine Fahrt im Web und lade sie hier herunter.":
                        km(plan.optDouble("distance_m"))+" · Registerstand "+plan.optString("data_date",main.optString("data_date")));
                    status.setText(emptyWeb?"Keine neue Route im Web. Gespeicherte Fahrten bleiben erhalten.":
                        plan==null?"":"Vorschau ab Start · offline verfügbar");
                    progress=Double.NaN; last=0;
                    controls(true);
                    render();
                    if(resume) listen();
                });
            } catch(Exception failure) {
                runOnUiThread(()->{
                    if(isDestroyed()) return;
                    if(!new Store(this).cacheAllowed()) clearLibrary();
                    else {
                        status.setText("Fahrt konnte nicht geladen werden. Heimnetz oder VPN prüfen.");
                        controls(true);
                        if(resume) listen();
                    }
                });
            }
        });
    }

    private void clearLibrary() {
        entries=new JSONArray(); main=null; alternatives=null; route=null; stops=null;
        stop(); controls(true);
        title.setText("Keine gespeicherte Fahrt"); info.setText("");
        status.setText("Bitte die Kopplung auf der Startseite prüfen.");
    }

    private String availability(JSONObject site,String key) {
        if(SystemClock.elapsedRealtime()-fetched.getOrDefault(key,-60000L)<60000) return reports.get(key);
        if(pending.add(key)) network.execute(()->{
            String answer=null;
            if(wanted.contains(key)) {
                try { answer=DriveAvailability.lookup(site); }
                catch(Exception unavailable) { answer="Live-Daten nicht erreichbar · Route offline verfügbar"; }
            }
            String result=answer;
            handler.post(()->{
                pending.remove(key);
                if(isDestroyed()) return;
                if(result!=null) {
                    reports.put(key,result);
                    fetched.put(key,SystemClock.elapsedRealtime());
                }
                if(wanted.contains(key)) render();
            });
        });
        return "Belegung wird abgefragt …";
    }

    @Override protected void onDestroy() {
        network.shutdownNow(); handler.removeCallbacksAndMessages(null); super.onDestroy();
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(code,permissions,grants);
        if(code!=51) return;
        if(checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)==PackageManager.PERMISSION_GRANTED) begin();
        else status.setText("Für die Fahrtrichtung ist der genaue Standort erforderlich.");
    }

    private void begin() {
        driving=true;
        start.setText("Fahrt beenden");
        controls(true);
        library.setVisibility(View.GONE); refresh.setVisibility(View.GONE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        listen();
    }

    private void listen() {
        if(!visible || !driving || listening) return;
        if (Tracking.flightPaused(this)) {
            unavailable("Standortmessungen pausiert");
            return;
        }
        unavailable("Warte auf GPS …");
        try {
            if(!gps.isProviderEnabled(LocationManager.GPS_PROVIDER)) throw new IllegalStateException();
            gps.requestLocationUpdates(LocationManager.GPS_PROVIDER,3000,0,this);
            listening=true;
        } catch(RuntimeException denied) {
            stop();
            status.setText("GPS oder Standortfreigabe fehlt.");
        }
    }

    private void unlisten() {
        handler.removeCallbacks(stale);
        cancelLive();
        if(listening) gps.removeUpdates(this);
        listening=false;
    }

    private void stop() {
        unlisten(); driving=false;
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        library.setVisibility(View.VISIBLE); refresh.setVisibility(View.VISIBLE);
        controls(true);
        start.setText("Fahrt starten");
        status.setText("Vorschau ab Start · offline verfügbar");
        progress=Double.NaN; last=0;
        render();
    }

    @Override protected void onStart() {
        super.onStart();
        visible=true;
        Diary.prefs(this).registerOnSharedPreferenceChangeListener(pauseChanges);
        if(route!=null && !new Store(this).cacheAllowed()) {
            clearLibrary();
        }
        listen();
    }
    @Override protected void onStop() {
        visible=false;
        Diary.prefs(this).unregisterOnSharedPreferenceChangeListener(pauseChanges);
        unlisten();
        super.onStop();
    }
    @Override public void onProviderDisabled(String provider) { unavailable("GPS ausgeschaltet"); }
    @Override public void onProviderEnabled(String provider) {}
    @Override public void onStatusChanged(String provider,int value,Bundle extras) {}

    private void cancelLive() {
        wanted=Collections.emptySet();
        handler.removeCallbacks(tick);
    }

    private void unavailable(String text) {
        cancelLive();
        status.setText(text); results.removeAllViews();
        progress=Double.NaN; last=0;
    }

    @Override public void onLocationChanged(Location fix) {
        if(!listening || !driving || Tracking.flightPaused(this)) return;
        long now=SystemClock.elapsedRealtime();
        if(!fix.hasAccuracy() || fix.getAccuracy()>60 || now-fix.getElapsedRealtimeNanos()/1000000L>15000) return;
        double bearing=fix.hasBearing() && fix.getSpeed()>2?fix.getBearing():Double.NaN;
        double pos=route.locate(fix.getLatitude(),fix.getLongitude(),bearing,progress,(now-last)/1000d);
        if(!Double.isFinite(pos)) {
            unavailable("Abseits der Route oder andere Fahrtrichtung.");
            return;
        }
        progress=pos; last=now;
        handler.removeCallbacks(stale); handler.postDelayed(stale,20000);
        status.setText("Auf der Route · "+km(pos)+" gefahren");
        render();
    }

    private static String km(double meters) {
        return String.format(Locale.GERMANY,"%.1f km",meters/1000);
    }

    private void render() {
        cancelLive();
        Set<String> requests=new HashSet<>();
        results.removeAllViews();
        if(route==null || (driving && !Double.isFinite(progress))) return;
        double here=driving?progress:0;
        Set<String> seen=new HashSet<>();
        int shown=0;
        double previous=0;
        for(int i=0;i<stops.length() && shown<3;i++) {
            JSONObject site=stops.optJSONObject(i);
            if(site==null || site.optDouble("at_m")<here
                || (nearby.isChecked() && site.optDouble("detour_m")>3000)
                || (ewe.isChecked() && !site.optBoolean("ewe_go"))
                || (favorites.isChecked() && !site.optBoolean("preferred"))) continue;
            JSONArray points=site.optJSONArray("points");
            if(points==null) continue;
            int count=0;
            double power=0;
            for(int j=0;j<points.length();j++) {
                JSONObject point=points.optJSONObject(j);
                if(point==null) continue;
                double kw=point.optDouble(dc.isChecked()?"dc_kw":"kw",0);
                if(dc.isChecked() && kw<50) continue;
                count++; power=Math.max(power,kw);
            }
            if(count==0) continue;
            double at=site.optDouble("at_m");
            double distance=at-here+site.optDouble("access_m",0);
            if(!Double.isFinite(distance) || distance>100000) continue;
            String key=site.optString("operator")+"|"+site.optString("lat")+"|"+site.optString("lon");
            if(!seen.add(key)) continue;
            LinearLayout panel=ui.card(results,km(distance)+"  ·  "+site.optString("operator"));
            ui.add(panel,ui.text(site.optString("name")+(site.optBoolean("preferred")?"  ★":""),16,AppStyle.INK,true),4);
            String details=count+" Ladepunkt"+(count==1?"":"e")+(power>0?" · bis "+String.format(Locale.GERMANY,
                power==Math.rint(power)?"%.0f":"%.1f",power)+" kW":" · Leistung unbekannt");
            if(shown>0) details+=" · "+km(at-previous)+" weiter auf der Route";
            ui.add(panel,ui.text(details,15,AppStyle.MUTED,false),4);
            String label=site.optBoolean("ewe_go")?site.optString("ewe_source","EWE Go"):
                (strings(site.optJSONArray("excluded_cards")).stream().anyMatch(c->c.equalsIgnoreCase("EWE Go"))?"EWE Go ausgeschlossen":"EWE Go unklar");
            if(label.equals("Eigene Angabe")) label="EWE Go · eigene Angabe";
            List<String> others=strings(site.optJSONArray("cards"));
            others.removeIf(c->c.equalsIgnoreCase("EWE Go"));
            if(!others.isEmpty()) label+=" · "+android.text.TextUtils.join(", ",others);
            ui.add(panel,ui.text(label+" · Umweg "+km(site.optDouble("detour_m",0)),14,AppStyle.GREEN,true),4);
            if(driving && visible && live.isChecked()) {
                requests.add(key);
                wanted=new HashSet<>(requests);
                String[] lines=availability(site,key).split("\n",2);
                ui.add(panel,ui.text(lines[0],17,AppStyle.INK,true),5);
                if(lines.length>1) ui.add(panel,ui.text(lines[1],13,AppStyle.MUTED,false),2);
            }
            previous=at; shown++;
        }
        if(!requests.isEmpty()) handler.postDelayed(tick,60000);
        if(shown==0) ui.add(results,ui.text("Keine passenden Ladeorte auf den nächsten 100 km.",16,AppStyle.MUTED,false),14);
    }

    private static List<String> strings(JSONArray rows) {
        List<String> values=new ArrayList<>();
        if(rows!=null) for(int i=0;i<rows.length();i++) values.add(rows.optString(i));
        return values;
    }
}
