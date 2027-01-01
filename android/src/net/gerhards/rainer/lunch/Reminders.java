package net.gerhards.rainer.lunch;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.service.notification.StatusBarNotification;
import android.util.Log;
import org.json.JSONArray;
import org.json.JSONObject;

final class Reminders {
    static final String UPDATED = "net.gerhards.rainer.lunch.REMINDERS_UPDATED";
    static final String NOTIFICATIONS_BLOCKED = "Android blockiert Benachrichtigungen für Aufgaben und Hinweise.";
    private static final String ALARM = "net.gerhards.rainer.lunch.REMINDERS_ALARM";
    private static final String ACTION = "net.gerhards.rainer.lunch.REMINDER_ACTION";
    private static final String CACHE = "reminders";
    private static final String CHANNEL = "reminders";
    private static final String TAG = "reminder:";
    private static final String ENABLED = "reminder_notifications";
    private static final String LAST_SYNC = "last_sync";
    private static final String SYNC_FAILED = "sync_failed";
    private static final String ARCHIVE_SUPPORTED = "archive_supported";
    private static final int NOTICE = 1;

    interface Request { JSONObject send(JSONObject body) throws Exception; }

    static void sync(Context context, Store store, Request request) throws Exception {
        JSONObject response = request.send(null);
        // Store serializes syncs. Never hold the reminder lock during network I/O.
        while (true) {
            JSONObject action = pending(snapshot(store)).optJSONObject(0);
            boolean conflict = false;
            if (action != null) {
                if (!alreadyArchived(response.getJSONArray("items"),action)) {
                    if (canSend(response,action)) {
                        response = request.send(action);
                        conflict = !response.optBoolean("applied",true)
                                && !alreadyArchived(response.getJSONArray("items"),action);
                    } else {
                        conflict = true;
                    }
                }
            }
            JSONArray items = response.getJSONArray("items");
            JSONArray tasks = response.has("tasks") ? response.getJSONArray("tasks") : null;
            if (tasks != null) validateTasks(tasks);
            validate(items);
            synchronized (Reminders.class) {
                if (!store.module("tasks")) return;
                JSONObject state = store.cache(CACHE);
                JSONArray waiting = pending(state);
                if (action != null) waiting.remove(0);
                if (conflict) state.put("conflicts",state.optInt("conflicts")+1);
                JSONObject delivered = delivered(state);
                JSONObject retained = new JSONObject();
                for (int i = 0; i < items.length(); i++) {
                    JSONObject item = items.getJSONObject(i);
                    String id = item.getString("id");
                    if (item.getString("version").equals(delivered.optString(id))) {
                        retained.put(id,delivered.get(id));
                    }
                }
                if (action == null) {
                    state.put(LAST_SYNC,now());
                    state.remove(SYNC_FAILED);
                }
                store.cache(CACHE,state.put("tasks",tasks).put("items",items).put("pending",waiting)
                        .put("delivered",retained).put(ARCHIVE_SUPPORTED,archiveSupported(response)));
                refresh(context);
                changed(context);
            }
            if (action == null) break;
        }
    }

    static boolean canSend(JSONObject response, JSONObject action) throws Exception {
        return (!"archive".equals(action.optString("action")) || archiveSupported(response))
                && matches(response.getJSONArray("items"),action);
    }

    private static boolean matches(JSONArray items, JSONObject action) {
        for (int i=0; i<items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item != null && item.optLong("id")==action.optLong("id")
                    && item.optString("version").equals(action.optString("version"))) return true;
        }
        return false;
    }

    static boolean alreadyArchived(JSONArray items, JSONObject action) {
        String verb = action.optString("action");
        if (!"archive".equals(verb) && !"read".equals(verb)) return false;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item != null && item.optLong("id") == action.optLong("id") && archived(item)) return true;
        }
        return false;
    }

    static synchronized void acknowledgeConflicts(Store store) throws Exception {
        JSONObject state = snapshot(store);
        state.remove("conflicts");
        store.cache(CACHE,state);
    }

    private static void validateTasks(JSONArray tasks) throws Exception {
        for (int i = 0; i < tasks.length(); i++) {
            JSONObject task = tasks.getJSONObject(i);
            task.getLong("id");
            task.getString("title");
            if (!task.isNull("reminder_id")) task.getLong("reminder_id");
            for (String key : new String[]{"due","revisit"}) {
                if (!task.isNull(key)) java.time.LocalDate.parse(task.getString(key));
                if (!task.isNull(key+"_time")) {
                    if (task.isNull(key)) throw new IllegalArgumentException("Datum fehlt");
                    java.time.LocalTime.parse(task.getString(key+"_time"));
                }
            }
        }
    }

    private static void validate(JSONArray items) throws Exception {
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            item.getLong("id");
            item.getString("version");
            item.getString("title");
            item.getLong("at");
            if (!item.has("expires") || !item.isNull("expires")) item.getLong("expires");
            item.getBoolean("task");
            item.getBoolean("read");
            if (archived(item)) item.getLong("archived_at");
        }
    }

    static synchronized JSONObject snapshot(Store store) { return store.cache(CACHE); }

    static synchronized void syncFailed(Context context, Store store) {
        if (!store.module("tasks")) return;
        try {
            JSONObject state = snapshot(store);
            if (state.optBoolean(SYNC_FAILED)) return;
            store.cache(CACHE,state.put(SYNC_FAILED,true));
            changed(context);
        } catch (Exception failure) {
            Log.w("RainerReminders","Abgleichstatus konnte nicht gespeichert werden ("
                    +failure.getClass().getSimpleName()+").");
        }
    }

    static long lastSync(JSONObject state) { return state.optLong(LAST_SYNC); }

    static ReminderSyncStatus.State syncStatus(JSONObject state) {
        return ReminderSyncStatus.state(now(),state.optJSONArray("items") != null,lastSync(state),
                state.optBoolean(SYNC_FAILED));
    }

    static JSONArray items(JSONObject state) {
        JSONArray items = state.optJSONArray("items");
        return items == null ? new JSONArray() : items;
    }

    private static JSONArray pending(JSONObject state) {
        JSONArray actions = state.optJSONArray("pending");
        return actions == null ? new JSONArray() : actions;
    }

    private static JSONObject delivered(JSONObject state) {
        JSONObject versions = state.optJSONObject("delivered");
        return versions == null ? new JSONObject() : versions;
    }

    static String pendingAction(JSONObject state, JSONObject item) {
        JSONArray actions = pending(state);
        for (int i = actions.length() - 1; i >= 0; i--) {
            JSONObject action = actions.optJSONObject(i);
            if (item.optLong("id") == action.optLong("id")
                    && item.optString("version").equals(action.optString("version"))) {
                return action.optString("action");
            }
        }
        return "";
    }

    static long now() { return System.currentTimeMillis() / 1000; }

    static boolean expired(JSONObject item, long now) {
        return !item.isNull("expires") && item.optLong("expires") <= now;
    }

    static boolean archiveSupported(JSONObject state) {
        return state.optBoolean(ARCHIVE_SUPPORTED);
    }

    static boolean archived(JSONObject item) { return !item.isNull("archived_at"); }

    static boolean readLocally(JSONObject state, JSONObject item) {
        return item.optBoolean("read") || "read".equals(pendingAction(state,item));
    }

    static boolean canArchive(JSONObject state, JSONObject item, long now) {
        String pending = pendingAction(state,item);
        return archiveSupported(state) && !item.optBoolean("task") && !archived(item)
                && item.optLong("at") <= now && !expired(item,now)
                && (pending.isEmpty() || "read".equals(pending));
    }

    static synchronized boolean queue(Context context, long id, String version, String action) throws Exception {
        Store store = new Store(context);
        JSONObject state = store.cache(CACHE);
        JSONArray items = items(state);
        long now = now();
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            if (item.getLong("id") != id || !item.getString("version").equals(version)) continue;
            if (!canQueue(state,item,action,now)) return false;
            JSONArray waiting = pending(state);
            // A read already in flight must keep its position until sync acknowledges it.
            waiting.put(action(item,action));
            savePending(context,store,state,waiting);
            return true;
        }
        return false;
    }

    static boolean canQueue(JSONObject state, JSONObject item, String action, long now) {
        if ("archive".equals(action)) return canArchive(state,item,now);
        if (archived(item) || expired(item,now) || !pendingAction(state,item).isEmpty()) return false;
        if (item.optBoolean("task")) return "done".equals(action) || "tomorrow".equals(action);
        return "read".equals(action) && !item.optBoolean("read");
    }

    static synchronized int queueReadArchive(Context context) throws Exception {
        Store store = new Store(context);
        JSONObject state = store.cache(CACHE);
        int count = queueReadArchive(state,now());
        if (count > 0) savePending(context,store,state,pending(state));
        return count;
    }

    static int queueReadArchive(JSONObject state, long now) throws Exception {
        JSONArray waiting = pending(state);
        JSONArray rows = items(state);
        int count = 0;
        for (int i = 0; i < rows.length(); i++) {
            JSONObject item = rows.getJSONObject(i);
            if (readLocally(state,item) && canArchive(state,item,now)) {
                waiting.put(action(item,"archive"));
                count++;
            }
        }
        if (count > 0) state.put("pending",waiting);
        return count;
    }

    private static JSONObject action(JSONObject item, String verb) throws Exception {
        return new JSONObject().put("id",item.getLong("id"))
                .put("version",item.getString("version")).put("action",verb);
    }

    private static void savePending(Context context, Store store, JSONObject state, JSONArray waiting) throws Exception {
        store.cache(CACHE,state.put("pending",waiting));
        refresh(context);
        changed(context);
        SyncJob.requestNow(context);
    }

    private static void changed(Context context) {
        context.sendBroadcast(new Intent(UPDATED).setPackage(context.getPackageName()));
    }

    static boolean enabled(Context context) {
        return Diary.prefs(context).getBoolean(ENABLED,true);
    }

    static void enable(Context context, boolean enabled) {
        Diary.prefs(context).edit().putBoolean(ENABLED,enabled).apply();
        refresh(context);
    }

    static boolean systemAllows(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        return manager.areNotificationsEnabled() && !channelBlocked(manager);
    }

    private static boolean channelBlocked(NotificationManager manager) {
        NotificationChannel channel = manager.getNotificationChannel(CHANNEL);
        return channel != null && channel.getImportance() == NotificationManager.IMPORTANCE_NONE;
    }

    static Intent notificationSettings(Context context) {
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        boolean channelSettings = manager.areNotificationsEnabled() && channelBlocked(manager);
        Intent settings = new Intent(channelSettings
                ? android.provider.Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS
                : android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS);
        settings.putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,context.getPackageName());
        if (channelSettings) settings.putExtra(android.provider.Settings.EXTRA_CHANNEL_ID,CHANNEL);
        return settings;
    }

    private static PendingIntent alarm(Context context) {
        Intent intent = new Intent(context,Receiver.class).setAction(ALARM);
        return PendingIntent.getBroadcast(context,0,intent,PendingIntent.FLAG_IMMUTABLE);
    }

    static synchronized void revoke(Context context) {
        refresh(context);
        changed(context);
    }

    static synchronized void refresh(Context context) {
        try {
            updateNotifications(context);
        } catch (Exception failure) {
            Log.w("RainerReminders","Lokale Hinweise konnten nicht aktualisiert werden ("
                    +failure.getClass().getSimpleName()+").");
        }
    }

    private static void updateNotifications(Context context) throws Exception {
        Store store = new Store(context);
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        AlarmManager alarms = context.getSystemService(AlarmManager.class);
        boolean permitted = enabled(context) && store.module("tasks") && systemAllows(context);
        JSONObject state = permitted ? store.cache(CACHE) : new JSONObject();
        JSONObject versions = delivered(state);
        JSONArray items = items(state);
        long now = now();
        long next = Long.MAX_VALUE;
        boolean dirty = false;
        java.util.Set<String> visible = new java.util.HashSet<>();
        if (permitted) {
            NotificationChannel channel = new NotificationChannel(CHANNEL,"Aufgaben & Hinweise",
                    NotificationManager.IMPORTANCE_DEFAULT);
            channel.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
            manager.createNotificationChannel(channel);
        }
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            if (archived(item) || expired(item,now) || item.getBoolean("read")
                    || !pendingAction(state,item).isEmpty()) continue;
            long at = item.getLong("at");
            if (at > now) {
                if (item.isNull("expires") || item.getLong("expires") > at) next = Math.min(next,at);
                continue;
            }
            String id = item.getString("id");
            String version = item.getString("version");
            String tag = TAG + id;
            visible.add(tag);
            if (!item.isNull("expires")) next = Math.min(next,item.getLong("expires"));
            if (version.equals(versions.optString(id))) continue;
            manager.notify(tag,NOTICE,notification(context,item,now));
            versions.put(id,version);
            dirty = true;
        }
        for (StatusBarNotification active : manager.getActiveNotifications()) {
            String tag = active.getTag();
            if (tag != null && tag.startsWith(TAG) && !visible.contains(tag)) manager.cancel(tag,NOTICE);
        }
        if (next != Long.MAX_VALUE) {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next * 1000,alarm(context));
        } else alarms.cancel(alarm(context));
        if (dirty) store.cache(CACHE,state.put("delivered",versions));
    }

    private static Notification notification(Context context, JSONObject item, long now) throws Exception {
        PendingIntent open = PendingIntent.getActivity(context,0,
                new Intent(context,RemindersActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK
                        | Intent.FLAG_ACTIVITY_CLEAR_TOP),PendingIntent.FLAG_IMMUTABLE);
        String kind = item.getBoolean("task") ? "Aufgabe" : "Hinweis";
        Notification publicVersion = new Notification.Builder(context,CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(context.getApplicationInfo().loadLabel(context.getPackageManager()))
                .setContentText("Neuer Hinweis")
                .build();
        Notification.Builder builder = new Notification.Builder(context,CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(item.getString("title"))
                .setSubText(kind)
                .setContentIntent(open)
                .setWhen(item.getLong("at") * 1000)
                .setOnlyAlertOnce(true)
                .setAutoCancel(true)
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setPublicVersion(publicVersion);
        if (!item.isNull("expires")) builder.setTimeoutAfter((item.getLong("expires")-now)*1000);
        if (item.getBoolean("task")) {
            builder.addAction(action(context,item,"done","Erledigt"));
            builder.addAction(action(context,item,"tomorrow","Morgen"));
        } else builder.addAction(action(context,item,"read","Gelesen"));
        return builder.build();
    }

    private static Notification.Action action(Context context, JSONObject item, String action, String label)
            throws Exception {
        Uri key = new Uri.Builder().scheme("rainer-reminder").authority("action")
                .appendPath(new Store(context).notificationScope())
                .appendPath(item.getString("id")).appendPath(item.getString("version")).appendPath(action).build();
        Intent intent = new Intent(context,Receiver.class).setAction(ACTION).setData(key);
        PendingIntent pending = PendingIntent.getBroadcast(context,0,intent,PendingIntent.FLAG_IMMUTABLE);
        Notification.Action.Builder builder = new Notification.Action.Builder((android.graphics.drawable.Icon)null,label,pending);
        if (Build.VERSION.SDK_INT >= 31) builder.setAuthenticationRequired(true);
        return builder.build();
    }

    public static final class Receiver extends BroadcastReceiver {
        @Override public void onReceive(Context context, Intent intent) {
            if (!ACTION.equals(intent.getAction())) {
                refresh(context);
                return;
            }
            Uri uri = intent.getData();
            if (uri == null) return;
            java.util.List<String> parts = uri.getPathSegments();
            if (parts.size() != 4 || !parts.get(0).equals(new Store(context).notificationScope())) return;
            try {
                queue(context,Long.parseLong(parts.get(1)),parts.get(2),parts.get(3));
            } catch (Exception failure) {
                android.widget.Toast.makeText(context,"Änderung konnte nicht gespeichert werden.",
                        android.widget.Toast.LENGTH_LONG).show();
            }
        }
    }
}
