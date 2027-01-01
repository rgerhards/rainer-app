package net.gerhards.rainer.lunch;

import java.time.Instant;

public class WeightValueTest {
    public static void main(String[] args) {
        assert WeightValue.parse(" 82,415 ").toPlainString().equals("82.415");
        assert WeightValue.display(WeightValue.parse("82.400")).equals("82,4");
        assert WeightValue.parse("0,001") != null;
        assert WeightValue.parse("999.999") != null;
        for (String invalid : new String[]{"", "0", "0.000", "1000", "82.0001", "82,", "82 kg", "1e2", "null"}) {
            assert WeightValue.parse(invalid) == null : invalid;
        }
        assert WeightValue.time("2026-03-29T03:30:00+02:00").equals(Instant.parse("2026-03-29T01:30:00Z"));
        assert WeightValue.date(Instant.parse("2026-03-29T01:30:00Z")).equals("29.03.2026, 03:30");
        assert WeightValue.time("2026-03-29T03:30:00") == null;
    }
}
