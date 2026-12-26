package net.gerhards.rainer.lunch;

import android.app.*;
import android.os.Bundle;
import android.text.*;
import android.view.*;
import android.widget.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** Lightweight trip journal. New entries are durable before the transport is started. */
public final class VacationActivity extends Activity {
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("dd.MM.yyyy",Locale.GERMANY);
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private AppStyle ui;
    private LinearLayout page,list;
    private Store store;
    private TextView status;
    private Button reload,create;
    private JSONArray trips=new JSONArray();
    private JSONObject draft;
    private EditText title,comment;
    private boolean busy;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store=new Store(this);
        ui=new AppStyle(this);
        if (state!=null && state.containsKey("draft")) {
            try { draft=new JSONObject(state.getString("draft")); }
            catch (JSONException ignored) { draft=null; }
        }
        if (draft==null) showList();
        else edit(draft);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        if (draft!=null) {
            remember();
            state.putString("draft",draft.toString());
        }
        super.onSaveInstanceState(state);
    }
    @Override protected void onDestroy() { worker.shutdownNow(); super.onDestroy(); }
    @Override public void onBackPressed() {
        if (draft==null) super.onBackPressed();
        else backToList();
    }

    private static String date(String iso) {
        return LocalDate.parse(iso).format(DATE);
    }

    private void showList() {
        draft=null;
        page=ui.page("Reisen");
        status=ui.text("",15,AppStyle.MUTED,false);
        ui.add(page,status,6);
        if (!store.paired()) {
            status.setText("Kopple das Telefon auf der Startseite. Danach kannst du auch unterwegs Einträge speichern.");
            return;
        }
        create=ui.button("Reise anlegen",true,v->{
            String today=LocalDate.now().toString();
            JSONObject data=new JSONObject();
            set(data,"start",today);
            set(data,"end",today);
            edit(data);
        });
        ui.add(page,create,14);
        reload=ui.button("Reisen aktualisieren",false,v->load());
        ui.add(page,reload,8);
        list=ui.column();
        ui.add(page,list,0);
        showTrips();
        load();
    }

    private void load() {
        if (busy) return;
        busy=true;
        status.setText("Reisen werden geladen …");
        reload.setEnabled(false);
        worker.execute(()->{
            JSONObject result=store.cache("trips");
            String info="Offline · letzter gespeicherter Stand";
            if (SyncJob.reachable(this)) {
                try {
                    if (store.travelPending().length()>0) store.sync();
                    result=store.fetch("reisen");
                    result.getJSONArray("trips");
                    store.cache("trips",result);
                    info="Mit dem Server abgeglichen";
                } catch (Exception offline) {
                    info="Letzter gespeicherter Stand · Abgleich vorgemerkt";
                }
            }
            if (!store.cacheAllowed()) {
                result=new JSONObject();
                info="Kopplung ungültig oder widerrufen. Noch nicht übertragene Einträge bleiben auf dem Telefon.";
            }
            JSONArray data=result.optJSONArray("trips");
            String message=info;
            runOnUiThread(()->{
                busy=false;
                if (isDestroyed() || isFinishing()) return;
                trips=data==null?new JSONArray():data;
                if (draft!=null) return;
                reload.setEnabled(true);
                create.setEnabled(store.cacheAllowed());
                status.setText(message);
                showTrips();
            });
        });
    }

    private void showTrips() {
        list.removeAllViews();
        JSONArray pending=store.travelPending();
        for (int i=0;i<pending.length();i++) {
            JSONObject row=pending.optJSONObject(i);
            boolean rejected=row.optBoolean("rejected");
            LinearLayout panel=ui.card(list,rejected?"Bitte prüfen":"Noch auf dem Telefon");
            String caption=row.optString("title",row.optString("caption",""));
            if (row.has("id")) {
                caption="Reise";
                for (int t=0;t<trips.length();t++) {
                    JSONObject trip=trips.optJSONObject(t);
                    if (trip.optLong("id")==row.optLong("id")) caption=trip.optString("title");
                }
            }
            if (!row.isNull("date")) caption+=" · "+date(row.optString("date"));
            if (row.has("start")) caption+=" · "+range(row);
            ui.add(panel,ui.text(caption,16,AppStyle.GREEN,true),6);
            ui.add(panel,ui.text(row.optString("comment"),16,AppStyle.INK,false),5);
            if (!rejected && row.has("title")) noteButton(panel,row,true);
            if (rejected) {
                ui.add(panel,ui.text("Der Server hat diesen Eintrag abgelehnt. Bitte prüfe die Reisedaten und erstelle ihn erneut.",15,AppStyle.AMBER,false),8);
                ui.add(panel,ui.button("Lokalen Eintrag entfernen",false,v->new AlertDialog.Builder(this)
                    .setTitle("Abgelehnten Eintrag löschen?")
                    .setMessage("Dieser Text ist nur auf diesem Gerät gespeichert.")
                    .setNegativeButton("Behalten",null)
                    .setPositiveButton("Löschen",(dialog,which)->{
                        try { store.removeRejectedTrip(row.optString("request_id")); showTrips(); }
                        catch (Exception failure) { status.setText("Löschen fehlgeschlagen."); }
                    }).show()),8);
            }
        }
        if (trips.length()==0 && pending.length()==0 && !busy)
            ui.add(list,ui.text("Noch keine Reisen auf dem Telefon. Lege eine Reise an oder lade sie über Heimnetz oder VPN.",16,AppStyle.MUTED,false),20);
        showPage(0);
    }

    private static String range(JSONObject trip) {
        String start=trip.optString("start"),end=trip.optString("end");
        if (trip.isNull("start") || start.isEmpty()) return "Zeitraum offen";
        return date(start)+(trip.isNull("end") || end.isEmpty() || start.equals(end)?"":" – "+date(end));
    }

    private void showPage(int start) {
        int end=Math.min(start+15,trips.length());
        for (int i=start;i<end;i++) {
            JSONObject row=trips.optJSONObject(i);
            LinearLayout panel=ui.card(list,row.optString("title"));
            ui.add(panel,ui.text(range(row),15,AppStyle.MUTED,false),4);
            JSONArray comments=row.optJSONArray("comments");
            if (comments!=null && comments.length()>0) {
                LinearLayout history=ui.column();
                Button toggle=ui.button("Einträge anzeigen ("+comments.length()+")",false,v->{
                    boolean opening=history.getVisibility()!=View.VISIBLE;
                    history.setVisibility(opening?View.VISIBLE:View.GONE);
                    ((Button)v).setText(opening?"Einträge ausblenden":"Einträge anzeigen ("+comments.length()+")");
                    if (!opening || history.getChildCount()>0) return;
                    for (int j=0;j<comments.length();j++) {
                        JSONObject note=comments.optJSONObject(j);
                        String label=note.isNull("date")?"Zur Reise":date(note.optString("date"));
                        ui.add(history,ui.text(label,14,AppStyle.GREEN,true),12);
                        ui.add(history,ui.text(note.optString("comment"),16,AppStyle.INK,false),3);
                    }
                });
                ui.add(panel,toggle,10);
                history.setVisibility(View.GONE);
                ui.add(panel,history,0);
            }
            noteButton(panel,row,false);
        }
        if (end<trips.length()) ui.add(list,ui.button("Weitere Reisen",false,v->{
            list.removeView(v);
            showPage(end);
        }),10);
    }

    private void noteButton(LinearLayout panel,JSONObject row,boolean local) {
        ui.add(panel,ui.button("Notiz hinzufügen",false,v->{
            JSONObject data=new JSONObject();
            if (local) set(data,"local_trip",row.optString("request_id"));
            else set(data,"id",row.optLong("id"));
            set(data,"caption",row.optString("title"));
            if (!row.isNull("start")) {
                LocalDate first=LocalDate.parse(row.optString("start"));
                LocalDate today=LocalDate.now();
                LocalDate last=row.isNull("end")?null:LocalDate.parse(row.optString("end"));
                set(data,"first",first.toString());
                if (last!=null) set(data,"last",last.toString());
                if (!today.isBefore(first) && (last==null || !today.isAfter(last))) set(data,"date",today.toString());
            }
            edit(data);
        }),8);
    }

    private static void set(JSONObject data,String key,Object value) {
        try { data.put(key,value); }
        catch (JSONException failure) { throw new IllegalStateException(failure); }
    }

    private void remember() {
        if (title!=null) set(draft,"title",title.getText().toString());
        set(draft,"comment",comment.getText().toString());
    }

    private void backToList() {
        remember();
        if (draft.optString("title").trim().isEmpty() && draft.optString("comment").trim().isEmpty()) {
            showList();
            return;
        }
        new AlertDialog.Builder(this).setTitle("Eingabe verwerfen?")
            .setMessage("Der Text wurde noch nicht gespeichert.")
            .setNegativeButton("Weiter bearbeiten",null)
            .setPositiveButton("Verwerfen",(d,i)->showList()).show();
    }

    private void edit(JSONObject data) {
        draft=data;
        boolean trip=!data.has("id") && !data.has("local_trip");
        page=ui.page(trip?"Reise anlegen":"Notiz hinzufügen");
        page.getChildAt(0).setOnClickListener(v->backToList());
        LinearLayout form=ui.card(page,trip?"Reisedaten":data.optString("caption"));
        if (trip) {
            title=input(form,"Reiseziel","Ort oder Region",data.optString("title"),1,250);
            Button from=dayButton(form,"Beginn","start"),to=dayButton(form,"Ende","end");
            from.setOnClickListener(v->pick("start",null,null,day->{
                set(data,"start",day.toString());
                from.setText("Beginn · "+day.format(DATE));
                if (day.isAfter(LocalDate.parse(data.optString("end")))) {
                    set(data,"end",day.toString());
                    to.setText("Ende · "+day.format(DATE));
                }
            }));
            to.setOnClickListener(v->pick("end",data.optString("start"),null,day->{
                set(data,"end",day.toString());
                to.setText("Ende · "+day.format(DATE));
            }));
        } else {
            title=null;
            if (data.has("first")) {
                CheckBox daily=new CheckBox(this);
                daily.setMinHeight(ui.dp(48));
                daily.setText("Notiz für einen bestimmten Tag");
                daily.setTextColor(AppStyle.INK);
                daily.setChecked(data.has("date"));
                ui.add(form,daily,6);
                Button day=ui.button(date(data.optString("date",data.optString("first"))),false,
                    v->pick("date",data.optString("first"),data.optString("last",null),chosen->{
                        set(data,"date",chosen.toString());
                        ((Button)v).setText(chosen.format(DATE));
                    }));
                ui.add(form,day,4);
                day.setVisibility(daily.isChecked()?View.VISIBLE:View.GONE);
                daily.setOnCheckedChangeListener((v,checked)->{
                    if (checked) {
                        set(data,"date",data.optString("first"));
                        day.setText(date(data.optString("date")));
                    } else data.remove("date");
                    day.setVisibility(checked?View.VISIBLE:View.GONE);
                });
            }
        }
        comment=input(form,trip?"Kommentar zur Reise (optional)":"Notiz",
                "Was möchtest du festhalten?",data.optString("comment"),4,4000);
        TextView message=ui.text("",15,AppStyle.AMBER,false);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        ui.add(form,message,5);
        ui.add(form,ui.button(trip?"Reise speichern":"Notiz speichern",true,v->{
            remember();
            String text=data.optString("comment").trim();
            if (trip && data.optString("title").trim().isEmpty()) {
                title.setError("Gib ein Reiseziel an.");
                title.requestFocus();
                return;
            }
            if (!trip && text.isEmpty()) {
                comment.setError("Gib eine Notiz ein.");
                comment.requestFocus();
                return;
            }
            JSONObject row=new JSONObject();
            if (trip) {
                set(row,"title",data.optString("title").trim());
                set(row,"start",data.optString("start"));
                set(row,"end",data.optString("end"));
            } else {
                if (data.has("local_trip")) {
                    set(row,"local_trip",data.optString("local_trip"));
                    set(row,"caption",data.optString("caption"));
                } else set(row,"id",data.optLong("id"));
                set(row,"date",data.has("date")?data.optString("date"):JSONObject.NULL);
            }
            set(row,"comment",text);
            try {
                store.saveTravel(row);
                Toast.makeText(this,"Auf dem Telefon gespeichert",Toast.LENGTH_SHORT).show();
                showList();
            } catch (Exception failure) {
                message.setText("Speichern fehlgeschlagen. Prüfe Kopplung und Speicherplatz.");
            }
        }),6);
    }

    private Button dayButton(LinearLayout parent,String caption,String key) {
        Button b=ui.button(caption+" · "+date(draft.optString(key)),false,null);
        ui.add(parent,b,10);
        return b;
    }

    private void pick(String key,String min,String max,java.util.function.Consumer<LocalDate> result) {
        LocalDate d=LocalDate.parse(draft.optString(key));
        DatePickerDialog dialog=new DatePickerDialog(this,(picker,y,m,day)->result.accept(LocalDate.of(y,m+1,day)),
                d.getYear(),d.getMonthValue()-1,d.getDayOfMonth());
        if (min!=null) dialog.getDatePicker().setMinDate(LocalDate.parse(min).atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli());
        if (max!=null) dialog.getDatePicker().setMaxDate(LocalDate.parse(max).atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli());
        dialog.show();
    }

    private EditText input(LinearLayout parent,String label,String hint,String value,int lines,int limit) {
        TextView caption=ui.text(label,15,AppStyle.INK,true);
        ui.add(parent,caption,12);
        EditText field=new EditText(this);
        field.setId(View.generateViewId());
        caption.setLabelFor(field.getId());
        field.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
                |(lines>1?InputType.TYPE_TEXT_FLAG_MULTI_LINE:0));
        field.setSingleLine(lines==1);
        if (lines>1) field.setMinLines(lines);
        else field.setMinHeight(ui.dp(48));
        field.setGravity(Gravity.TOP|Gravity.START);
        field.setFilters(new InputFilter[]{new InputFilter.LengthFilter(limit)});
        field.setBackground(ui.surface(AppStyle.PAPER,12,AppStyle.LINE));
        field.setTextColor(AppStyle.INK);
        field.setHintTextColor(AppStyle.MUTED);
        field.setPadding(ui.dp(12),ui.dp(10),ui.dp(12),ui.dp(10));
        field.setTextSize(17);
        field.setHint(hint);
        field.setText(value);
        ui.add(parent,field,5);
        return field;
    }
}
