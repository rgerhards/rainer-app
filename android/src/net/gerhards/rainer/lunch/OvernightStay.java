package net.gerhards.rainer.lunch;

import java.time.*;

final class OvernightStay {
    private static final ZoneId ZONE=ZoneId.of("Europe/Berlin");

    static String due(String id,long start,long now,String previous) {
        LocalDate day=Instant.ofEpochMilli(now).atZone(ZONE).toLocalDate();
        long midnight=day.atStartOfDay(ZONE).toInstant().toEpochMilli();
        if (start>=midnight || now<=midnight) return null;
        String receipt=id+"/"+day;
        return receipt.equals(previous)?null:receipt;
    }
}
