package net.gerhards.rainer.lunch;

import java.time.Instant;

public class OvernightStayTest {
    public static void main(String[] args) {
        for (String date:new String[]{"2026-03-29T22:00:00Z","2026-10-25T23:00:00Z","2026-12-25T23:00:00Z"}) {
            long midnight=Instant.parse(date).toEpochMilli();
            long start=midnight-60000;
            assert OvernightStay.due("a",start,midnight-1,"")==null;
            assert OvernightStay.due("a",midnight,midnight+1,"")==null;
            String receipt=OvernightStay.due("a",start,midnight+1,"");
            assert receipt!=null;
            assert OvernightStay.due("a",start,midnight+3600000,receipt)==null;
            assert OvernightStay.due("a",start,midnight+90000000,receipt)!=null;
            assert OvernightStay.due("b",start,midnight+1,receipt)!=null;
        }
    }
}
