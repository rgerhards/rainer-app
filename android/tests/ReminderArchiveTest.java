package net.gerhards.rainer.lunch;

import org.json.JSONArray;
import org.json.JSONObject;

/** Run with assertions enabled and a JVM implementation of org.json on the classpath. */
public final class ReminderArchiveTest {
    public static void main(String[] args) throws Exception {
        long now = 1000;
        JSONObject read = note(1,true);
        JSONObject unread = note(2,false);
        JSONObject task = note(3,true).put("task",true);
        JSONObject future = note(4,true).put("at",now + 1);
        JSONObject expired = note(5,true).put("expires",now);
        JSONObject archived = note(6,true).put("archived_at",now - 3);
        JSONObject unseen = note(7,false);
        JSONObject pendingRead = new JSONObject().put("id",2).put("version","v1").put("action","read");
        JSONArray pending = new JSONArray().put(pendingRead);
        JSONObject state = new JSONObject().put("archive_supported",true).put("pending",pending)
                .put("items",new JSONArray().put(read).put(unread).put(task).put(future).put(expired)
                        .put(archived).put(unseen));

        assert Reminders.canQueue(state,unread,"archive",now);
        assert Reminders.readLocally(state,unread);
        assert Reminders.queueReadArchive(state,now) == 2;
        // Sync may already be sending the first action. Appending the archive leaves it in place.
        assert pending.length() == 3;
        assert pending.getJSONObject(0) == pendingRead;
        assert pending.getJSONObject(2).getLong("id") == unread.getLong("id");
        assert "archive".equals(Reminders.pendingAction(state,unread));
        assert Reminders.pendingAction(state,unseen).isEmpty();
        assert "archive".equals(Reminders.pendingAction(state,read));
        assert Reminders.queueReadArchive(state,now) == 0;
        pending.remove(0);
        assert "archive".equals(Reminders.pendingAction(state,unread));
        assert Reminders.canArchive(new JSONObject().put("archive_supported",true),unread,now);
        assert !Reminders.canArchive(new JSONObject(),read,now);

        JSONObject action = pending.getJSONObject(0);
        assert Reminders.canSend(state,action);
        assert !Reminders.canSend(new JSONObject().put("items",new JSONArray().put(read)),action);
        assert !Reminders.canSend(new JSONObject().put("archive_supported",true)
                .put("items",new JSONArray().put(note(1,true).put("version","v2"))),action);

        // A web archive already fulfills the queued Android action, even with a newer version.
        JSONObject webArchive = note(1,true).put("version","v2").put("archived_at",now);
        JSONArray fromServer = new JSONArray().put(webArchive);
        assert Reminders.alreadyArchived(fromServer,action);
        assert Reminders.alreadyArchived(fromServer,new JSONObject(action.toString()).put("action","read"));
        assert !Reminders.alreadyArchived(new JSONArray().put(archived),action);
        assert Reminders.expired(archived.put("expires",now),now);
    }

    private static JSONObject note(long id, boolean read) throws Exception {
        return new JSONObject().put("id",id).put("version","v1").put("at",500)
                .put("task",false).put("read",read).put("expires",JSONObject.NULL);
    }
}
