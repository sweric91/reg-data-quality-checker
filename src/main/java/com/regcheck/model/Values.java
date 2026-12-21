package com.regcheck.model;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.format.ResolverStyle;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Low-level parsing helpers shared by the validator and the rules.
 *
 * <p>Values loaded from CSV are always {@link String} (or {@code null} for a
 * missing cell); values loaded from JSON are {@code String}, {@link Long},
 * {@link BigInteger}, {@link BigDecimal}, {@link Boolean} or {@code null}.
 */
public final class Values {

    /** Strict ISO calendar date formatter (uuuu-MM-dd, SMART off). */
    private static final DateTimeFormatter ISO_DATE =
            DateTimeFormatter.ofPattern("uuuu-MM-dd").withResolverStyle(ResolverStyle.STRICT);

    private static final Pattern DATE_PATTERN = Pattern.compile("^[0-9]{4}-[0-9]{2}-[0-9]{2}$");
    private static final Pattern INT_PATTERN = Pattern.compile("^[+-]?[0-9]+$");
    private static final Pattern NON_FINITE_WORD =
            Pattern.compile("^[+-]?(?i:nan|snan|inf|infinity)$");

    private Values() {
    }

    /** True when the value is null or a string containing only whitespace. */
    public static boolean isBlank(Object value) {
        if (value == null) {
            return true;
        }
        return value instanceof String s && s.strip().isEmpty();
    }

    /** Trimmed string view of a non-null value, or {@code null} for null input. */
    public static String cleanStr(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof String s) {
            return s.strip();
        }
        return pyStr(value);
    }

    /** Text form used in findings: {@code <missing>} for null, trimmed for strings. */
    public static String asText(Object value) {
        if (value == null) {
            return "<missing>";
        }
        if (value instanceof String s) {
            return s.strip();
        }
        return pyStr(value);
    }

    /** Python-like {@code str(value)} for the JSON value model. */
    public static String pyStr(Object value) {
        if (value == null) {
            return "None";
        }
        if (value instanceof String s) {
            return s;
        }
        if (value instanceof Boolean b) {
            return b ? "True" : "False";
        }
        if (value instanceof BigDecimal d) {
            return d.toPlainString();
        }
        if (value instanceof Double d) {
            if (d.isNaN()) {
                return "nan";
            }
            if (d.isInfinite()) {
                return d > 0 ? "inf" : "-inf";
            }
            return BigDecimal.valueOf(d).toPlainString();
        }
        if (value instanceof Map<?, ?> || value instanceof java.util.List<?>) {
            return pyRepr(value);
        }
        return value.toString();
    }

    /** Python-like {@code repr(value)} for configuration error messages. */
    public static String pyRepr(Object value) {
        if (value == null) {
            return "None";
        }
        if (value instanceof String s) {
            StringBuilder sb = new StringBuilder("'");
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                switch (c) {
                    case '\\': sb.append("\\\\"); break;
                    case '\'': sb.append("\\'"); break;
                    case '\n': sb.append("\\n"); break;
                    case '\r': sb.append("\\r"); break;
                    case '\t': sb.append("\\t"); break;
                    default: sb.append(c);
                }
            }
            return sb.append('\'').toString();
        }
        if (value instanceof Boolean b) {
            return b ? "True" : "False";
        }
        if (value instanceof java.util.List<?> list) {
            StringBuilder sb = new StringBuilder("[");
            boolean first = true;
            for (Object item : list) {
                if (!first) {
                    sb.append(", ");
                }
                first = false;
                sb.append(pyRepr(item));
            }
            return sb.append(']').toString();
        }
        if (value instanceof Map<?, ?> map) {
            StringBuilder sb = new StringBuilder("{");
            boolean first = true;
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!first) {
                    sb.append(", ");
                }
                first = false;
                sb.append(pyRepr(String.valueOf(entry.getKey()))).append(": ")
                        .append(pyRepr(entry.getValue()));
            }
            return sb.append('}').toString();
        }
        return pyStr(value);
    }

    /**
     * Parse a strict ISO {@code YYYY-MM-DD} date; returns {@code null} when the value
     * is not a string or not a valid calendar date.
     */
    public static LocalDate parseDate(Object value) {
        if (!(value instanceof String s)) {
            return null;
        }
        String text = s.strip();
        if (!DATE_PATTERN.matcher(text).matches()) {
            return null;
        }
        try {
            return LocalDate.parse(text, ISO_DATE);
        } catch (DateTimeParseException ex) {
            return null;
        }
    }

    /**
     * Parse a finite decimal number; returns {@code null} when the value is not a
     * finite decimal (booleans, NaN/Infinity, malformed strings, collections).
     */
    public static BigDecimal parseDecimal(Object value) {
        if (value == null || value instanceof Boolean) {
            return null;
        }
        if (value instanceof BigDecimal d) {
            return d;
        }
        if (value instanceof Long || value instanceof Integer || value instanceof BigInteger) {
            return new BigDecimal(value.toString());
        }
        if (value instanceof Double d) {
            if (d.isNaN() || d.isInfinite()) {
                return null;
            }
            return BigDecimal.valueOf(d);
        }
        if (value instanceof String s) {
            String text = s.strip();
            if (text.isEmpty() || NON_FINITE_WORD.matcher(text).matches()) {
                return null;
            }
            try {
                return new BigDecimal(text);
            } catch (NumberFormatException ex) {
                return null;
            }
        }
        return null;
    }

    /**
     * Parse an integer count; returns {@code null} when the value is not an integer
     * (fractional decimals, booleans, non-numeric strings, collections).
     */
    public static BigInteger parseInt(Object value) {
        if (value == null || value instanceof Boolean) {
            return null;
        }
        if (value instanceof Long || value instanceof Integer) {
            return BigInteger.valueOf(((Number) value).longValue());
        }
        if (value instanceof BigInteger bi) {
            return bi;
        }
        if (value instanceof BigDecimal d) {
            try {
                BigDecimal stripped = d.stripTrailingZeros();
                if (stripped.scale() <= 0) {
                    return d.toBigIntegerExact();
                }
                return null;
            } catch (ArithmeticException ex) {
                return null;
            }
        }
        if (value instanceof Double d) {
            if (d.isNaN() || d.isInfinite() || d != Math.rint(d)) {
                return null;
            }
            return BigDecimal.valueOf(d).toBigIntegerExact();
        }
        if (value instanceof String s) {
            String text = s.strip();
            if (!INT_PATTERN.matcher(text).matches()) {
                return null;
            }
            try {
                return new BigInteger(text.startsWith("+") ? text.substring(1) : text);
            } catch (NumberFormatException ex) {
                return null;
            }
        }
        return null;
    }
}
