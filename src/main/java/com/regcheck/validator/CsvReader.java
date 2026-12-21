package com.regcheck.validator;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * CSV reader compatible with Python's {@code csv.DictReader} using the default
 * "excel" dialect (comma delimiter, double-quote quoting, {@code ""} escaping).
 *
 * <p>Header row -> stripped column names; each data row -> a map of column name
 * to trimmed string value ({@code null} for cells shorter than the header). Extra
 * cells beyond the header are not addressable and are ignored. Blank lines are
 * skipped, matching {@code DictReader}.
 */
public final class CsvReader {

    /** Result of parsing a CSV document. */
    public record CsvData(List<String> columns, List<Map<String, Object>> rows) {
    }

    private CsvReader() {
    }

    /**
     * Parse a CSV document. Returns {@code null} when the document has no header row at all
     * (empty input), mirroring {@code DictReader.fieldnames is None}.
     */
    public static CsvData read(String text) {
        List<String> lines = splitLines(text);
        if (lines.isEmpty()) {
            return null;
        }
        List<List<String>> records = parseRecords(lines);
        if (records.isEmpty()) {
            return null;
        }
        List<String> headerRecord = records.get(0);
        List<String> columns = new ArrayList<>();
        for (String name : headerRecord) {
            columns.add(name.strip());
        }

        List<Map<String, Object>> rows = new ArrayList<>();
        for (int r = 1; r < records.size(); r++) {
            List<String> record = records.get(r);
            if (record.isEmpty()) {
                continue; // DictReader skips blank rows
            }
            Map<String, Object> row = new LinkedHashMap<>();
            for (int i = 0; i < columns.size(); i++) {
                Object value;
                if (i < record.size()) {
                    value = record.get(i).strip();
                } else {
                    value = null;
                }
                row.put(columns.get(i), value);
            }
            rows.add(row);
        }
        return new CsvData(List.copyOf(columns), rows);
    }

    /** Python {@code str.splitlines()} semantics. */
    static List<String> splitLines(String text) {
        List<String> lines = new ArrayList<>();
        int n = text.length();
        int start = 0;
        int i = 0;
        while (i < n) {
            char c = text.charAt(i);
            boolean boundary = c == '\n' || c == '\r' || c == '\u000b' || c == '\f'
                    || c == '\u001c' || c == '\u001d' || c == '\u001e'
                    || c == '\u0085' || c == '\u2028' || c == '\u2029';
            if (boundary) {
                lines.add(text.substring(start, i));
                if (c == '\r' && i + 1 < n && text.charAt(i + 1) == '\n') {
                    i++;
                }
                i++;
                start = i;
            } else {
                i++;
            }
        }
        if (start < n) {
            lines.add(text.substring(start));
        }
        return lines;
    }

    /**
     * Parse physical lines into records. A quoted field that reaches the end of a line
     * continues on the next line (without inserting a newline), matching
     * {@code csv.reader(text.splitlines())}.
     */
    private static List<List<String>> parseRecords(List<String> lines) {
        List<List<String>> records = new ArrayList<>();
        int li = 0;
        while (li < lines.size()) {
            String firstLine = lines.get(li);
            if (firstLine.isEmpty()) {
                records.add(new ArrayList<>());
                li++;
                continue;
            }
            List<String> fields = new ArrayList<>();
            StringBuilder field = new StringBuilder();
            boolean inQuotes = false;
            boolean afterQuote = false;
            boolean recordDone = false;
            while (li < lines.size() && !recordDone) {
                String line = lines.get(li++);
                int j = 0;
                int length = line.length();
                while (j < length) {
                    char c = line.charAt(j);
                    if (inQuotes) {
                        if (c == '"') {
                            if (j + 1 < length && line.charAt(j + 1) == '"') {
                                field.append('"');
                                j += 2;
                            } else {
                                inQuotes = false;
                                afterQuote = true;
                                j++;
                            }
                        } else {
                            field.append(c);
                            j++;
                        }
                    } else if (afterQuote) {
                        if (c == ',') {
                            fields.add(field.toString());
                            field.setLength(0);
                            afterQuote = false;
                            j++;
                        } else {
                            // Non-strict mode: characters after the closing quote are kept.
                            field.append(c);
                            afterQuote = false;
                            j++;
                        }
                    } else if (c == ',') {
                        fields.add(field.toString());
                        field.setLength(0);
                        j++;
                    } else if (c == '"' && field.length() == 0) {
                        inQuotes = true;
                        j++;
                    } else {
                        field.append(c);
                        j++;
                    }
                }
                if (inQuotes) {
                    // Quote continues onto the next physical line.
                    continue;
                }
                fields.add(field.toString());
                recordDone = true;
            }
            if (!recordDone) {
                fields.add(field.toString());
            }
            records.add(fields);
        }
        return records;
    }
}
