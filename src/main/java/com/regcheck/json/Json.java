package com.regcheck.json;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Minimal, dependency-free JSON reader/writer used by regcheck.
 *
 * <p>Value mapping (mirrors Python's {@code json.loads(..., parse_float=Decimal)}):
 * <ul>
 *   <li>object  -&gt; {@link LinkedHashMap}&lt;String, Object&gt; (insertion order preserved)</li>
 *   <li>array   -&gt; {@link ArrayList}&lt;Object&gt;</li>
 *   <li>string  -&gt; {@link String}</li>
 *   <li>integer -&gt; {@link Long} when it fits, otherwise {@link BigInteger}</li>
 *   <li>number with a fraction or exponent -&gt; {@link BigDecimal} (exact, scale preserved)</li>
 *   <li>true / false -&gt; {@link Boolean}; null -&gt; {@code null}</li>
 * </ul>
 *
 * <p>Two writers are provided:
 * <ul>
 *   <li>{@link #pretty(Object)} - 2-space indented JSON (same layout as Python's
 *       {@code json.dumps(value, indent=2, ensure_ascii=False)});</li>
 *   <li>{@link #canonical(Object)} - sorted object keys, compact {@code ,}/{@code :}
 *       separators, UTF-8, no ASCII escaping - the exact canonical form hashed by
 *       {@code report_sha256}.</li>
 * </ul>
 */
public final class Json {

    private Json() {
    }

    // ------------------------------------------------------------------
    // Parsing
    // ------------------------------------------------------------------

    public static Object parse(String text) {
        if (text == null) {
            throw new JsonParseException("Expecting value: document is null");
        }
        Parser parser = new Parser(text);
        parser.skipWhitespace();
        Object value = parser.parseValue();
        parser.skipWhitespace();
        if (!parser.atEnd()) {
            throw parser.error("Extra data");
        }
        return value;
    }

    private static final class Parser {
        private final String text;
        private int pos;
        private int line = 1;
        private int column = 1;

        Parser(String text) {
            this.text = text;
        }

        boolean atEnd() {
            return pos >= text.length();
        }

        JsonParseException error(String message) {
            return new JsonParseException(
                    message + ": line " + line + " column " + column + " (char " + pos + ")");
        }

        private char peek() {
            return text.charAt(pos);
        }

        private char next() {
            char c = text.charAt(pos++);
            if (c == '\n') {
                line++;
                column = 1;
            } else {
                column++;
            }
            return c;
        }

        void skipWhitespace() {
            while (pos < text.length()) {
                char c = text.charAt(pos);
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                    next();
                } else {
                    break;
                }
            }
        }

        Object parseValue() {
            if (atEnd()) {
                throw error("Expecting value");
            }
            char c = peek();
            switch (c) {
                case '{':
                    return parseObject();
                case '[':
                    return parseArray();
                case '"':
                    return parseString();
                case 't':
                    expectLiteral("true");
                    return Boolean.TRUE;
                case 'f':
                    expectLiteral("false");
                    return Boolean.FALSE;
                case 'n':
                    expectLiteral("null");
                    return null;
                case 'N':
                    expectLiteral("NaN");
                    return Double.NaN;
                case 'I':
                    expectLiteral("Infinity");
                    return Double.POSITIVE_INFINITY;
                default:
                    if (c == '-' || (c >= '0' && c <= '9')) {
                        if (c == '-' && text.startsWith("-Infinity", pos)) {
                            expectLiteral("-Infinity");
                            return Double.NEGATIVE_INFINITY;
                        }
                        return parseNumber();
                    }
                    throw error("Expecting value");
            }
        }

        private void expectLiteral(String literal) {
            if (!text.startsWith(literal, pos)) {
                throw error("Expecting value");
            }
            for (int i = 0; i < literal.length(); i++) {
                next();
            }
        }

        private Map<String, Object> parseObject() {
            next(); // '{'
            Map<String, Object> map = new LinkedHashMap<>();
            skipWhitespace();
            if (!atEnd() && peek() == '}') {
                next();
                return map;
            }
            while (true) {
                skipWhitespace();
                if (atEnd() || peek() != '"') {
                    throw error("Expecting property name enclosed in double quotes");
                }
                String key = parseString();
                skipWhitespace();
                if (atEnd() || peek() != ':') {
                    throw error("Expecting ':' delimiter");
                }
                next();
                skipWhitespace();
                Object value = parseValue();
                map.put(key, value);
                skipWhitespace();
                if (atEnd()) {
                    throw error("Expecting ',' delimiter");
                }
                char c = peek();
                if (c == ',') {
                    next();
                    continue;
                }
                if (c == '}') {
                    next();
                    return map;
                }
                throw error("Expecting ',' delimiter");
            }
        }

        private List<Object> parseArray() {
            next(); // '['
            List<Object> list = new ArrayList<>();
            skipWhitespace();
            if (!atEnd() && peek() == ']') {
                next();
                return list;
            }
            while (true) {
                skipWhitespace();
                Object value = parseValue();
                list.add(value);
                skipWhitespace();
                if (atEnd()) {
                    throw error("Expecting ',' delimiter");
                }
                char c = peek();
                if (c == ',') {
                    next();
                    continue;
                }
                if (c == ']') {
                    next();
                    return list;
                }
                throw error("Expecting ',' delimiter");
            }
        }

        private String parseString() {
            next(); // opening quote
            StringBuilder sb = new StringBuilder();
            while (true) {
                if (atEnd()) {
                    throw error("Unterminated string starting at");
                }
                char c = next();
                if (c == '"') {
                    return sb.toString();
                }
                if (c == '\\') {
                    if (atEnd()) {
                        throw error("Unterminated string starting at");
                    }
                    char esc = next();
                    switch (esc) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u': sb.append(parseUnicodeEscape()); break;
                        default:
                            throw error("Invalid \\escape");
                    }
                } else if (c < 0x20) {
                    throw error("Invalid control character");
                } else {
                    sb.append(c);
                }
            }
        }

        private char parseUnicodeEscape() {
            if (pos + 4 > text.length()) {
                throw error("Invalid \\uXXXX escape");
            }
            int code = 0;
            for (int i = 0; i < 4; i++) {
                char h = next();
                int digit = Character.digit(h, 16);
                if (digit < 0) {
                    throw error("Invalid \\uXXXX escape");
                }
                code = (code << 4) | digit;
            }
            return (char) code;
        }

        private Object parseNumber() {
            int start = pos;
            if (peek() == '-') {
                next();
                if (atEnd()) {
                    throw error("Expecting value");
                }
            }
            if (peek() == '0') {
                next();
            } else if (peek() >= '1' && peek() <= '9') {
                while (!atEnd() && peek() >= '0' && peek() <= '9') {
                    next();
                }
            } else {
                throw error("Expecting value");
            }
            boolean fractional = false;
            if (!atEnd() && peek() == '.') {
                fractional = true;
                next();
                if (atEnd() || peek() < '0' || peek() > '9') {
                    throw error("Expecting value");
                }
                while (!atEnd() && peek() >= '0' && peek() <= '9') {
                    next();
                }
            }
            if (!atEnd() && (peek() == 'e' || peek() == 'E')) {
                fractional = true;
                next();
                if (!atEnd() && (peek() == '+' || peek() == '-')) {
                    next();
                }
                if (atEnd() || peek() < '0' || peek() > '9') {
                    throw error("Expecting value");
                }
                while (!atEnd() && peek() >= '0' && peek() <= '9') {
                    next();
                }
            }
            String literal = text.substring(start, pos);
            if (fractional) {
                return new BigDecimal(literal);
            }
            try {
                return Long.parseLong(literal);
            } catch (NumberFormatException ex) {
                return new BigInteger(literal);
            }
        }
    }

    // ------------------------------------------------------------------
    // Writing
    // ------------------------------------------------------------------

    /** Compact, key-sorted canonical JSON used for the report_sha256 hash. */
    public static String canonical(Object value) {
        StringBuilder sb = new StringBuilder();
        writeCanonical(value, sb);
        return sb.toString();
    }

    private static void writeCanonical(Object value, StringBuilder sb) {
        if (value == null) {
            sb.append("null");
        } else if (value instanceof String s) {
            writeString(s, sb);
        } else if (value instanceof Boolean b) {
            sb.append(b ? "true" : "false");
        } else if (value instanceof Integer || value instanceof Long || value instanceof BigInteger) {
            sb.append(value.toString());
        } else if (value instanceof BigDecimal d) {
            sb.append(canonicalDecimal(d));
        } else if (value instanceof Double d) {
            sb.append(canonicalDouble(d));
        } else if (value instanceof Map<?, ?> map) {
            Map<String, Object> sorted = new TreeMap<>();
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                sorted.put(String.valueOf(entry.getKey()), entry.getValue());
            }
            sb.append('{');
            boolean first = true;
            for (Map.Entry<String, Object> entry : sorted.entrySet()) {
                if (!first) {
                    sb.append(',');
                }
                first = false;
                writeString(entry.getKey(), sb);
                sb.append(':');
                writeCanonical(entry.getValue(), sb);
            }
            sb.append('}');
        } else if (value instanceof List<?> list) {
            sb.append('[');
            boolean first = true;
            for (Object item : list) {
                if (!first) {
                    sb.append(',');
                }
                first = false;
                writeCanonical(item, sb);
            }
            sb.append(']');
        } else {
            throw new IllegalArgumentException(
                    "Object of type " + value.getClass().getSimpleName() + " is not JSON serializable");
        }
    }

    /** 2-space indented JSON (same layout as Python json.dumps(value, indent=2)). */
    public static String pretty(Object value) {
        StringBuilder sb = new StringBuilder();
        writePretty(value, sb, 0);
        return sb.toString();
    }

    private static void writePretty(Object value, StringBuilder sb, int level) {
        if (value == null) {
            sb.append("null");
        } else if (value instanceof String s) {
            writeString(s, sb);
        } else if (value instanceof Boolean b) {
            sb.append(b ? "true" : "false");
        } else if (value instanceof Integer || value instanceof Long || value instanceof BigInteger) {
            sb.append(value.toString());
        } else if (value instanceof BigDecimal d) {
            sb.append(canonicalDecimal(d));
        } else if (value instanceof Double d) {
            sb.append(canonicalDouble(d));
        } else if (value instanceof Map<?, ?> map) {
            if (map.isEmpty()) {
                sb.append("{}");
                return;
            }
            sb.append("{\n");
            boolean first = true;
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!first) {
                    sb.append(",\n");
                }
                first = false;
                indent(sb, level + 1);
                writeString(String.valueOf(entry.getKey()), sb);
                sb.append(": ");
                writePretty(entry.getValue(), sb, level + 1);
            }
            sb.append('\n');
            indent(sb, level);
            sb.append('}');
        } else if (value instanceof List<?> list) {
            if (list.isEmpty()) {
                sb.append("[]");
                return;
            }
            sb.append("[\n");
            boolean first = true;
            for (Object item : list) {
                if (!first) {
                    sb.append(",\n");
                }
                first = false;
                indent(sb, level + 1);
                writePretty(item, sb, level + 1);
            }
            sb.append('\n');
            indent(sb, level);
            sb.append(']');
        } else {
            throw new IllegalArgumentException(
                    "Object of type " + value.getClass().getSimpleName() + " is not JSON serializable");
        }
    }

    private static void indent(StringBuilder sb, int level) {
        for (int i = 0; i < level; i++) {
            sb.append("  ");
        }
    }

    private static String canonicalDecimal(BigDecimal value) {
        BigDecimal stripped = value.stripTrailingZeros();
        if (stripped.scale() < 0) {
            stripped = stripped.setScale(0);
        }
        return stripped.toPlainString();
    }

    private static String canonicalDouble(Double value) {
        if (value.isNaN() || value.isInfinite()) {
            throw new IllegalArgumentException("Out of range float values are not JSON compliant");
        }
        if (value == Math.rint(value) && Math.abs(value) < 1e16) {
            return Long.toString(value.longValue()) + ".0";
        }
        return value.toString();
    }

    /**
     * JSON string escaping compatible with Python's json.dumps(..., ensure_ascii=False):
     * quote, backslash and control characters are escaped; all other characters are
     * written verbatim as UTF-8.
     */
    private static void writeString(String value, StringBuilder sb) {
        sb.append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        sb.append("\\u");
                        String hex = Integer.toHexString(c);
                        for (int pad = hex.length(); pad < 4; pad++) {
                            sb.append('0');
                        }
                        sb.append(hex);
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
    }
}
