package net.gerhards.rainer.lunch;

import android.content.Context;
import android.util.AtomicFile;
import java.io.File;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class VoiceRecording {
    static final int MAX_BYTES = 2 * 1024 * 1024;
    static final int MAX_MILLIS = 20_000;
    private static final String DIRECTORY = "task-voice";
    private static final Pattern NAME = Pattern.compile(
            "^([0-9]{1,15})-([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})[.]enc(?:[.](new|bak))?$");

    final long recordedAt;
    final UUID id;

    VoiceRecording(long recordedAt, UUID id) {
        this.recordedAt = recordedAt;
        this.id = id;
    }

    private static File directory(Context context) {
        return new File(context.getNoBackupFilesDir(), DIRECTORY);
    }

    String filename() { return recordedAt + "-" + id + ".enc"; }

    AtomicFile file(Context context) {
        return new AtomicFile(new File(directory(context), filename()));
    }

    static List<VoiceRecording> pending(Context context) {
        List<VoiceRecording> recordings = new ArrayList<>();
        File[] entries = directory(context).listFiles();
        if (entries == null) return recordings;
        for (File entry : entries) {
            Matcher match = NAME.matcher(entry.getName());
            if (!match.matches()) continue;
            if ("new".equals(match.group(3))) entry.delete();
            if (match.group(3) == null) {
                recordings.add(new VoiceRecording(Long.parseLong(match.group(1)), UUID.fromString(match.group(2))));
            }
        }
        recordings.sort(Comparator.comparingLong((VoiceRecording item) -> item.recordedAt).reversed());
        return recordings;
    }

    static void clear(Context context) {
        File[] entries = directory(context).listFiles();
        if (entries == null) return;
        for (File entry : entries) {
            if (NAME.matcher(entry.getName()).matches()) entry.delete();
        }
    }

    static void cleanInterruptedStart(Context context) {
        File[] entries = context.getCacheDir().listFiles();
        if (entries == null) return;
        for (File entry : entries) {
            if (entry.getName().matches("task-voice-[0-9]+[.]tmp")) entry.delete();
        }
    }
}
