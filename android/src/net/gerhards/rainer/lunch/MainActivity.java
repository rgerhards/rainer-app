package net.gerhards.rainer.lunch;

import android.app.AlertDialog;
import android.app.Dialog;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends ProtectedActivity {
    private static final int PAPER = AppStyle.PAPER;
    private static final int WHITE = AppStyle.CARD;
    private static final int INK = AppStyle.INK;
    private static final int MUTED = AppStyle.MUTED;
    private static final int GREEN = AppStyle.GREEN;
    private static final int MINT = AppStyle.MINT;
    private static final int LINE = AppStyle.LINE;
    private static final int AMBER = Color.rgb(121, 71, 19);
    private static final int AMBER_BG = Color.rgb(253, 238, 215);
    private static final int DANGER = Color.rgb(145, 44, 37);
    private static final int PICK_PHOTO = 41;
    private static final int TAKE_PHOTO = 42;
    private static final long OPEN_SYNC_AGE_MS = 10 * 60_000L;
    private static final String PAIR_PAGE = "https://rainerapp.grf.gerhards.net/mittagessen/mobil/";
    private static final String PROMPTED_PAIRING = "prompted_pairing";
    private static final ZoneId BERLIN = ZoneId.of("Europe/Berlin");
    private static final DateTimeFormatter DAY = DateTimeFormatter.ofPattern("EEE", Locale.GERMANY);
    private static final DateTimeFormatter SHORT = DateTimeFormatter.ofPattern("dd.MM.", Locale.GERMANY);
    private static final DateTimeFormatter LONG = DateTimeFormatter.ofPattern("EEEE, d. MMMM", Locale.GERMANY);

    private final ExecutorService networkWorker = Executors.newSingleThreadExecutor();
    private final ExecutorService photoWorker = Executors.newSingleThreadExecutor();
    private final Handler diaryStatusTimer = new Handler(Looper.getMainLooper());
    private final Runnable updateDiaryStatus = new Runnable() {
        @Override public void run() {
            if (meals) return;
            if (diaryStatus != null) {
                diaryStatus.setText(DiaryActivity.recordingStatus(MainActivity.this));
                altitude.setText(LastAltitude.label(MainActivity.this));
            }
            todayLabel.setText(LONG.format(LocalDate.now(BERLIN)));
            diaryStatusTimer.postDelayed(this, 5_000L);
        }
    };
    private final Runnable updateReminderStatus = new Runnable() {
        @Override public void run() {
            renderReminderStatus();
            diaryStatusTimer.postDelayed(this,60_000L);
        }
    };
    private final BroadcastReceiver profileChanges = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (isFinishing()) return;
            if (Reminders.UPDATED.equals(intent.getAction())) renderReminderStatus();
            else renderHome();
        }
    };
    private final ConnectivityManager.NetworkCallback connectivity =
            new ConnectivityManager.NetworkCallback() {
                @Override public void onAvailable(Network network) {
                    runOnUiThread(() -> {
                        if (started && !isDestroyed() && !isFinishing()) renderSync();
                    });
                }

                @Override public void onLost(Network network) {
                    runOnUiThread(() -> {
                        if (started && !isDestroyed() && !isFinishing()) renderSync();
                    });
                }
            };
    private Store store;
    private ConnectivityManager connections;
    private LinearLayout home;
    private LinearLayout status;
    private LinearLayout topStatus, bottomStatus;
    private LinearLayout reminderWarning, dueReminders;
    private TextView reminderPermissionWarning, reminderSyncWarning;
    private TextView diaryStatus, altitude, todayLabel;
    private AppStyle ui;
    private boolean meals;
    private LinearLayout dateChips;
    private LinearLayout featured;
    private LinearLayout history;
    private HorizontalScrollView dateScroll;
    private LocalDate today;
    private LocalDate selected;
    private boolean started;
    private boolean resumed;
    private boolean observingNetwork;
    private boolean syncing;
    private boolean syncAgain;
    private boolean pairing;
    private boolean changingAccount;
    private String renderedModules;
    private Dialog pairingDialog;
    private SharedPreferences pairingPrompt;
    private Dialog editorDialog;
    private LocalDate editingDate;
    private String editingVersion;
    private EditText mealInput;
    private EditText commentInput;
    private ImageView editorImage;
    private TextView editorMessage;
    private Button editorSave;
    private String editedPhoto = "";
    private String captureName;
    private boolean loadingPhoto;
    private int editorRevision;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new Store(this);
        pairingPrompt = getSharedPreferences("home", MODE_PRIVATE);
        connections = getSystemService(ConnectivityManager.class);
        today = LocalDate.now(BERLIN);
        selected = state == null ? today : restoredDate(state.getString("selected"));
        if (store.canSync()) SyncJob.watch(this);
        buildHome();

        if (meals && store.module("lunch") && state != null && state.containsKey("editing")) {
            captureName = state.getString("capture");
            openEditor(restoredDate(state.getString("editing")));
            if (editorDialog != null) {
                editingVersion = state.getString("editingVersion", editingVersion);
                mealInput.setText(state.getString("meal", ""));
                commentInput.setText(state.getString("comment", ""));
                Object retained = getLastNonConfigurationInstance();
                if (retained instanceof String) {
                    editedPhoto = (String) retained;
                    refreshEditorPhoto();
                } else if (state.getBoolean("removePhoto")) {
                    editedPhoto = "";
                    refreshEditorPhoto();
                }
            }
        }
    }

    @Override protected void onStart() {
        super.onStart();
        started = true;
        IntentFilter filter = new IntentFilter(Store.PROFILE_CHANGED);
        filter.addAction(Reminders.UPDATED);
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(profileChanges,filter,Context.RECEIVER_NOT_EXPORTED);
        else registerReceiver(profileChanges,filter);
        if (connections != null) {
            try {
                connections.registerDefaultNetworkCallback(connectivity);
                observingNetwork = true;
            } catch (SecurityException ignored) {
                // Foreground and manual sync remain available.
            }
        }
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        RestMonitor.wifiHeartbeat();
        LocalDate current = LocalDate.now(BERLIN);
        if (!today.equals(current)) {
            if (selected.equals(today) || selected.isBefore(current.minusDays(13))) selected = current;
            today = current;
        }
        renderHome();
        updateDiaryStatus.run();
        if (!meals) diaryStatusTimer.postDelayed(updateReminderStatus,60_000L);
        Reminders.refresh(this);
        long now = System.currentTimeMillis();
        long lastSync = store.lastFullSync();
        if (SyncTiming.due(now,lastSync,OPEN_SYNC_AGE_MS)) {
            requestSync(false, true);
        }
    }

    @Override protected void onPause() {
        resumed = false;
        diaryStatusTimer.removeCallbacks(updateDiaryStatus);
        diaryStatusTimer.removeCallbacks(updateReminderStatus);
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused && home != null) home.post(this::offerPairing);
    }

    @Override protected void onAppAccessChanged(boolean allowed) {
        if (allowed && home != null) home.post(this::offerPairing);
    }

    @Override protected void onStop() {
        started = false;
        unregisterReceiver(profileChanges);
        if (observingNetwork) {
            connections.unregisterNetworkCallback(connectivity);
            observingNetwork = false;
        }
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("selected", selected.toString());
        if (editorDialog != null) {
            state.putString("editing", editingDate.toString());
            state.putString("meal", mealInput.getText().toString());
            state.putString("comment", commentInput.getText().toString());
            state.putBoolean("removePhoto", editedPhoto.isEmpty());
            state.putString("capture", captureName);
            state.putString("editingVersion", editingVersion);
        }
        super.onSaveInstanceState(state);
    }

    @Override public Object onRetainNonConfigurationInstance() {
        return editorDialog == null ? null : editedPhoto;
    }

    @Override protected void onDestroy() {
        if (editorDialog != null) editorDialog.dismiss();
        if (pairingDialog != null) pairingDialog.dismiss();
        networkWorker.shutdown();
        photoWorker.shutdown();
        super.onDestroy();
    }

    private LocalDate restoredDate(String stored) {
        LocalDate date = stored == null ? today : LocalDate.parse(stored);
        return date.isAfter(today) || date.isBefore(today.minusDays(13)) ? today : date;
    }

    private void buildHome() {
        ui = new AppStyle(this);
        meals=getIntent().getBooleanExtra("meals",false);
        if (meals && !store.module("lunch")) {
            finish();
            return;
        }
        renderedModules = modules();
        home=ui.page(meals?"Mittagessen":null);
        status=vertical();
        reminderWarning = null;
        if (!meals) {
            if (store.module("tasks")) {
                reminderWarning = ui.card(home,null);
                reminderWarning.setBackground(ui.surface(AppStyle.AMBER_PAPER,19,LINE));
                dueReminders = vertical();
                add(reminderWarning,dueReminders,0);
                reminderPermissionWarning = text(Reminders.NOTIFICATIONS_BLOCKED,16,AMBER,true);
                reminderPermissionWarning.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
                add(reminderWarning,reminderPermissionWarning,4);
                reminderSyncWarning = text("",16,AMBER,true);
                reminderSyncWarning.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
                add(reminderWarning,reminderSyncWarning,4);
            }
            topStatus = vertical();
            add(home,topStatus,0);
            if (reminderWarning != null) {
                add(home,button("Aufgaben & Hinweise",false,v -> open(RemindersActivity.class)),10);
            }
            todayLabel=text("",15,MUTED,false);
            add(home,todayLabel,14);
            add(home,text("Mein Tag",34,INK,true),0);
            diaryStatus = null;
            if (store.module("timeline")) {
                LinearLayout panel=vertical();
                panel.setBackground(ui.ripple(GREEN,21,0));
                panel.setClipToOutline(true);
                panel.setFocusable(true);
                panel.setOnClickListener(v -> open(DiaryActivity.class));
                LinearLayout info=vertical();
                info.setPadding(dp(18),dp(15),dp(18),0);
                add(info,text("Standort & Akku   ›",18,WHITE,true),0);
                diaryStatus=text("",15,0xffd9f6ec,false);
                add(info,diaryStatus,6);
                altitude=text("",15,WHITE,true);
                add(info,altitude,8);
                add(panel,info,0);
                panel.addView(new DayArt(this),new LinearLayout.LayoutParams(-1,dp(54)));
                add(home,panel,14);
                shortcuts("Zeitachse","Heute ansehen",TodayActivity.class,
                          "Fahrtmodus","Ladeparks",DriveActivity.class,0);
            } else if (store.module("tracks")) {
                add(home,button("Tracks aufzeichnen",false,v -> startActivity(
                        new Intent(this, DiaryActivity.class).putExtra("tracks",true))),12);
            }
            boolean lunch=store.module("lunch"), travel=store.module("vacations");
            if (lunch && travel)
                shortcuts("Mittagessen","Letzte 14 Tage",MainActivity.class,
                          "Reisen","Reisejournal",VacationActivity.class,2);
            else if (lunch) add(home,button("Mittagessen",false,v -> open(MainActivity.class)),12);
            else if (travel) add(home,button("Reisen",false,v -> open(VacationActivity.class)),12);
            if (store.module("water")) add(home,button("Wasserzähler ablesen",false,v -> open(WaterActivity.class)),12);
            if (store.module("health")) add(home,button("Gewicht erfassen",false,v -> open(WeightActivity.class)),12);
            if (store.module("purchases")) {
                add(home,button("Bon scannen",false,v -> startActivity(
                        new Intent(this, ReceiptActivity.class).putExtra(ReceiptActivity.SCAN,true))),12);
                add(home,button("Belegeingang",false,v -> open(ReceiptActivity.class)),8);
            }
            if (store.module("timeline")) add(home,button("GPS live anzeigen",false,v -> open(GpsActivity.class)),12);
            bottomStatus = vertical();
            add(home,bottomStatus,14);
            add(home,button("App sperren",false,v -> lockApp()),10);
            if (store.paired()) add(home,button("Kopplung lösen",false,v -> unlink()),10);
            renderHome();
            return;
        }
        add(home,status,12);
        add(home,text("Tag auswählen",18,INK,true),20);
        dateScroll=new HorizontalScrollView(this);
        dateScroll.setHorizontalScrollBarEnabled(false);
        dateChips=horizontal();
        dateScroll.addView(dateChips);
        add(home,dateScroll,8);
        featured=vertical();
        add(home,featured,14);
        add(home,text("Letzte 14 Tage",21,INK,true),24);
        history=vertical();
        add(home,history,8);
        renderHome();
        dateScroll.post(() -> {
            int index=(int)java.time.temporal.ChronoUnit.DAYS.between(selected,today);
            View chip=dateChips.getChildAt(index);
            if (chip!=null) dateScroll.scrollTo(Math.max(0,chip.getLeft()-dp(16)),0);
        });
    }

    private String modules() {
        StringBuilder key = new StringBuilder().append(store.paired()).append(store.pairingRevoked());
        for (String module : new String[]{"timeline", "tracks", "lunch", "vacations", "tasks", "water", "health", "purchases"})
            key.append(store.module(module));
        return key.toString();
    }

    private void unlink() {
        if (changingAccount || pairingDialog != null) return;
        secureDialog().setTitle("Kopplung lösen?")
                .setMessage("Das Konto und seine Erinnerungen verschwinden von diesem Gerät. Nicht übertragene Einträge bleiben dem bisherigen Konto zugeordnet.")
                .setNegativeButton("Abbrechen",null)
                .setPositiveButton("Kopplung lösen",(dialog,which)->{
                    changingAccount = true;
                    renderSync();
                    Tracking.suspend(this);
                    SyncJob.cancel(this);
                    networkWorker.execute(()->{
                        boolean succeeded;
                        try { store.unpair(); succeeded = true; }
                        catch (Exception failure) { succeeded = false; }
                        final boolean done = succeeded;
                        runOnUiThread(()->{
                            changingAccount = false;
                            if (isFinishing() || isDestroyed()) return;
                            renderHome();
                            if (!done) tell("Kopplung konnte nicht gelöst werden.");
                        });
                    });
                }).show();
    }

    private void open(Class<?> destination) {
        Intent intent=new Intent(this,destination);
        if (destination==MainActivity.class) intent.putExtra("meals",true);
        startActivity(intent);
    }

    private void shortcuts(String first,String detailA,Class<?> a,String second,String detailB,Class<?> b,int icon) {
        LinearLayout row=horizontal();
        android.content.res.Configuration config=getResources().getConfiguration();
        boolean stack=config.screenWidthDp<350 || config.fontScale>1.18f;
        if (stack) row.setOrientation(LinearLayout.VERTICAL);
        for (int i=0;i<2;i++) {
            String title=i==0?first:second;
            String detail=i==0?detailA:detailB;
            Class<?> destination=i==0?a:b;
            LinearLayout tile=vertical();
            tile.setBackground(ui.ripple(WHITE,17,LINE));
            tile.setPadding(dp(14),dp(13),dp(12),dp(13));
            tile.setFocusable(true);
            tile.setContentDescription(title+", "+detail);
            tile.setOnClickListener(v -> open(destination));
            tile.addView(new DayArt(this,icon+i),new LinearLayout.LayoutParams(dp(26),dp(26)));
            add(tile,text(title,17,INK,true),7);
            add(tile,text(detail,14,MUTED,false),1);
            LinearLayout.LayoutParams lp=stack ? new LinearLayout.LayoutParams(-1,-2)
                    : new LinearLayout.LayoutParams(0,-1,1);
            if (i==1) {
                if (stack) lp.topMargin=dp(10);
                else lp.setMarginStart(dp(10));
            }
            row.addView(tile,lp);
        }
        add(home,row,10);
    }

    private void renderHome() {
        if (!modules().equals(renderedModules)) {
            if (meals && editorDialog != null) editorDialog.dismiss();
            buildHome();
            return;
        }
        if (status == null) return;
        renderSync();
        renderReminderStatus();
        if (!meals) return;
        renderDays();
        List<JSONObject> latestEntries = store.entries();
        renderFeatured(findEntry(latestEntries, selected));
        history.removeAllViews();
        for (int offset = 0; offset < 14; offset++) {
            LocalDate date = today.minusDays(offset);
            JSONObject entry = findEntry(latestEntries, date);
            boolean conflict = store.conflict(date.toString());
            if (entry != null || conflict) add(history, historyRow(date, entry, conflict), 5);
        }
        if (history.getChildCount() == 0) {
            TextView empty = text("Für diesen Zeitraum gibt es noch keine Einträge.", 15, MUTED, false);
            add(history, empty, 3);
        }
    }

    private void renderReminderStatus() {
        if (reminderWarning == null) return;
        if (!store.module("tasks")) {
            reminderWarning.setVisibility(View.GONE);
            return;
        }
        boolean enabled = Reminders.enabled(this);
        boolean blocked = !enabled || !Reminders.systemAllows(this);
        String warning = enabled ? Reminders.NOTIFICATIONS_BLOCKED
                : "Gerätebenachrichtigungen für Aufgaben und Hinweise sind ausgeschaltet.";
        if (!warning.contentEquals(reminderPermissionWarning.getText())) reminderPermissionWarning.setText(warning);
        JSONObject snapshot = Reminders.snapshot(store);
        ReminderSyncStatus.State state = Reminders.syncStatus(snapshot);
        boolean syncWarning = state.warnNow();
        reminderPermissionWarning.setVisibility(blocked ? View.VISIBLE : View.GONE);
        reminderSyncWarning.setVisibility(syncWarning ? View.VISIBLE : View.GONE);
        if (!state.label.contentEquals(reminderSyncWarning.getText())) reminderSyncWarning.setText(state.label);
        boolean hasDue = renderDueReminders(snapshot);
        reminderWarning.setVisibility(hasDue || blocked || syncWarning ? View.VISIBLE : View.GONE);
        reminderWarning.setBackground(ui.surface(blocked || syncWarning ? AppStyle.AMBER_PAPER : WHITE,19,LINE));
    }

    private boolean renderDueReminders(JSONObject snapshot) {
        dueReminders.removeAllViews();
        JSONArray items = Reminders.items(snapshot);
        long now = Reminders.now();
        int due = 0;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || item.optLong("at", Long.MAX_VALUE) > now
                    || item.optBoolean("read") || Reminders.archived(item) || Reminders.expired(item, now)
                    || !Reminders.pendingAction(snapshot, item).isEmpty()) continue;
            if (++due > 2) continue;
            if (due == 1) {
                TextView heading = text("Fällige Erinnerungen & Hinweise",18,INK,true);
                if (Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
                add(dueReminders,heading,0);
            }
            TextView title = text(item.optString("title"),16,INK,false);
            title.setMaxLines(2);
            title.setEllipsize(android.text.TextUtils.TruncateAt.END);
            add(dueReminders,title,6);
        }
        if (due > 2) add(dueReminders,text("Weitere fällige Hinweise: " + (due - 2),15,INK,true),6);
        return due > 0;
    }

    private void placeSyncStatus(boolean needsPairing) {
        if (meals) return;
        LinearLayout destination = needsPairing ? topStatus : bottomStatus;
        ViewGroup parent = (ViewGroup) status.getParent();
        if (parent != destination) {
            if (parent != null) parent.removeView(status);
            add(destination,status,0);
        }
        topStatus.setVisibility(needsPairing ? View.VISIBLE : View.GONE);
        bottomStatus.setVisibility(needsPairing ? View.GONE : View.VISIBLE);
    }

    private void renderSync() {
        status.removeAllViews();
        status.setPadding(dp(14), dp(9), dp(9), dp(9));
        boolean online = online();
        boolean paired = store.paired();
        boolean revoked = store.pairingRevoked();
        boolean canSync = store.canSync();
        placeSyncStatus(!canSync);
        if (canSync && pairingPrompt.contains(PROMPTED_PAIRING)) {
            pairingPrompt.edit().remove(PROMPTED_PAIRING).apply();
        } else if (!canSync && !meals) {
            home.post(this::offerPairing);
        }
        boolean attention = !canSync || !online || store.pending();
        status.setBackground(shape(attention ? AMBER_BG : MINT, 17, Color.TRANSPARENT));
        LinearLayout row = horizontal();
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout copy = vertical();
        String heading;
        String detail;
        if (changingAccount) {
            heading = "Kopplung wird gelöst";
            detail = null;
        } else if (revoked) {
            heading = "Kopplung ungültig oder widerrufen";
            detail = "Du kannst lokal weiterarbeiten. Für den Abgleich erneut koppeln.";
        } else if (!paired) {
            heading = "Gerät noch nicht gekoppelt";
            detail = "Einmal koppeln. Danach kannst du auch offline eintragen.";
        } else if (syncing) {
            heading = "Abgleich läuft";
            detail = null;
        } else if (!online) {
            heading = "Offline";
            detail = store.pending() ? "Änderungen sind auf diesem Gerät gespeichert." : "Einträge sind weiterhin verfügbar.";
        } else {
            heading = store.pending() ? "Abgleich ausstehend" : "Gerät gekoppelt";
            detail = store.status();
        }

        add(copy, text(heading, 14, attention ? AMBER : GREEN, true), 0);
        if (detail != null && !detail.isEmpty() && !detail.equals(heading)) {
            add(copy, text(detail, 13, MUTED, false), 3);
        }
        boolean stacked=!canSync || getResources().getConfiguration().screenWidthDp<350
                || getResources().getConfiguration().fontScale>1.18f;
        if (stacked) row.setOrientation(LinearLayout.VERTICAL);
        row.addView(copy,stacked?new LinearLayout.LayoutParams(-1,-2):new LinearLayout.LayoutParams(0,-2,1));
        String actionLabel = revoked ? "Erneut koppeln" : canSync ? "Abgleichen" : "Gerät koppeln";
        Button action = button(actionLabel, !canSync,
                canSync ? view -> requestSync(true) : view -> showPairing());
        action.setEnabled(!syncing && !pairing && !changingAccount);
        LinearLayout.LayoutParams actionParams = new LinearLayout.LayoutParams(-2, -2);
        if (stacked) actionParams.topMargin=dp(6);
        else actionParams.setMarginStart(dp(6));
        row.addView(action, actionParams);
        add(status, row, 0);
    }

    private void renderDays() {
        int position = dateScroll.getScrollX();
        dateChips.removeAllViews();
        for (int offset = 0; offset < 14; offset++) {
            LocalDate date = today.minusDays(offset);
            boolean active = selected.equals(date);
            String day = offset == 0 ? "Heute" : offset == 1 ? "Gestern" : DAY.format(date);
            TextView chip = text(day + "\n" + SHORT.format(date), 13, active ? WHITE : INK, true);
            chip.setGravity(Gravity.CENTER);
            chip.setMinHeight(dp(58));
            chip.setMinWidth(dp(62));
            chip.setPadding(dp(9), dp(6), dp(9), dp(6));
            chip.setBackground(clickable(active ? GREEN : WHITE, 13, active ? GREEN : LINE));
            chip.setContentDescription((offset == 0 ? "Heute, " : "") + LONG.format(date));
            chip.setFocusable(true);
            chip.setSelected(active);
            chip.setOnClickListener(v -> {
                selected = date;
                renderHome();
            });
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
            params.setMarginEnd(dp(6));
            dateChips.addView(chip, params);
        }
        dateScroll.post(() -> dateScroll.scrollTo(position, 0));
    }

    private void renderFeatured(JSONObject entry) {
        featured.removeAllViews();
        featured.setBackground(shape(WHITE, 22, LINE));
        featured.setPadding(dp(17), dp(16), dp(17), dp(15));
        boolean conflict = store.conflict(selected.toString());
        TextView date = text(LONG.format(selected), 14, GREEN, true);
        add(featured, date, 0);
        if (entry == null) {
            add(featured, text("Kein Eintrag", 25, INK, true), 4);
        } else {
            add(featured, text(entry.optString("meal"), 26, INK, true), 4);
            String comment = entry.optString("comment");
            if (!comment.isEmpty()) add(featured, text(comment, 15, MUTED, false), 7);
            String photo = entry.optString("photo");
            if (!photo.isEmpty()) {
                ImageView image = image();
                if (Photo.show(image, photo)) {
                    LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, dp(135));
                    params.topMargin = dp(12);
                    featured.addView(image, params);
                }
            }
        }
        if (conflict) {
            TextView warning = text("Konflikt beim Abgleich", 15, AMBER, true);
            add(featured, warning, 12);
            add(featured, text("Für diesen Tag wurde auch in der Web-App eine Änderung gespeichert.", 14, MUTED, false), 3);
            add(featured, button("Web-Version übernehmen", false, view -> askDiscard(selected)), 9);
        } else if (store.paired()) {
            final LocalDate dateToEdit = selected;
            add(featured, button(entry == null ? "Eintragen" : "Bearbeiten", true,
                    view -> openEditor(dateToEdit)), 12);
        }
    }

    private View historyRow(LocalDate date, JSONObject entry, boolean conflict) {
        LinearLayout row = horizontal();
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(57));
        row.setPadding(dp(13), dp(8), dp(10), dp(8));
        row.setBackground(clickable(WHITE, 13, LINE));
        View label = text(SHORT.format(date), 14, MUTED, true);
        row.addView(label, new LinearLayout.LayoutParams(dp(54), -2));
        LinearLayout copy = vertical();
        TextView title = text(entry == null ? "Mittagessen" : entry.optString("meal"), 16, INK, true);
        title.setMaxLines(2);
        add(copy, title, 0);
        if (conflict) add(copy, text("Abgleichkonflikt", 13, AMBER, false), 2);
        row.addView(copy, new LinearLayout.LayoutParams(0, -2, 1));
        TextView arrow = text("›", 23, GREEN, false);
        arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.addView(arrow);
        row.setFocusable(true);
        row.setOnClickListener(v -> {
            selected = date;
            renderHome();
            if (conflict) featured.requestRectangleOnScreen(new android.graphics.Rect(0, 0,
                    featured.getWidth(), featured.getHeight()), false);
            else openEditor(date);
        });
        return row;
    }

    private JSONObject findEntry(List<JSONObject> entries, LocalDate date) {
        String key = date.toString();
        for (JSONObject entry : entries) {
            if (entry.optString("date").equals(key)) return entry;
        }
        return null;
    }

    private String stateVersion(JSONObject entry) {
        return entry == null ? "" : entry.optString("version");
    }

    private void openEditor(LocalDate date) {
        if (editorDialog != null) return;
        if (store.conflict(date.toString())) {
            askDiscard(date);
            return;
        }
        editingDate = date;
        JSONObject existing = findEntry(store.entries(), date);
        editingVersion = stateVersion(existing);
        editedPhoto = existing == null ? "" : existing.optString("photo");
        loadingPhoto = false;
        editorRevision += 1;
        editorDialog = new Dialog(this);
        LinearLayout sheet = vertical();
        sheet.setPadding(dp(18), dp(16), dp(18), dp(12));
        sheet.setBackground(shape(WHITE, 24, LINE));

        LinearLayout fields = vertical();
        add(fields, text(LONG.format(date), 14, GREEN, true), 0);
        add(fields, text(existing == null ? "Mittagessen eintragen" : "Mittagessen bearbeiten", 25, INK, true), 4);
        mealInput = field("Gericht", "Was gab es zum Mittagessen?", existing == null ? "" : existing.optString("meal"), 2, fields);
        commentInput = field("Kommentar", "Optional", existing == null ? "" : existing.optString("comment"), 3, fields);
        add(fields, text("Foto", 15, INK, true), 14);
        editorImage = image();
        LinearLayout.LayoutParams previewParams = new LinearLayout.LayoutParams(-1, dp(140));
        previewParams.topMargin = dp(6);
        fields.addView(editorImage, previewParams);
        refreshEditorPhoto();
        add(fields, button("Foto aufnehmen oder auswählen", false, view -> choosePhoto()), 6);
        editorMessage = text("", 14, DANGER, false);
        editorMessage.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(fields, editorMessage, 6);
        if (existing != null) add(fields, button("Eintrag löschen", false, view -> askDelete(date)), 4);

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(false);
        scroll.addView(fields);
        sheet.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout actions = horizontal();
        actions.setGravity(Gravity.END);
        actions.addView(button("Abbrechen", false, v -> editorDialog.dismiss()));
        editorSave = button("Speichern", true, v -> saveEditor());
        actions.addView(editorSave);
        add(sheet, actions, 8);

        editorDialog.setContentView(sheet);
        editorDialog.setOnDismissListener(dialog -> {
            editorRevision += 1;
            editorDialog = null;
            editingDate = null;
        });
        sheet.setFocusableInTouchMode(true);
        protectDialog(editorDialog).show();
        sheet.requestFocus();
        Window window = editorDialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));
            window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                    | WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);
            window.setLayout(Math.min(getResources().getDisplayMetrics().widthPixels - dp(24), dp(510)),
                    dp(Math.min(getResources().getConfiguration().screenHeightDp - 40, 590)));
        }
    }

    private ImageView image() {
        ImageView image = new ImageView(this);
        image.setScaleType(ImageView.ScaleType.CENTER_CROP);
        image.setBackground(shape(MINT, 12, Color.TRANSPARENT));
        image.setClipToOutline(true);
        image.setContentDescription("Foto zum Mittagessen");
        return image;
    }

    private void refreshEditorPhoto() {
        boolean shown = editorImage != null && Photo.show(editorImage, editedPhoto);
        if (editorImage != null) editorImage.setVisibility(shown ? View.VISIBLE : View.GONE);
    }

    private void saveEditor() {
        if (loadingPhoto || editingDate == null) return;
        String meal = mealInput.getText().toString().trim();
        if (meal.isEmpty()) {
            mealInput.setError("Bitte gib ein Gericht ein.");
            mealInput.requestFocus();
            return;
        }
        if (store.conflict(editingDate.toString())) {
            editorMessage.setText("Der Web-Eintrag hat sich geändert. Schließe das Formular, um den Konflikt zu prüfen.");
            return;
        }
        try {
            store.save(editingDate.toString(), meal, commentInput.getText().toString().trim(),
                    editedPhoto, editingVersion);
        } catch (IllegalStateException error) {
            editorMessage.setText(error.getMessage());
            return;
        }
        editorDialog.dismiss();
        renderHome();
        requestSync(true);
    }

    private void askDelete(LocalDate date) {
        String expectedVersion = editingVersion;
        secureDialog()
                .setTitle("Mittagessen löschen?")
                .setMessage(LONG.format(date))
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Löschen", (dialog, button) -> {
                    try {
                        store.delete(date.toString(), expectedVersion);
                    } catch (IllegalStateException error) {
                        editorMessage.setText(error.getMessage());
                        return;
                    }
                    if (editorDialog != null) editorDialog.dismiss();
                    renderHome();
                    requestSync(true);
                })
                .show();
    }

    private void askDiscard(LocalDate date) {
        secureDialog()
                .setTitle("Web-Version übernehmen?")
                .setMessage("Deine noch nicht abgeglichene Änderung für diesen Tag wird verworfen.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Übernehmen", (dialog, button) -> {
                    try {
                        store.discard(date.toString());
                        renderHome();
                        requestSync(true);
                    } catch (IllegalStateException error) {
                        tell(error.getMessage());
                    }
                }).show();
    }

    private String pairingNeed() {
        return store.pairingRevoked() ? "revoked" : "unpaired";
    }

    private void offerPairing() {
        if (meals || !resumed || !hasWindowFocus() || isFinishing() || isDestroyed() || !isAppUnlocked()
                || store.canSync() || pairingNeed().equals(pairingPrompt.getString(PROMPTED_PAIRING,""))) return;
        showPairing();
    }

    private void showPairing() {
        if (pairing || pairingDialog != null || changingAccount || store.canSync() || !isAppUnlocked()) return;
        boolean revoked = store.pairingRevoked();
        LinearLayout form = vertical();
        form.setPadding(dp(20), dp(6), dp(20), dp(4));
        add(form, text("Kopplungscode",14,INK,true),0);
        PairingCodeInput code = new PairingCodeInput(this);
        add(form, code, 4);
        add(form, text("Erzeuge den Code in der Web-App unter Einstellungen → Geräte und Daten → Android-App.", 15, MUTED, false), 12);
        add(form, button("Android-App in der Web-App öffnen", false,
                v -> {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(PAIR_PAGE)));
                    } catch (ActivityNotFoundException unavailable) {
                        tell("Auf diesem Gerät ist kein Browser verfügbar.");
                    }
                }), 5);
        TextView message = text("", 14, DANGER, false);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(form, message, 6);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(form);
        AlertDialog dialog = secureDialog()
                .setTitle(revoked ? "Gerät erneut koppeln" : "Gerät koppeln")
                .setView(scroll)
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton(revoked ? "Erneut koppeln" : "Koppeln", null)
                .create();
        pairingDialog = dialog;
        dialog.setOnDismissListener(ignored -> pairingDialog = null);
        dialog.setOnShowListener(ignored -> {
            Button submit = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            code.onDone(submit::performClick);
            submit.setOnClickListener(view -> {
                if (pairing) return;
                String value = code.value();
                if (value.isEmpty()) {
                    code.showIncomplete();
                    return;
                }
                if (!online()) {
                    message.setText("Verbinde das Gerät mit WLAN oder VPN.");
                    return;
                }
                pairing = true;
                dialog.setCancelable(false);
                dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
                submit.setEnabled(false);
                message.setText("Kopplung läuft …");
                renderSync();
                networkWorker.execute(() -> {
                    Exception failure = null;
                    try {
                        store.pair(value);
                    } catch (Exception error) {
                        failure = error;
                    }
                    final boolean succeeded = failure == null;
                    runOnUiThread(() -> {
                        if (isDestroyed() || isFinishing()) return;
                        pairing = false;
                        renderHome();
                        if (succeeded) {
                            dialog.dismiss();
                            requestSync(false);
                        } else {
                            dialog.setCancelable(true);
                            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
                            submit.setEnabled(true);
                            String statusText = store.status();
                            message.setText(statusText == null || statusText.isEmpty()
                                    ? "Kopplung fehlgeschlagen. Prüfe den Code und versuche es erneut."
                                    : statusText);
                        }
                    });
                });
            });
        });
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        dialog.show();
        pairingPrompt.edit().putString(PROMPTED_PAIRING,pairingNeed()).apply();
    }

    private void requestSync(boolean userAction) {
        requestSync(userAction, false);
    }

    private void requestSync(boolean userAction, boolean staleOnly) {
        if (!store.canSync() || pairing || changingAccount) return;
        if (!online()) {
            if (userAction) SyncJob.schedule(this);
            return;
        }
        if (syncing) {
            syncAgain = syncAgain || userAction;
            return;
        }
        syncing = true;
        renderSync();
        networkWorker.execute(() -> {
            try {
                if (staleOnly) store.syncIfStale(OPEN_SYNC_AGE_MS);
                else store.sync();
            } catch (Exception failure) {
                // Store exposes the user-facing result via status().
            }
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing()) return;
                syncing = false;
                renderHome();
                if (syncAgain) {
                    syncAgain = false;
                    requestSync(false);
                }
            });
        });
    }

    private boolean online() {
        if (connections == null) return true;
        try {
            NetworkCapabilities caps = connections.getNetworkCapabilities(connections.getActiveNetwork());
            return caps != null && SyncJob.reachable(this);
        } catch (SecurityException noPermission) {
            return true;
        }
    }

    private void choosePhoto() {
        List<String> options = new ArrayList<>();
        options.add("Kamera öffnen");
        options.add("Bild auswählen");
        if (!editedPhoto.isEmpty()) options.add("Foto entfernen");
        secureDialog().setTitle("Foto zum Mittagessen")
                .setItems(options.toArray(new String[0]), (dialog, which) -> {
                    if (which == 0) takePhoto();
                    else if (which == 1) pickPhoto();
                    else {
                        editedPhoto = "";
                        refreshEditorPhoto();
                        editorMessage.setText("");
                    }
                }).show();
    }

    private void pickPhoto() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.setType("image/*");
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        try {
            startActivityForResult(picker, PICK_PHOTO);
        } catch (ActivityNotFoundException unavailable) {
            tell("Auf diesem Gerät ist keine Bildauswahl verfügbar.");
        }
    }

    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants) {
        super.onRequestPermissionsResult(code,permissions,grants);
        if (code==702) {
            if (grants.length>0 && grants[0]==0) takePhoto();
            else tell("Bitte erlaube den Kamerazugriff oder wähle ein vorhandenes Foto.");
        }
    }

    private void takePhoto() {
        if (checkSelfPermission(android.Manifest.permission.CAMERA)!=0) {
            requestPermissions(new String[]{android.Manifest.permission.CAMERA},702);
            return;
        }
        captureName = Photo.captureName();
        try {
            startActivityForResult(Photo.cameraIntent(this, captureName), TAKE_PHOTO);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            Photo.clearCapture(this, captureName);
            captureName = null;
            tell("Auf diesem Gerät ist keine Kamera-App verfügbar.");
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_PHOTO && requestCode != TAKE_PHOTO) return;
        final String capture = requestCode == TAKE_PHOTO ? captureName : null;
        captureName = null;
        if (resultCode != RESULT_OK || editorDialog == null) {
            Photo.clearCapture(this, capture);
            return;
        }
        loadingPhoto = true;
        int revision = editorRevision;
        editorSave.setEnabled(false);
        editorMessage.setText("Foto wird vorbereitet …");
        photoWorker.execute(() -> {
            String result = null;
            try {
                result = requestCode == TAKE_PHOTO ? Photo.fromCamera(this, capture, data)
                        : Photo.fromDocument(this, data == null ? null : data.getData());
            } catch (Exception failure) {
                // A failed import keeps the previous photo.
            } finally {
                Photo.clearCapture(this, capture);
            }
            final String image = result;
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing() || editorDialog == null || revision != editorRevision) return;
                loadingPhoto = false;
                editorSave.setEnabled(true);
                if (image == null) {
                    editorMessage.setText("Das Foto konnte nicht geladen werden.");
                } else {
                    editedPhoto = image;
                    editorMessage.setText("");
                    refreshEditorPhoto();
                }
            });
        });
    }

    private EditText field(String label, String hint, String value, int lines, LinearLayout parent) {
        TextView caption = text(label, 15, INK, true);
        add(parent, caption, 13);
        EditText input = new EditText(this);
        input.setId(View.generateViewId());
        caption.setLabelFor(input.getId());
        input.setTextColor(INK);
        input.setTextSize(16);
        input.setHintTextColor(MUTED);
        input.setText(value);
        input.setHint(hint);
        input.setSingleLine(lines == 1);
        input.setMinLines(lines);
        input.setGravity(Gravity.TOP | Gravity.START);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
                | (lines > 1 ? InputType.TYPE_TEXT_FLAG_MULTI_LINE : 0));
        input.setPadding(dp(11), dp(9), dp(11), dp(9));
        input.setBackground(shape(PAPER, 10, LINE));
        input.setFilters(new InputFilter[] { new InputFilter.LengthFilter(2000) });
        add(parent, input, 5);
        return input;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextColor(color);
        view.setTextSize(size);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    private Button button(String label, boolean primary, View.OnClickListener action) {
        return ui.button(label,primary,action);
    }

    private GradientDrawable shape(int color, int radius, int stroke) {
        GradientDrawable background = new GradientDrawable();
        background.setColor(color);
        background.setCornerRadius(dp(radius));
        if (stroke != Color.TRANSPARENT) background.setStroke(dp(1), stroke);
        return background;
    }

    private RippleDrawable clickable(int color, int radius, int stroke) {
        return new RippleDrawable(ColorStateList.valueOf(Color.argb(45, 70, 127, 100)),
                shape(color, radius, stroke), shape(Color.WHITE, radius, Color.TRANSPARENT));
    }

    private LinearLayout vertical() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private LinearLayout horizontal() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.HORIZONTAL);
        return layout;
    }

    private void add(LinearLayout layout, View view, int topDp) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(topDp);
        layout.addView(view, params);
    }

    private void tell(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

}
