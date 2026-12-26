package net.gerhards.rainer.lunch;

import java.util.Random;
import org.json.*;

/** One encrypted file per downloaded journey, plus a small encrypted index. */
final class DriveLibrary {
    private final Store store;
    final JSONArray rows;
    String selected;
    private final JSONObject index;

    DriveLibrary(Store store) throws Exception {
        this.store=store;
        index=store.cache("drives");
        if (!index.has("rows")) {
            index.put("rows",new JSONArray());
            JSONObject legacy=store.cache("drive");
            if(legacy.has("route")) {
                index.getJSONArray("rows").put(entry(legacy,"drive"));
                index.put("selected","drive");
                store.cache("drives",index);
            }
        }
        rows=index.getJSONArray("rows");
        selected=index.optString("selected");
    }

    private JSONObject entry(JSONObject plan,String id) throws JSONException {
        return new JSONObject().put("id",id).put("name",plan.getString("name"))
            .put("created",plan.getString("created_at")).put("distance",plan.getDouble("distance_m"))
            .put("count",plan.optJSONArray("alternatives")==null?0:plan.getJSONArray("alternatives").length());
    }

    private int find(String id) throws JSONException {
        for(int i=0;i<rows.length();i++) if(rows.getJSONObject(i).getString("id").equals(id)) return i;
        throw new JSONException("Fahrt nicht gefunden");
    }

    JSONObject current() throws Exception {
        if(selected.isEmpty()) return null;
        find(selected);
        JSONObject data=store.cache(selected);
        if(!data.has("route")) throw new JSONException("Fahrt fehlt");
        return data;
    }

    void select(String id) throws Exception {
        if(!id.isEmpty()) find(id);
        index.put("selected",id);
        store.cache("drives",index);
        selected=id;
    }

    void save(JSONObject plan) throws Exception {
        StringBuilder key=new StringBuilder("road");
        Random random=new Random();
        for(int i=0;i<16;i++) key.append((char)('a'+random.nextInt(26)));
        String id=key.toString();
        JSONObject row=entry(plan,id);
        int target=rows.length();
        String old=null;
        for(int i=0;i<rows.length();i++) {
            JSONObject prior=rows.getJSONObject(i);
            if(prior.getString("created").equals(row.getString("created"))) {
                target=i;
                old=prior.getString("id");
                if(prior.has("alias")) row.put("alias",prior.getString("alias"));
                break;
            }
        }
        store.cache(id,plan);
        try {
            rows.put(target,row);
            select(id);
        } catch(Exception failure) {
            store.cache(id,null);
            throw failure;
        }
        if(old!=null) store.cache(old,null);
    }

    void rename(String id,String alias) throws Exception {
        rows.getJSONObject(find(id)).put("alias",alias.trim().isEmpty()?null:alias.trim());
        store.cache("drives",index);
    }

    void remove(String id) throws Exception {
        rows.remove(find(id));
        select(!selected.equals(id)?selected:rows.length()==0?"":rows.getJSONObject(0).getString("id"));
        store.cache(id,null);
    }

    String label() throws JSONException {
        JSONObject row=rows.getJSONObject(find(selected));
        return row.optString("alias",row.getString("name"));
    }
}
