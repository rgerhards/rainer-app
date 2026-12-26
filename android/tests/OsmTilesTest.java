package net.gerhards.rainer.lunch;

import java.io.File;
import java.io.RandomAccessFile;
import java.nio.file.Files;

/** Run on the JVM with android.jar on the classpath. No network or tile data. */
public final class OsmTilesTest {
    public static void main(String[] args) throws Exception {
        File dir=Files.createTempDirectory("tile-cap-").toFile();
        try {
            for (int i=0;i<32;i++) {
                File file=new File(dir,Integer.toString(i));
                try (RandomAccessFile out=new RandomAccessFile(file,"rw")) {
                    out.setLength(512*1024);
                }
                if (!file.setLastModified(10000L*(i+1))) throw new AssertionError();
            }
            File recent=new File(dir,"0");
            if (!recent.setLastModified(System.currentTimeMillis())) throw new AssertionError();
            File next=new File(dir,"next");
            OsmTiles.save(next,new byte[1024],1,"tag",1);
            if (!recent.exists() || !next.exists() || new File(dir,"1").exists()) throw new AssertionError();
            long size=0;
            for (File file:dir.listFiles()) size+=file.length();
            if (size>16L*1024*1024 || size<15L*1024*1024) throw new AssertionError(size);
            System.out.println("PASS 16 MiB LRU");
        } finally {
            for (File file:dir.listFiles()) Files.delete(file.toPath());
            Files.delete(dir.toPath());
        }
    }
}
