package net.gerhards.rainer.lunch;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Locale;

final class WeightValue {
    static final int DEFAULT_TARE_GRAMS = 100;
    static final int MAX_TARE_GRAMS = 9999;
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy, HH:mm", Locale.GERMANY)
            .withZone(ZoneId.of("Europe/Berlin"));

    private WeightValue() {}

    static BigDecimal parse(String text) {
        String input = text.trim().replace(',', '.');
        if (!input.matches("[0-9]{1,3}(\\.[0-9]{1,3})?")) return null;
        BigDecimal value = new BigDecimal(input);
        return value.signum() > 0 ? value : null;
    }

    static String display(BigDecimal value) {
        return value.stripTrailingZeros().toPlainString().replace('.', ',');
    }

    static BigDecimal net(BigDecimal raw, int grams) {
        return raw.subtract(BigDecimal.valueOf(grams, 3));
    }

    static int tare(String value) {
        if (!value.matches("[0-9]{1,4}")) return -1;
        return Integer.parseInt(value);
    }

    static Instant time(String value) {
        try { return OffsetDateTime.parse(value).toInstant(); }
        catch (DateTimeParseException invalid) { return null; }
    }

    static String date(Instant value) {
        return DATE.format(value);
    }
}
