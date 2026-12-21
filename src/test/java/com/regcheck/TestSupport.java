package com.regcheck;

import com.regcheck.cli.Cli;
import com.regcheck.json.Json;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.validator.Validator;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.io.TempDir;

/** Shared fixture helpers for the regcheck test suite. */
abstract class RegcheckTestCase {

    static final Path PROJECT_ROOT = Path.of("").toAbsolutePath().normalize();
    static final Path CLEAN_TRADES = PROJECT_ROOT.resolve("sample_data/trades.csv");
    static final Path CLEAN_SUMMARY = PROJECT_ROOT.resolve("sample_data/summary.csv");
    static final Path FAILING_TRADES = PROJECT_ROOT.resolve("sample_data/failing/trades.csv");
    static final Path FAILING_SUMMARY = PROJECT_ROOT.resolve("sample_data/failing/summary.csv");
    static final Path CONFIG_DIR = PROJECT_ROOT.resolve("configs");

    static final List<String> TRADE_HEADER = List.of(
            "trade_id",
            "trade_date",
            "portfolio",
            "instrument_type",
            "currency",
            "notional_amount",
            "net_amount",
            "counterparty_id",
            "status");

    static final List<String> SUMMARY_HEADER = List.of(
            "portfolio",
            "currency",
            "trade_count",
            "total_notional",
            "total_net_amount");

    @TempDir
    protected Path tmp;

    // -- row builders ------------------------------------------------------

    static Map<String, Object> map(Object... keyValues) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (int i = 0; i < keyValues.length; i += 2) {
            out.put((String) keyValues[i], keyValues[i + 1]);
        }
        return out;
    }

    /** Return a valid single synthetic trade row. */
    static Map<String, Object> tradeRow(Object... overrides) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("trade_id", "TR-2026-0001");
        row.put("trade_date", "2026-01-05");
        row.put("portfolio", "RATES-KRW");
        row.put("instrument_type", "IRS");
        row.put("currency", "KRW");
        row.put("notional_amount", "1000000.00");
        row.put("net_amount", "100.00");
        row.put("counterparty_id", "CP-001");
        row.put("status", "ACTIVE");
        for (int i = 0; i < overrides.length; i += 2) {
            row.put((String) overrides[i], overrides[i + 1]);
        }
        return row;
    }

    /** Return a valid single synthetic summary row matching {@code trade_row}. */
    static Map<String, Object> summaryRow(Object... overrides) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("portfolio", "RATES-KRW");
        row.put("currency", "KRW");
        row.put("trade_count", "1");
        row.put("total_notional", "1000000.00");
        row.put("total_net_amount", "100.00");
        for (int i = 0; i < overrides.length; i += 2) {
            row.put((String) overrides[i], overrides[i + 1]);
        }
        return row;
    }

    // -- writers -----------------------------------------------------------

    protected Path writeCsv(String name, List<String> header, List<Map<String, Object>> rows) {
        StringBuilder sb = new StringBuilder();
        sb.append(String.join(",", header)).append("\n");
        for (Map<String, Object> row : rows) {
            List<String> cells = new ArrayList<>();
            for (String column : header) {
                Object value = row.containsKey(column) ? row.get(column) : "";
                cells.add(value == null ? "" : value.toString());
            }
            sb.append(csvLine(cells)).append("\n");
        }
        return writeRaw(name, sb.toString());
    }

    static String csvLine(List<String> cells) {
        List<String> rendered = new ArrayList<>();
        for (String cell : cells) {
            if (cell.contains(",") || cell.contains("\"") || cell.contains("\n") || cell.contains("\r")) {
                rendered.add("\"" + cell.replace("\"", "\"\"") + "\"");
            } else {
                rendered.add(cell);
            }
        }
        return String.join(",", rendered);
    }

    protected Path writeRaw(String name, String text) {
        try {
            Path path = tmp.resolve(name);
            Files.createDirectories(path.getParent());
            Files.writeString(path, text, StandardCharsets.UTF_8);
            return path;
        } catch (IOException ex) {
            throw new IllegalStateException(ex);
        }
    }

    protected Path writeJson(String name, Object payload) {
        return writeRaw(name, Json.pretty(payload));
    }

    // -- runners -----------------------------------------------------------

    protected ValidationResult runPair(
            List<Map<String, Object>> tradesRows,
            List<Map<String, Object>> summaryRows) {
        return runPair(tradesRows, summaryRows, null);
    }

    protected ValidationResult runPair(
            List<Map<String, Object>> tradesRows,
            List<Map<String, Object>> summaryRows,
            ValidationConfig config) {
        return runPair(tradesRows, summaryRows, TRADE_HEADER, SUMMARY_HEADER, config);
    }

    protected ValidationResult runPair(
            List<Map<String, Object>> tradesRows,
            List<Map<String, Object>> summaryRows,
            List<String> tradeHeader,
            List<String> summaryHeader) {
        return runPair(tradesRows, summaryRows, tradeHeader, summaryHeader, null);
    }

    protected ValidationResult runPair(
            List<Map<String, Object>> tradesRows,
            List<Map<String, Object>> summaryRows,
            List<String> tradeHeader,
            List<String> summaryHeader,
            ValidationConfig config) {
        Path trades = writeCsv("trades.csv", tradeHeader, tradesRows);
        Path summary = writeCsv("summary.csv", summaryHeader, summaryRows);
        return Validator.validate(trades.toString(), summary.toString(), config);
    }

    protected static List<String> rules(ValidationResult result) {
        List<String> out = new ArrayList<>();
        for (Finding finding : result.findings()) {
            out.add(finding.rule());
        }
        return out;
    }

    protected static List<String> rules(ValidationResult result, String severity) {
        List<String> out = new ArrayList<>();
        for (Finding finding : result.findings()) {
            if (severity.equals(finding.severity())) {
                out.add(finding.rule());
            }
        }
        return out;
    }

    protected static List<Finding> findingsFor(ValidationResult result, String rule) {
        List<Finding> out = new ArrayList<>();
        for (Finding finding : result.findings()) {
            if (rule.equals(finding.rule())) {
                out.add(finding);
            }
        }
        return out;
    }

    record Baseline(List<Map<String, Object>> trades, List<Map<String, Object>> summary) {
    }

    /** Three active/matured trades across two groups plus one cancelled trade. */
    protected static Baseline baselinePair() {
        List<Map<String, Object>> trades = new ArrayList<>(List.of(
                tradeRow(
                        "trade_id", "TR-1",
                        "trade_date", "2026-01-05",
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", "100.00",
                        "status", "ACTIVE"),
                tradeRow(
                        "trade_id", "TR-2",
                        "trade_date", "2026-02-05",
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "notional_amount", "500000.00",
                        "net_amount", "-40.00",
                        "status", "MATURED"),
                tradeRow(
                        "trade_id", "TR-3",
                        "trade_date", "2026-03-05",
                        "portfolio", "FX-G10",
                        "instrument_type", "FX_FORWARD",
                        "currency", "USD",
                        "notional_amount", "200000.00",
                        "net_amount", "25.50",
                        "status", "ACTIVE"),
                tradeRow(
                        "trade_id", "TR-4",
                        "trade_date", "2026-04-05",
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "notional_amount", "999999.00",
                        "net_amount", "999.00",
                        "status", "CANCELLED")));
        List<Map<String, Object>> summary = new ArrayList<>(List.of(
                summaryRow(
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "trade_count", "2",
                        "total_notional", "1500000.00",
                        "total_net_amount", "60.00"),
                summaryRow(
                        "portfolio", "FX-G10",
                        "currency", "USD",
                        "trade_count", "1",
                        "total_notional", "200000.00",
                        "total_net_amount", "25.50")));
        return new Baseline(trades, summary);
    }

    // -- CLI helpers -------------------------------------------------------

    record CliResult(int code, String stdout, String stderr) {
    }

    static CliResult invokeCli(String... args) {
        ByteArrayOutputStream outBytes = new ByteArrayOutputStream();
        ByteArrayOutputStream errBytes = new ByteArrayOutputStream();
        PrintStream out = new PrintStream(outBytes, true, StandardCharsets.UTF_8);
        PrintStream err = new PrintStream(errBytes, true, StandardCharsets.UTF_8);
        int code = Cli.run(Arrays.copyOf(args, args.length), out, err);
        out.flush();
        err.flush();
        return new CliResult(
                code,
                outBytes.toString(StandardCharsets.UTF_8),
                errBytes.toString(StandardCharsets.UTF_8));
    }

    // -- JSON access helpers ----------------------------------------------

    static String sha256File(Path path) {
        try {
            java.security.MessageDigest digest = java.security.MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(Files.readAllBytes(path));
            StringBuilder sb = new StringBuilder();
            for (byte b : hash) {
                sb.append(String.format("%02x", b & 0xff));
            }
            return sb.toString();
        } catch (Exception ex) {
            throw new IllegalStateException(ex);
        }
    }

    @SuppressWarnings("unchecked")
    static Map<String, Object> asMap(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    static List<Object> asList(Object value) {
        return (List<Object>) value;
    }

    static int asInt(Object value) {
        return ((Number) value).intValue();
    }

    static Map<String, Object> readJson(Path path) {
        try {
            return asMap(Json.parse(Files.readString(path, StandardCharsets.UTF_8)));
        } catch (IOException ex) {
            throw new IllegalStateException(ex);
        }
    }
}
