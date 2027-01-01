package net.gerhards.rainer.lunch;

import android.Manifest;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import java.time.Instant;
import java.time.LocalDate;
import java.util.HashMap;
import java.util.Map;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

public final class RemindersActivity extends ModuleActivity {
    @Override String module() { return "tasks"; }
    private static final int REQUEST_NOTIFICATIONS = 13;
    private static final String REQUESTED_PERMISSION = "reminders_requested_permission";
    private static final String SHOW_ARCHIVE = "show_archive";
    private static final DateTimeFormatter DATE = DateTimeFormatter
            .ofPattern("EEE, dd.MM.yyyy 'um' HH:mm",Locale.GERMANY).withZone(ZoneId.of("Europe/Berlin"));

    private Store store;
    private AppStyle style;
    private TaskVoiceCapture voice;
    private LinearLayout items;
    private LinearLayout notifications, syncing;
    private Button permissionAction;
    private Button toggle;
    private Button archiveToggle;
    private boolean showArchive;
    private TextView notificationStatus, syncStatus, syncDetail;
    private final Runnable updateSyncStatus = new Runnable() {
        @Override public void run() {
            renderSyncStatus(Reminders.snapshot(store));
            syncStatus.postDelayed(this,60_000L);
        }
    };
    private final BroadcastReceiver changes = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { render(); }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new Store(this,true);
        style = new AppStyle(this);
        showArchive = state != null && state.getBoolean(SHOW_ARCHIVE);
        LinearLayout page = style.page("Aufgaben & Hinweise",this::onBackPressed);
        voice = new TaskVoiceCapture(this, store, style, page);
        notifications = style.card(page,"Gerätebenachrichtigungen");
        notificationStatus = style.text("",15,AppStyle.MUTED,false);
        notificationStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        style.add(notifications,notificationStatus,4);
        permissionAction = style.button("",true,v -> requestNotificationAccess());
        style.add(notifications,permissionAction,8);
        toggle = style.button("",false,v -> toggleNotifications());
        style.add(notifications,toggle,8);
        syncing = style.card(page,"Abgleich");
        syncStatus = style.text("",16,AppStyle.INK,true);
        syncStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        style.add(syncing,syncStatus,4);
        syncDetail = style.text("",15,AppStyle.MUTED,false);
        style.add(syncing,syncDetail,4);
        style.add(syncing,style.button("Aufgaben und Hinweise abgleichen",false,v -> {
            if (!store.canSync()) {
                Toast.makeText(this, "Für den Abgleich auf der Startseite erneut koppeln.", Toast.LENGTH_LONG).show();
                return;
            }
            SyncJob.requestNow(this);
            Toast.makeText(this,SyncJob.reachable(this) ? "Abgleich angefordert."
                    : "Abgleich vorgemerkt. Verbinde dich mit WLAN oder VPN.",Toast.LENGTH_SHORT).show();
        }),8);
        archiveToggle = style.button("Archiv öffnen",false,v -> setArchiveVisible(!showArchive));
        archiveToggle.setVisibility(View.GONE);
        style.add(page,archiveToggle,16);
        items = style.column();
        style.add(page,items,0);
        JSONObject snapshot = Reminders.snapshot(store);
        if (store.canSync() && (!snapshot.has("tasks")
                || Reminders.syncStatus(snapshot) != ReminderSyncStatus.State.CURRENT)) SyncJob.schedule(this);
    }

    @Override public void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putBoolean(SHOW_ARCHIVE,showArchive);
    }

    @Override protected void onUnlockedBackPressed() {
        if (showArchive) setArchiveVisible(false);
        else super.onUnlockedBackPressed();
    }

    private void setArchiveVisible(boolean visible) {
        showArchive = visible;
        render();
    }

    @Override protected void onStart() {
        super.onStart();
        IntentFilter filter = new IntentFilter(Reminders.UPDATED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(changes,filter,Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(changes,filter);
    }

    @Override protected void onResume() {
        super.onResume();
        Reminders.refresh(this);
        voice.resume();
        render();
        syncStatus.postDelayed(updateSyncStatus,60_000L);
    }

    @Override protected void onPause() {
        voice.pause();
        syncStatus.removeCallbacks(updateSyncStatus);
        super.onPause();
    }

    @Override protected void onStop() {
        unregisterReceiver(changes);
        super.onStop();
    }

    @Override protected void onDestroy() {
        voice.close();
        super.onDestroy();
    }

    private void toggleNotifications() {
        boolean enable = !Reminders.enabled(this);
        Reminders.enable(this,enable);
        render();
        if (enable && !Reminders.systemAllows(this)) requestNotificationAccess();
    }

    private boolean canRequestNotificationPermission() {
        return Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                && (!Diary.prefs(this).getBoolean(REQUESTED_PERMISSION,false)
                    || shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS));
    }

    private void requestNotificationAccess() {
        if (canRequestNotificationPermission()) {
            Diary.prefs(this).edit().putBoolean(REQUESTED_PERMISSION,true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},REQUEST_NOTIFICATIONS);
        } else {
            startActivity(Reminders.notificationSettings(this));
        }
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(code,permissions,grants);
        if (code == TaskVoiceCapture.REQUEST_MICROPHONE) {
            voice.permissionResult(grants);
            return;
        }
        if (code != REQUEST_NOTIFICATIONS) return;
        Reminders.refresh(this);
        render();
    }

    private void render() {
        boolean enabled = Reminders.enabled(this);
        boolean blocked = enabled && !Reminders.systemAllows(this);
        notifications.setBackground(style.surface(blocked ? AppStyle.AMBER_PAPER : AppStyle.CARD,19,AppStyle.LINE));
        notificationStatus.setTextColor(blocked ? AppStyle.AMBER : AppStyle.MUTED);
        notificationStatus.setText(blocked ? Reminders.NOTIFICATIONS_BLOCKED
                : enabled ? "Auf diesem Gerät eingeschaltet."
                : "Auf diesem Gerät ausgeschaltet. Die Liste ist weiterhin verfügbar.");
        permissionAction.setVisibility(blocked ? View.VISIBLE : View.GONE);
        if (blocked) permissionAction.setText(canRequestNotificationPermission()
                ? "Benachrichtigungen erlauben" : "Android-Einstellungen öffnen");
        toggle.setText(enabled ? "Benachrichtigungen ausschalten" : "Benachrichtigungen einschalten");
        if (!store.cacheAllowed()) {
            archiveToggle.setVisibility(View.GONE);
            showArchive = false;
            empty(store.paired() ? "Die Kopplung wurde widerrufen." : "Bitte zuerst auf der Startseite koppeln.");
            return;
        }
        JSONObject snapshot = Reminders.snapshot(store);
        renderSyncStatus(snapshot);
        boolean archiveSupported = Reminders.archiveSupported(snapshot);
        if (!archiveSupported) showArchive = false;
        archiveToggle.setVisibility(archiveSupported ? View.VISIBLE : View.GONE);
        archiveToggle.setText(showArchive ? "Zurück zu Aufgaben und Hinweisen" : "Archiv öffnen");
        if (!snapshot.has("items")) {
            items.removeAllViews();
            return;
        }
        items.removeAllViews();
        int conflicts = snapshot.optInt("conflicts");
        if (conflicts > 0) {
            LinearLayout panel = style.card(items,"Änderung inzwischen im Web bearbeitet");
            style.add(panel,style.text("Lokale Aktionen konnten wegen einer neueren Änderung nicht übernommen werden. Prüfe den aktuellen Stand unten.",
                    15,AppStyle.MUTED,false),5);
            style.add(panel,style.button("Hinweis schließen",false,v->{
                try { Reminders.acknowledgeConflicts(store); render(); }
                catch (Exception failure) { Toast.makeText(this,"Änderung konnte nicht gespeichert werden.",Toast.LENGTH_LONG).show(); }
            }),8);
        }
        JSONArray rows = Reminders.items(snapshot);
        JSONArray tasks = snapshot.optJSONArray("tasks");
        Map<Long,JSONObject> reminders = new HashMap<>();
        ArrayList<JSONObject> notes = new ArrayList<>();
        ArrayList<JSONObject> archive = new ArrayList<>();
        long now = Reminders.now();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject item = rows.optJSONObject(i);
            if (item == null || Reminders.expired(item,now)) continue;
            if (item.optBoolean("task")) reminders.put(item.optLong("id"),item);
            else if (Reminders.archived(item) || "archive".equals(Reminders.pendingAction(snapshot,item))) {
                archive.add(item);
            } else notes.add(item);
        }
        if (showArchive) {
            renderArchive(archive);
            return;
        }
        if (tasks == null) {
            // Previous server or cache format only contains reminders.
            ArrayList<JSONObject> legacy = new ArrayList<>(reminders.values());
            legacy.sort(Comparator.comparingLong(item -> item.optLong("at")));
            section("Aufgabenerinnerungen",legacy,snapshot);
        } else if (tasks.length() > 0) {
            heading("Offene Aufgaben");
            ArrayList<JSONObject> sorted = new ArrayList<>();
            for (int i = 0; i < tasks.length(); i++) sorted.add(tasks.optJSONObject(i));
            sorted.sort(Comparator.comparing((JSONObject t) -> t.isNull("due") ? "~" : t.optString("due"))
                    .thenComparing(t -> t.isNull("due_time") ? "~" : t.optString("due_time")));
            for (JSONObject task : sorted) {
                String label = task.optString("title");
                LinearLayout card = style.card(items,label);
                if (task.isNull("due") && task.isNull("revisit")) {
                    style.add(card,style.text("Ungeplant",15,AppStyle.MUTED,false),4);
                }
                schedule(card,task,"due","Fällig am ");
                schedule(card,task,"revisit","Wiedervorlage am ");
                JSONObject reminder = reminders.get(task.optLong("reminder_id",-1));
                if (reminder != null) notification(card,reminder,snapshot);
            }
        }
        if ((tasks == null ? reminders.isEmpty() : tasks.length() == 0) && notes.isEmpty()) {
            style.add(items,style.text("Keine Aufgaben oder Hinweise vorhanden.",16,AppStyle.MUTED,false),16);
            return;
        }
        notes.sort(Comparator.comparingLong((JSONObject item) -> item.optLong("at")).reversed());
        if (!notes.isEmpty()) {
            heading("Hinweise");
            if (notes.stream().anyMatch(item -> Reminders.readLocally(snapshot,item)
                    && Reminders.canArchive(snapshot,item,now))) {
                style.add(items,style.button("Alle gelesenen Hinweise erledigen",false,v -> archiveRead()),8);
            }
            for (JSONObject note : notes) notification(style.card(items,note.optString("title")),note,snapshot);
        }
    }

    private void renderArchive(ArrayList<JSONObject> archive) {
        heading("Archiv");
        if (archive.isEmpty()) {
            style.add(items,style.text("Keine erledigten Hinweise vorhanden.",16,AppStyle.MUTED,false),8);
            return;
        }
        style.add(items,style.text("Erledigte Hinweise werden nach 90 Tagen gelöscht.",15,AppStyle.MUTED,false),8);
        archive.sort(Comparator.comparingLong((JSONObject item) -> item.optLong("archived_at",Long.MAX_VALUE))
                .thenComparingLong(item -> item.optLong("id")).reversed());
        for (JSONObject item : archive) {
            LinearLayout card = style.card(items,item.optString("title"));
            style.add(card,style.text("Hinweis vom " + DATE.format(Instant.ofEpochSecond(item.optLong("at"))),
                    15,AppStyle.MUTED,false),4);
            String status = Reminders.archived(item)
                    ? "Erledigt am " + DATE.format(Instant.ofEpochSecond(item.optLong("archived_at")))
                    : "Erledigt · Abgleich vorgemerkt";
            style.add(card,style.text(status,15,AppStyle.MUTED,false),4);
        }
    }

    private void archiveRead() {
        try {
            if (Reminders.queueReadArchive(this) > 0) {
                Toast.makeText(this,"Gelesene Hinweise ins Archiv verschoben.",Toast.LENGTH_SHORT).show();
            }
            render();
        } catch (Exception failure) {
            Toast.makeText(this,"Änderung konnte nicht gespeichert werden.",Toast.LENGTH_LONG).show();
        }
    }

    private void renderSyncStatus(JSONObject snapshot) {
        ReminderSyncStatus.State state = Reminders.syncStatus(snapshot);
        boolean attention = state.warnNow();
        syncing.setBackground(style.surface(attention ? AppStyle.AMBER_PAPER : AppStyle.CARD,19,AppStyle.LINE));
        syncStatus.setTextColor(attention ? AppStyle.AMBER : AppStyle.INK);
        String label = attention || state == ReminderSyncStatus.State.CURRENT
                ? state.label : "Abgleich von Aufgaben und Hinweisen";
        if (!label.contentEquals(syncStatus.getText())) syncStatus.setText(label);
        long last = Reminders.lastSync(snapshot);
        String detail = last > 0 ? "Letzter erfolgreicher Abgleich am " + DATE.format(Instant.ofEpochSecond(last)) + "."
                : "Ein erfolgreicher Abgleich ist über WLAN oder VPN möglich.";
        if (!detail.contentEquals(syncDetail.getText())) syncDetail.setText(detail);
    }

    private void schedule(LinearLayout card,JSONObject task,String key,String label) {
        if (task.isNull(key)) return;
        String date = LocalDate.parse(task.optString(key)).format(DateTimeFormatter.ofPattern("dd.MM.yyyy",Locale.GERMANY));
        if (!task.isNull(key+"_time")) date += " um "+task.optString(key+"_time")+" Uhr";
        style.add(card,style.text(label+date,15,AppStyle.MUTED,false),4);
    }

    private void empty(String message) {
        items.removeAllViews();
        style.add(items,style.text(message,16,AppStyle.MUTED,false),16);
    }

    private void section(String title,ArrayList<JSONObject> rows,JSONObject state) {
        if (rows.isEmpty()) return;
        heading(title);
        for (JSONObject item : rows) {
            notification(style.card(items,item.optString("title")),item,state);
        }
    }

    private void heading(String title) {
        TextView heading = style.text(title,22,AppStyle.INK,true);
        if (Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
        style.add(items,heading,22);
    }

    private void notification(LinearLayout card,JSONObject item,JSONObject state) {
        String label = item.optString("title");
        long at = item.optLong("at");
        String date = DATE.format(Instant.ofEpochSecond(at));
        style.add(card,style.text(item.optBoolean("task") ? "Erinnerung am "+date
                : at > Reminders.now() ? "Geplant für "+date : date,
                15,AppStyle.MUTED,false),4);
        String pending = Reminders.pendingAction(state,item);
        if (!pending.isEmpty()) {
            String description = "tomorrow".equals(pending) ? "Auf morgen verschieben"
                    : "done".equals(pending) ? "Als erledigt markieren" : "Gelesen";
            style.add(card,style.text(description+" · Abgleich vorgemerkt",
                    15,AppStyle.MUTED,false),8);
        } else if (item.optBoolean("task")) {
            action(card,item,label,"done","Erledigt");
            action(card,item,label,"tomorrow","Auf morgen verschieben");
        } else if (item.optBoolean("read")) {
            style.add(card,style.text("Gelesen",15,AppStyle.MUTED,false),8);
        } else {
            action(card,item,label,"read","Als gelesen markieren");
        }
        if (Reminders.canArchive(state,item,Reminders.now())) action(card,item,label,"archive","Erledigt");
    }

    private void action(LinearLayout card,JSONObject item,String title,String action,String label) {
        Button button = style.button(label,false,v -> {
            try {
                if (Reminders.queue(this,item.getLong("id"),item.getString("version"),action)
                        && "archive".equals(action)) {
                    Toast.makeText(this,"Hinweis ins Archiv verschoben.",Toast.LENGTH_SHORT).show();
                }
                render();
            } catch (Exception failure) {
                Toast.makeText(this,"Änderung konnte nicht gespeichert werden.",Toast.LENGTH_LONG).show();
            }
        });
        button.setContentDescription(label+": "+title);
        style.add(card,button,8);
    }
}
