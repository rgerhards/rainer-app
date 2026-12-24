package net.gerhards.rainer.lunch;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import java.io.*;
import java.net.URL;
import java.util.*;
import javax.net.ssl.HttpsURLConnection;

/** One interactive viewport. Never prefetch or use the authenticated app transport. */
final class OsmTiles {
    private static final long LIMIT=16L*1024*1024, WEEK=604800000L;
    private static final int MAX_TILE=512*1024;
    private static long retryAt;

    // https://operations.osmfoundation.org/policies/tiles/
    private static long expires(HttpsURLConnection http,long now) {
        String control=http.getHeaderField("Cache-Control");
        Long ttl=null;
        if (control!=null) for (String part:control.toLowerCase(Locale.ROOT).split(",")) {
            String directive=part.trim();
            if (directive.equals("no-store")) return -1;
            if (directive.equals("no-cache")) return now;
            if (directive.startsWith("max-age=")) {
                try { ttl=Long.valueOf(directive.substring(8).replace("\"","")); }
                catch (NumberFormatException ignored) { /* use Expires */ }
            }
        }
        if (ttl!=null) return now+1000L*Math.max(0,ttl-http.getHeaderFieldInt("Age",0));
        long until=http.getExpiration();
        return until>0?until:now+WEEK;
    }

    private static Bitmap decode(byte[] data) throws IOException {
        BitmapFactory.Options options=new BitmapFactory.Options();
        options.inJustDecodeBounds=true;
        BitmapFactory.decodeByteArray(data,0,data.length,options);
        if (options.outWidth!=256 || options.outHeight!=256) throw new IOException("Kartenformat");
        Bitmap image=BitmapFactory.decodeByteArray(data,0,data.length);
        if (image==null) throw new IOException("Kartendaten");
        return image;
    }

    static void save(File file,byte[] bytes,long expiry,String tag,long modified) throws IOException {
        File dir=file.getParentFile();
        if (!dir.isDirectory() && !dir.mkdirs()) return;
        ByteArrayOutputStream buf=new ByteArrayOutputStream();
        try (DataOutputStream out=new DataOutputStream(buf)) {
            out.writeLong(expiry);
            out.writeUTF(tag==null?"":tag);
            out.writeLong(modified);
            out.write(bytes);
        }
        File[] files=dir.listFiles();
        if (files==null) return;
        Arrays.sort(files,Comparator.comparingLong(File::lastModified));
        long total=buf.size();
        for (File f:files) if (!f.equals(file)) total+=f.length();
        for (File f:files) {
            if (total<=LIMIT) break;
            long length=f.length();
            if (!f.equals(file) && f.delete()) total-=length;
        }
        if (total>LIMIT) return;
        try (FileOutputStream stream=new FileOutputStream(file)) { buf.writeTo(stream); }
    }

    static synchronized Bitmap get(File cache,String tile) throws IOException {
        File file=new File(new File(cache,"osm"),tile.replace('/','-'));
        long now=System.currentTimeMillis();
        byte[] bytes=null;
        String tag="";
        long modified=0;
        if (file.isFile() && file.length()<=MAX_TILE+65536) {
            try (DataInputStream in=new DataInputStream(new BufferedInputStream(new FileInputStream(file)))) {
                long expiry=in.readLong();
                tag=in.readUTF();
                modified=in.readLong();
                bytes=new byte[in.available()];
                in.readFully(bytes);
                if (expiry>now) {
                    Bitmap hit=decode(bytes);
                    file.setLastModified(now);
                    return hit;
                }
            } catch (IOException damaged) {
                bytes=null;
                file.delete();
            }
        }
        if (now<retryAt || Thread.currentThread().isInterrupted()) return null;
        HttpsURLConnection http=(HttpsURLConnection)new URL("https://tile.openstreetmap.org/"+tile+".png").openConnection();
        try {
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(3500);
            http.setReadTimeout(5000);
            http.setRequestProperty("User-Agent","RainerAndroid/0.5.1 (net.gerhards.rainer.lunch)");
            if (bytes!=null && !tag.isEmpty()) http.setRequestProperty("If-None-Match",tag);
            if (bytes!=null && modified>0) http.setIfModifiedSince(modified);
            int code=http.getResponseCode();
            if (code==200) {
                ByteArrayOutputStream buffer=new ByteArrayOutputStream();
                try (InputStream stream=http.getInputStream()) {
                    byte[] block=new byte[8192];
                    for (int n;(n=stream.read(block))!=-1;) {
                        if (buffer.size()+n>MAX_TILE) throw new IOException("Kartendaten zu groß");
                        buffer.write(block,0,n);
                    }
                }
                bytes=buffer.toByteArray();
                tag=http.getHeaderField("ETag");
                modified=http.getLastModified();
            } else if (code!=304 || bytes==null) {
                if (code==429 || code==403 || code==503)
                    retryAt=now+1000L*Math.max(300,http.getHeaderFieldInt("Retry-After",300));
                return null;
            }
            Bitmap image=decode(bytes);
            long expiry=expires(http,now);
            if (expiry<0) file.delete();
            else save(file,bytes,expiry,tag,modified);
            return image;
        } finally { http.disconnect(); }
    }
}
