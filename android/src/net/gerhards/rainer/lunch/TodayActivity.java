package net.gerhards.rainer.lunch;

import android.app.Activity;
import android.content.Intent;
import android.graphics.*;
import android.os.Bundle;
import android.view.View;
import android.widget.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** One Berlin calendar day, offline by default. OSM is opt-in for this screen only. */
public final class TodayActivity extends ModuleActivity {
    @Override String module() { return "timeline"; }
    private static final ZoneId BERLIN=ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter CLOCK=DateTimeFormatter.ofPattern("HH:mm:ss", Locale.GERMANY);
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final ExecutorService tiles=Executors.newSingleThreadExecutor();
    private boolean showMap;
    private AppStyle ui;
    private LinearLayout content;
    private TextView status;
    private Button reload;
    private Store store;
    private long selected;
    private int generation;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store=new Store(this,true);
        ui=new AppStyle(this);
        LinearLayout page=ui.page("Zeitachse");
        status=ui.text("",15,AppStyle.MUTED,false);
        ui.add(page,status,6);
        reload=ui.button("Heute aktualisieren",false,v->load());
        ui.add(page,reload,10);
        content=ui.column();
        ui.add(page,content,0);
        if (state!=null) selected=state.getLong("selected");
    }

    @Override protected void onResume() { super.onResume(); load(); }
    @Override protected void onSaveInstanceState(Bundle state) {
        state.putLong("selected",selected);
        super.onSaveInstanceState(state);
    }
    @Override protected void onDestroy() { generation++; worker.shutdownNow(); tiles.shutdownNow(); super.onDestroy(); }

    private static String time(long millis) {
        return Instant.ofEpochMilli(millis).atZone(BERLIN).format(CLOCK);
    }

    private void load() {
        int request=++generation;
        LocalDate day=LocalDate.now(BERLIN);
        long from=day.atStartOfDay(BERLIN).toInstant().toEpochMilli();
        long to=day.plusDays(1).atStartOfDay(BERLIN).toInstant().toEpochMilli();
        String heading=day.format(DateTimeFormatter.ofPattern("EEEE, d. MMMM",Locale.GERMANY));
        status.setText(heading+" · wird geladen …");
        reload.setEnabled(false);
        worker.execute(()->{
            try {
                JSONArray local=store.localPoints(from,to);
                JSONObject saved=store.cache("today");
                if (!day.toString().equals(saved.optString("date"))) saved=new JSONObject();
                boolean online=store.paired() && SyncJob.reachable(this);
                display(request,heading,local,saved,online?"Server wird abgefragt …":
                        saved.length()==0?"Auf dem Telefon":"Letzter Abruf und lokale Punkte",!online);
                if (!online) return;
                JSONObject server=store.fetch("heute");
                if (!day.toString().equals(server.getString("date"))) throw new JSONException("Datum");
                server.getJSONArray("points");
                store.cache("today",server);
                display(request,heading,local,server,"Aktueller Abruf und lokale Punkte",true);
            } catch (Exception offline) {
                runOnUiThread(()->{
                    if (generation!=request) return;
                    if (store.paired() && !store.cacheAllowed()) {
                        status.setText(heading+" · Kopplung ungültig oder widerrufen.");
                        content.removeAllViews();
                    } else status.setText(heading+" · Aktualisierung fehlgeschlagen. Verbindung zum Heimnetz oder VPN prüfen.");
                    reload.setEnabled(true);
                });
            }
        });
    }

    private void display(int request,String heading,JSONArray local,JSONObject saved,
                         String source,boolean done) throws JSONException {
        Map<String,JSONObject> byId=new LinkedHashMap<>();
        JSONArray remote=saved.optJSONArray("points");
        for (JSONArray rows:new JSONArray[]{local,remote}) {
            if (rows==null) continue;
            for (int i=0;i<rows.length();i++) {
                JSONObject row=rows.getJSONObject(i);
                byId.put(row.getString("id"),row);
            }
        }
        List<JSONObject> points=new ArrayList<>(byId.values());
        points.sort(Comparator.comparingLong(p->p.optLong("time")));
        JSONArray segments=saved.optJSONArray("segments");
        runOnUiThread(()->{
            if (request!=generation || isFinishing()) return;
            status.setText(heading+" · "+source);
            reload.setEnabled(done);
            content.removeAllViews();
            if (points.isEmpty()) {
                LinearLayout empty=ui.card(content,"Noch keine Punkte");
                ui.add(empty,ui.text("Hier erscheinen heutige Messungen auf dem Telefon und nach dem Abruf vom Server.",16,AppStyle.MUTED,false),6);
                ui.add(empty,ui.button("Standort & Akku",true,v->startActivity(new Intent(this,DiaryActivity.class))),10);
                return;
            }
            showPoints(points);
            if (segments!=null && segments.length()>0) {
                LinearLayout journey=ui.card(content,"Unterwegs");
                ui.add(journey,ui.text("Geschätzte Fortbewegung aus den synchronisierten Messungen",14,AppStyle.MUTED,false),6);
                showSegments(journey,segments,0);
            }
        });
    }

    private void showSegments(LinearLayout journey,JSONArray segments,int start) {
        int end=Math.min(start+30,segments.length());
        for (int i=start;i<end;i++) {
            JSONObject s=segments.optJSONObject(i);
            if (s==null) continue;
            String mode="car".equals(s.optString("mode"))?"Auto":
                "foot".equals(s.optString("mode"))?"Zu Fuß":"Unklar";
            double distance=s.optDouble("distance_m",Double.NaN);
            String length=Double.isFinite(distance)?String.format(Locale.GERMANY,
                    distance>=1000?" · %.1f km":" · %.0f m",distance>=1000?distance/1000:distance):"";
            String confidence="high".equals(s.optString("confidence"))?" · hohe Sicherheit":
                    "medium".equals(s.optString("confidence"))?" · mittlere Sicherheit":"";
            ui.add(journey,ui.text(mode+length+confidence,17,AppStyle.INK,true),13);
            ui.add(journey,ui.text(time(s.optLong("start"))+" – "+time(s.optLong("end")),15,AppStyle.MUTED,false),1);
        }
        if (end<segments.length()) ui.add(journey,ui.button("Weitere Abschnitte",false,v->{
            journey.removeView(v);
            showSegments(journey,segments,end);
        }),10);
    }

    private void showPoints(List<JSONObject> points) {
        int count=points.size();
        LinearLayout panel=ui.card(content,count==1?"Ein Messpunkt":count+" Messpunkte");
        TextView source=ui.text("© OpenStreetMap-Mitwirkende",13,AppStyle.GREEN,true);
        source.setPaintFlags(source.getPaintFlags()|Paint.UNDERLINE_TEXT_FLAG);
        source.setMinHeight(ui.dp(48));
        source.setGravity(android.view.Gravity.CENTER_VERTICAL|android.view.Gravity.END);
        source.setOnClickListener(v->{
            try { startActivity(new Intent(Intent.ACTION_VIEW,android.net.Uri.parse("https://www.openstreetmap.org/copyright"))); }
            catch (android.content.ActivityNotFoundException missing) {
                Toast.makeText(this,"www.openstreetmap.org/copyright",Toast.LENGTH_LONG).show();
            }
        });
        source.setVisibility(showMap?View.VISIBLE:View.GONE);
        TextView hint=ui.text("GPS-Spur · Norden oben",13,AppStyle.MUTED,false);
        Trace trace=new Trace(points,hint);
        panel.addView(trace,new LinearLayout.LayoutParams(-1,ui.dp(190)));
        ui.add(panel,source,0);
        ui.add(panel,hint,0);
        CheckBox toggle=new CheckBox(this);
        toggle.setText("OpenStreetMap einblenden");
        toggle.setTextColor(AppStyle.INK);
        toggle.setMinHeight(ui.dp(48));
        toggle.setChecked(showMap);
        toggle.setOnCheckedChangeListener((v,checked)->{
            showMap=checked;
            source.setVisibility(checked?View.VISIBLE:View.GONE);
            trace.resetTiles();
            trace.invalidate();
        });
        ui.add(panel,toggle,5);
        ui.add(panel,ui.text("Beim Einschalten erhält OpenStreetMap deine IP-Adresse und den sichtbaren Kartenausschnitt. Bis zu 16 MiB bleiben im App-Cache.",13,AppStyle.MUTED,false),0);
        TextView detail=ui.text("",16,AppStyle.INK,false);
        ui.add(panel,detail,12);
        SeekBar slider=new SeekBar(this);
        slider.setMax(count-1);
        slider.setMinimumHeight(ui.dp(48));
        slider.setContentDescription("Messpunkt auswählen");
        if (count>1) panel.addView(slider,new LinearLayout.LayoutParams(-1,ui.dp(48)));
        LinearLayout controls=new LinearLayout(this);
        Button prev=ui.button("‹ Zurück",false,v->slider.incrementProgressBy(-1));
        Button next=ui.button("Weiter ›",false,v->slider.incrementProgressBy(1));
        controls.addView(prev,new LinearLayout.LayoutParams(0,-2,1));
        LinearLayout.LayoutParams right=new LinearLayout.LayoutParams(0,-2,1);
        right.leftMargin=ui.dp(8);
        controls.addView(next,right);
        if (count>1) ui.add(panel,controls,2);
        SeekBar.OnSeekBarChangeListener listener=new SeekBar.OnSeekBarChangeListener(){
            @Override public void onStartTrackingTouch(SeekBar s){}
            @Override public void onStopTrackingTouch(SeekBar s){}
            @Override public void onProgressChanged(SeekBar s,int i,boolean user) {
                JSONObject p=points.get(i);
                selected=p.optLong("time");
                detail.setText(String.format(Locale.GERMANY,"%s Uhr · %d von %d\n%.5f°, %.5f° · ±%.0f m",
                    time(selected),i+1,count,p.optDouble("lat"),p.optDouble("lon"),p.optDouble("accuracy")));
                prev.setEnabled(i>0);
                next.setEnabled(i+1<count);
                trace.focus=i;
                trace.invalidate();
            }
        };
        int initial=count-1;
        for (int i=0;i<count;i++) if (points.get(i).optLong("time")==selected) { initial=i; break; }
        slider.setProgress(initial);
        slider.setOnSeekBarChangeListener(listener);
        listener.onProgressChanged(slider,initial,false);
    }

    private final class Trace extends View {
        private final List<JSONObject> points;
        private final Paint pen=new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path path=new Path();
        private final float[] xs,ys;
        int focus;

        private final TextView hint;
        private final Map<RectF,Bitmap> images=new LinkedHashMap<>();
        private double world,left,top;
        private int zoom;
        private boolean requested;
        private volatile int revision;

        Trace(List<JSONObject> points,TextView hint) {
            super(TodayActivity.this);
            this.points=points;
            this.hint=hint;
            xs=new float[points.size()];
            ys=new float[points.size()];
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }
        // Normalised Web Mercator coordinates, shared by trace and map.
        private double x(JSONObject p) { return .5+p.optDouble("lon")/360; }
        private double y(JSONObject p) {
            double lat=Math.toRadians(Math.min(85.05112878,Math.max(-85.05112878,p.optDouble("lat"))));
            return .5-Math.log(Math.tan(Math.PI/4+lat/2))/(2*Math.PI);
        }

        void resetTiles() {
            revision++;
            requested=false;
            images.clear();
            hint.setText("GPS-Spur · Norden oben");
        }
        @Override protected void onDetachedFromWindow() {
            resetTiles();
            super.onDetachedFromWindow();
        }
        @Override protected void onWindowVisibilityChanged(int visibility) {
            super.onWindowVisibilityChanged(visibility);
            if (visibility!=VISIBLE && hint!=null) resetTiles();
            else invalidate();
        }

        private void loadTiles() {
            if (requested || getWindowVisibility()!=VISIBLE || !isShown() || !getLocalVisibleRect(new Rect())) return;
            requested=true;
            int request=revision;
            int n=1<<zoom;
            double size=world/n;
            int firstX=(int)Math.floor(left/size), firstY=(int)Math.floor(top/size);
            int lastX=(int)Math.ceil((left+getWidth())/size);
            int lastY=(int)Math.ceil((top+getHeight())/size);
            for (int j=Math.max(firstY,0);j<Math.min(n,lastY);j++) {
                for (int i=Math.max(firstX,0);i<Math.min(n,lastX);i++) {
                    String tile=zoom+"/"+i+"/"+j;
                    RectF bounds=new RectF((float)(i*size-left),(float)(j*size-top),
                            (float)((i+1)*size-left),(float)((j+1)*size-top));
                    tiles.execute(()->{
                        if (revision!=request) return;
                        Bitmap bitmap=null;
                        try { bitmap=OsmTiles.get(getCacheDir(),tile); }
                        catch (java.io.IOException | RuntimeException offline) { /* GPS remains visible */ }
                        Bitmap result=bitmap;
                        runOnUiThread(()->{
                            if (request!=revision || !showMap || isDestroyed()) return;
                            if (result==null) hint.setText("Karte unvollständig · GPS-Spur bleibt sichtbar");
                            else { images.put(bounds,result); invalidate(); }
                        });
                    });
                }
            }
        }

        @Override protected void onSizeChanged(int width,int height,int oldWidth,int oldHeight) {
            path.reset();
            resetTiles();
            double minX=1,maxX=0,minY=1,maxY=0;
            for (JSONObject p:points) {
                minX=Math.min(minX,x(p)); maxX=Math.max(maxX,x(p));
                minY=Math.min(minY,y(p)); maxY=Math.max(maxY,y(p));
            }
            world=Math.min((width-ui.dp(30))/Math.max(.000002,maxX-minX),
                    (height-ui.dp(30))/Math.max(.000002,maxY-minY));
            if (world<=0) return;
            zoom=Math.min(19,Math.max(0,(int)Math.floor(Math.log(world/ui.dp(160))/Math.log(2))));
            left=(minX+maxX)*world/2-width*.5;
            top=(minY+maxY)*world/2-height*.5;
            JSONObject last=null;
            for (int i=0;i<points.size();i++) {
                JSONObject p=points.get(i);
                xs[i]=(float)(x(p)*world-left);
                ys[i]=(float)(y(p)*world-top);
                if (last==null || p.optBoolean("missed") || p.optLong("time")-last.optLong("time")>1200000
                        || !last.optString("session").equals(p.optString("session"))) path.moveTo(xs[i],ys[i]);
                else path.lineTo(xs[i],ys[i]);
                last=p;
            }
        }
        @Override protected void onDraw(Canvas c) {
            pen.setColor(AppStyle.PAPER);
            c.drawRoundRect(0,ui.dp(8),getWidth(),getHeight()-ui.dp(4),ui.dp(12),ui.dp(12),pen);
            if (showMap && world>0 && !tiles.isShutdown()) {
                loadTiles();
                pen.setFilterBitmap(true);
                for (Map.Entry<RectF,Bitmap> image:images.entrySet())
                    c.drawBitmap(image.getValue(),null,image.getKey(),pen);
                pen.setStyle(Paint.Style.STROKE);
                pen.setStrokeWidth(ui.dp(4));
                pen.setColor(AppStyle.CARD);
                c.drawPath(path,pen);
            }
            pen.setStyle(Paint.Style.STROKE);
            pen.setStrokeWidth(ui.dp(2));
            pen.setColor(AppStyle.GREEN);
            c.drawPath(path,pen);
            pen.setStyle(Paint.Style.FILL);
            for (int i=0;i<xs.length;i++) c.drawCircle(xs[i],ys[i],ui.dp(2),pen);
            pen.setColor(AppStyle.CARD);
            c.drawCircle(xs[focus],ys[focus],ui.dp(8),pen);
            pen.setColor(0xffbf580d);
            c.drawCircle(xs[focus],ys[focus],ui.dp(6),pen);
        }
    }
}
