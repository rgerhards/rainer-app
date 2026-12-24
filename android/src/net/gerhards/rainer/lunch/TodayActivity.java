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

/** One Berlin calendar day, rendered offline without sending coordinates to a map provider. */
public final class TodayActivity extends Activity {
    private static final ZoneId BERLIN=ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter CLOCK=DateTimeFormatter.ofPattern("HH:mm:ss", Locale.GERMANY);
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private AppStyle ui;
    private LinearLayout content;
    private TextView status;
    private Button reload;
    private Store store;
    private long selected;
    private int generation;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store=new Store(this);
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
    @Override protected void onDestroy() { generation++; worker.shutdownNow(); super.onDestroy(); }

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
        Trace trace=new Trace(points);
        panel.addView(trace,new LinearLayout.LayoutParams(-1,ui.dp(190)));
        ui.add(panel,ui.text("GPS-Spur · Norden oben · Lücken unterbrochen",13,AppStyle.MUTED,false),0);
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

        Trace(List<JSONObject> points) {
            super(TodayActivity.this);
            this.points=points;
            xs=new float[points.size()];
            ys=new float[points.size()];
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }
        @Override protected void onSizeChanged(int width,int height,int oldWidth,int oldHeight) {
            path.reset();
            double minX=180,maxX=-180,minY=90,maxY=-90;
            for (JSONObject p:points) {
                minX=Math.min(minX,p.optDouble("lon")); maxX=Math.max(maxX,p.optDouble("lon"));
                minY=Math.min(minY,p.optDouble("lat")); maxY=Math.max(maxY,p.optDouble("lat"));
            }
            double cos=Math.cos(Math.toRadians((minY+maxY)/2));
            double scale=Math.min((width-ui.dp(30))/Math.max(.0005,(maxX-minX)*cos),
                    (height-ui.dp(30))/Math.max(.0005,maxY-minY));
            JSONObject last=null;
            for (int i=0;i<points.size();i++) {
                JSONObject p=points.get(i);
                xs[i]=(float)(width*.5+(p.optDouble("lon")-(minX+maxX)/2)*cos*scale);
                ys[i]=(float)(height*.5-(p.optDouble("lat")-(minY+maxY)/2)*scale);
                if (last==null || p.optBoolean("missed") || p.optLong("time")-last.optLong("time")>1200000
                        || !last.optString("session").equals(p.optString("session"))) path.moveTo(xs[i],ys[i]);
                else path.lineTo(xs[i],ys[i]);
                last=p;
            }
        }
        @Override protected void onDraw(Canvas c) {
            pen.setColor(AppStyle.PAPER);
            c.drawRoundRect(0,ui.dp(8),getWidth(),getHeight()-ui.dp(4),ui.dp(12),ui.dp(12),pen);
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
