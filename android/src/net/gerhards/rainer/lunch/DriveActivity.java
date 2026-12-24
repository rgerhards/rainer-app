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

public final class DriveActivity extends Activity implements LocationListener {
    private AppStyle ui;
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
    private final Runnable stale=()->{
        if (driving) unavailable("Warte auf einen aktuellen Standort.");
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        gps=getSystemService(LocationManager.class);
        prefs=getSharedPreferences("drive-settings",MODE_PRIVATE);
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
        results=ui.column();
        ui.add(page,results,0);
        LinearLayout options=ui.card(page,"Auswahl");
        dc=option(options,"Schnellladen · DC ab 50 kW","dc",true);
        ewe=option(options,"Nur EWE Go","ewe",false);
        favorites=option(options,"Nur Favoriten","favorites",false);
        nearby=option(options,"Höchstens 3 km Umweg","nearby",true);
        refresh=ui.button("Fahrt vom Server laden",false,v->load(true));
        ui.add(page,refresh,12);
        ui.add(page,ui.text("Plane die Strecke im Web unter Zeitachse → Ladeplanung. Lade sie vor der Abfahrt im Heimnetz oder VPN. Die Fahrt läuft offline, solange dieser Bildschirm geöffnet ist.",14,AppStyle.MUTED,false),10);
        ui.add(page,ui.text("Entfernungen sind Schätzungen. Angaben zur maximalen Leistung laut Bundesnetzagentur.de (CC BY 4.0), zusammengefasst. Keine Live-Belegung. Strecke © OpenStreetMap-Mitwirkende.",13,AppStyle.MUTED,false),10);
        load(false);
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

    private void load(boolean online) {
        refresh.setEnabled(false);
        start.setEnabled(false);
        if(online) status.setText("Fahrt wird aktualisiert …");
        new Thread(()->{
            try {
                Store store=new Store(this);
                JSONObject data=online?store.fetch("fahrt"):store.cache("drive");
                JSONArray line=data.optJSONArray("route");
                if(line==null || line.length()<2) {
                    if(online) store.cache("drive",null);
                    runOnUiThread(()->{
                        title.setText("Keine gespeicherte Fahrt");
                        info.setText("Speichere zuerst eine Route im Web.");
                        status.setText(""); route=null; results.removeAllViews();
                    });
                    return;
                }
                double[] lat=new double[line.length()], lon=new double[line.length()];
                for(int i=0;i<lat.length;i++) {
                    JSONArray p=line.getJSONArray(i);
                    lat[i]=p.getDouble(0); lon[i]=p.getDouble(1);
                }
                double distance=data.getDouble("distance_m");
                DriveRoute loaded=new DriveRoute(lat,lon,distance);
                JSONArray sites=data.getJSONArray("stops");
                if(online) store.cache("drive",data);
                runOnUiThread(()->{
                    route=loaded; stops=sites;
                    title.setText(data.optString("name"));
                    info.setText(km(distance)+" · Registerstand "+data.optString("data_date"));
                    status.setText("Vorschau ab Start · offline verfügbar");
                    render();
                });
            } catch(Exception e) {
                boolean allowed=new Store(this).cacheAllowed();
                runOnUiThread(()->{
                    if(!allowed) {
                        route=null; stops=null; results.removeAllViews();
                        title.setText("Keine gespeicherte Fahrt"); info.setText("");
                        status.setText("Bitte die Kopplung auf der Startseite prüfen.");
                    } else status.setText("Aktualisierung fehlgeschlagen. Prüfe Heimnetz oder VPN. Eine vorhandene Fahrt bleibt gespeichert.");
                });
            } finally {
                runOnUiThread(()->{ refresh.setEnabled(true); start.setEnabled(route!=null); });
            }
        }).start();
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
        refresh.setEnabled(false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        listen();
    }

    private void listen() {
        if(!visible || !driving || listening) return;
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
        if(listening) gps.removeUpdates(this);
        listening=false;
    }

    private void stop() {
        unlisten(); driving=false;
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        refresh.setEnabled(true);
        start.setText("Fahrt starten");
        status.setText("Vorschau ab Start · offline verfügbar");
        progress=Double.NaN; last=0;
        render();
    }

    @Override protected void onStart() {
        super.onStart();
        visible=true;
        if(route!=null && !new Store(this).cacheAllowed()) {
            route=null; stops=null;
            stop(); title.setText("Keine gespeicherte Fahrt"); info.setText("");
            start.setEnabled(false); status.setText("Bitte die Kopplung prüfen.");
        }
        listen();
    }
    @Override protected void onStop() { visible=false; unlisten(); super.onStop(); }
    @Override public void onProviderDisabled(String provider) { unavailable("GPS ausgeschaltet"); }
    @Override public void onProviderEnabled(String provider) {}
    @Override public void onStatusChanged(String provider,int value,Bundle extras) {}

    private void unavailable(String text) {
        status.setText(text); results.removeAllViews();
        progress=Double.NaN; last=0;
    }

    @Override public void onLocationChanged(Location fix) {
        if(!listening || !driving) return;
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
        results.removeAllViews();
        if(route==null || (driving && !Double.isFinite(progress))) return;
        double here=driving?progress:0;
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
            previous=at; shown++;
        }
        if(shown==0) ui.add(results,ui.text("Keine passenden Ladeparks mehr auf der Route.",16,AppStyle.MUTED,false),14);
    }

    private static List<String> strings(JSONArray rows) {
        List<String> values=new ArrayList<>();
        if(rows!=null) for(int i=0;i<rows.length();i++) values.add(rows.optString(i));
        return values;
    }
}
