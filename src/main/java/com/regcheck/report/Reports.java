package com.regcheck.report;

import com.regcheck.RegCheck;
import com.regcheck.json.Json;
import com.regcheck.json.JsonParseException;
import com.regcheck.model.DatasetMeta;
import com.regcheck.model.Finding;
import com.regcheck.model.InputException;
import com.regcheck.model.ValidationResult;
import com.regcheck.model.Values;
import com.regcheck.rules.RuleCatalog;
import com.regcheck.util.PosixPath;
import com.regcheck.validator.DatasetLoader;

import java.io.IOException;
import java.io.InputStream;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Audit-trail report generation (Markdown + JSON) and integrity verification.
 *
 * <p>The report is the evidentiary output of regcheck: it records <em>what</em> was
 * checked, <em>which exact input bytes</em> were checked (SHA-256 fingerprints),
 * <em>when</em> the check ran, and <em>which rows</em> failed. Re-running the tool on
 * identical inputs with identical parameters reproduces the same findings.
 *
 * <p><b>Integrity hash.</b> {@code audit_report.json} carries a top-level
 * {@code report_sha256} field: the SHA-256 digest of the canonical JSON
 * serialization of the whole report payload <em>excluding</em> {@code report_sha256}
 * itself (keys sorted, compact {@code ,}/{@code :} separators, UTF-8, no ASCII
 * escaping). The payload includes the input file SHA-256 fingerprints in
 * {@code inputs[]}, so any modification to a finding, status, parameter, input
 * fingerprint or the stored digest is detected by {@code verifyReportDict} /
 * {@code verifyReportFile} (CLI: {@code --verify-report}).
 */
public final class Reports {

    public static final String REPORT_SCHEMA_VERSION = "1.1";
    public static final String TOOL_NAME = "regcheck";
    public static final String JSON_FILENAME = "audit_report.json";
    public static final String MARKDOWN_FILENAME = "audit_report.md";
    public static final String REPORT_HASH_FIELD = "report_sha256";
    public static final String INTEGRITY_ALGORITHM = "SHA-256";

    private static final Pattern SHA256_RE = Pattern.compile("^[0-9a-f]{64}$");
    private static final DateTimeFormatter UTC_FORMAT = DateTimeFormatter.ISO_INSTANT;

    private Reports() {
    }

    /** ISO-8601 UTC timestamp with second precision and a trailing {@code Z}. */
    public static String isoUtc(Instant moment) {
        Instant truncated = moment.truncatedTo(ChronoUnit.SECONDS);
        return UTC_FORMAT.format(truncated);
    }

    // ------------------------------------------------------------------
    // Report building
    // ------------------------------------------------------------------

    private static List<Map<String, Object>> buildChecks(List<Map<String, Object>> findings) {
        List<Map<String, Object>> checks = new ArrayList<>();
        for (RuleCatalog.CheckGroup group : RuleCatalog.CHECK_GROUPS) {
            List<String> rules = RuleCatalog.ruleIdsForCheck(group.id());
            int errors = 0;
            int warnings = 0;
            for (Map<String, Object> finding : findings) {
                if (!group.id().equals(finding.get("check"))) {
                    continue;
                }
                if ("ERROR".equals(finding.get("severity"))) {
                    errors++;
                }
                if ("WARNING".equals(finding.get("severity"))) {
                    warnings++;
                }
            }
            String status;
            if (errors > 0) {
                status = "FAIL";
            } else if (warnings > 0) {
                status = "WARN";
            } else {
                status = "PASS";
            }
            Map<String, Object> check = new LinkedHashMap<>();
            check.put("id", group.id());
            check.put("title", group.title());
            check.put("rules_evaluated", rules.size());
            check.put("rules", new ArrayList<>(rules));
            check.put("errors", errors);
            check.put("warnings", warnings);
            check.put("status", status);
            checks.add(check);
        }
        return checks;
    }

    /** Convert a {@link ValidationResult} into the JSON report structure. */
    public static Map<String, Object> buildReport(ValidationResult result, Instant generatedAt) {
        Instant moment = generatedAt != null
                ? generatedAt
                : Instant.now().truncatedTo(ChronoUnit.SECONDS);

        List<Map<String, Object>> findings = new ArrayList<>();
        for (Finding finding : result.findings()) {
            findings.add(finding.toDict());
        }
        List<Map<String, Object>> checks = buildChecks(findings);

        List<Object> tradesErrorRows = new ArrayList<>();
        List<Object> summaryErrorRows = new ArrayList<>();
        for (Map<String, Object> finding : findings) {
            if (!"ERROR".equals(finding.get("severity")) || finding.get("row") == null) {
                continue;
            }
            String dataset = (String) finding.get("dataset");
            Integer row = (Integer) finding.get("row");
            if ("trades".equals(dataset)) {
                if (!tradesErrorRows.contains(row)) {
                    tradesErrorRows.add(row);
                }
            } else if ("summary".equals(dataset)) {
                if (!summaryErrorRows.contains(row)) {
                    summaryErrorRows.add(row);
                }
            }
        }
        tradesErrorRows.sort((a, b) -> Integer.compare((Integer) a, (Integer) b));
        summaryErrorRows.sort((a, b) -> Integer.compare((Integer) a, (Integer) b));
        Map<String, Object> errorRows = new LinkedHashMap<>();
        errorRows.put("trades", tradesErrorRows);
        errorRows.put("summary", summaryErrorRows);

        List<Object> inputs = new ArrayList<>();
        for (DatasetMeta meta : result.datasets()) {
            inputs.add(meta.toDict());
        }

        Map<String, Object> counts = new LinkedHashMap<>();
        counts.put("errors", result.errorCount());
        counts.put("warnings", result.warningCount());
        counts.put("datasets", result.datasets().size());
        counts.put("rows_evaluated", result.rowsEvaluated());
        counts.put("rules_evaluated", RuleCatalog.RULE_CATALOG.size());
        counts.put("findings_total", findings.size());

        Map<String, Object> tool = new LinkedHashMap<>();
        tool.put("name", TOOL_NAME);
        tool.put("version", RegCheck.VERSION);

        Map<String, Object> report = new LinkedHashMap<>();
        report.put("report_schema_version", REPORT_SCHEMA_VERSION);
        report.put("tool", tool);
        report.put("generated_at_utc", isoUtc(moment));
        report.put("overall_status", result.status());
        report.put("counts", counts);
        report.put("parameters", result.config().toDict());
        report.put("inputs", inputs);
        report.put("checks", new ArrayList<Object>(checks));
        report.put("findings", new ArrayList<Object>(findings));
        report.put("error_rows", errorRows);
        report.put("reconciliation", result.reconciliation().toDict());
        report.put(REPORT_HASH_FIELD, computeReportSha256(report));
        return report;
    }

    // ------------------------------------------------------------------
    // Integrity hash & verification
    // ------------------------------------------------------------------

    /** Report payload covered by {@code report_sha256} (everything except the hash field). */
    public static Map<String, Object> canonicalPayload(Map<String, Object> report) {
        Map<String, Object> payload = new LinkedHashMap<>();
        for (Map.Entry<String, Object> entry : report.entrySet()) {
            if (!REPORT_HASH_FIELD.equals(entry.getKey())) {
                payload.put(entry.getKey(), entry.getValue());
            }
        }
        return payload;
    }

    /** Deterministic canonical JSON: sorted keys, compact separators, UTF-8. */
    public static String canonicalJson(Object payload) {
        return Json.canonical(payload);
    }

    /** Compute the deterministic SHA-256 integrity hash of a report payload. */
    public static String computeReportSha256(Map<String, Object> report) {
        String canonical = canonicalJson(canonicalPayload(report));
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(canonical.getBytes(StandardCharsets.UTF_8));
            return DatasetLoader.toHex(hash);
        } catch (java.security.NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is not available", ex);
        }
    }

    private static String hashFileBytes(Path path) throws IOException {
        MessageDigest digest;
        try {
            digest = MessageDigest.getInstance("SHA-256");
        } catch (java.security.NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is not available", ex);
        }
        byte[] buffer = new byte[65536];
        try (InputStream in = Files.newInputStream(path)) {
            int read;
            while ((read = in.read(buffer)) != -1) {
                digest.update(buffer, 0, read);
            }
        }
        return DatasetLoader.toHex(digest.digest());
    }

    private static boolean constantTimeEquals(String left, String right) {
        return MessageDigest.isEqual(
                left.getBytes(StandardCharsets.UTF_8),
                right.getBytes(StandardCharsets.UTF_8));
    }

    private static InputFingerprintCheck checkInputFingerprint(
            Map<?, ?> item, Path baseDir) {
        Object dataset = item.get("dataset");
        Object recordedPath = item.get("path");
        Object expected = item.get("sha256");
        if (!(dataset instanceof String datasetStr)
                || !(recordedPath instanceof String pathStr)
                || !(expected instanceof String expectedStr)) {
            return null;
        }
        Path candidate = Path.of(pathStr);
        if (!candidate.isAbsolute() && baseDir != null) {
            candidate = baseDir.resolve(candidate);
        }
        if (!Files.isRegularFile(candidate)) {
            return new InputFingerprintCheck(datasetStr, pathStr, "MISSING", expectedStr, null);
        }
        String actual;
        try {
            actual = hashFileBytes(candidate);
        } catch (IOException ex) {
            return new InputFingerprintCheck(datasetStr, pathStr, "UNREADABLE", expectedStr, null);
        }
        String status = constantTimeEquals(actual, expectedStr) ? "MATCH" : "MISMATCH";
        return new InputFingerprintCheck(datasetStr, pathStr, status, expectedStr, actual);
    }

    /** Verify the {@code report_sha256} integrity hash of an in-memory report. */
    public static ReportVerification verifyReportDict(
            Map<String, Object> report,
            String path,
            boolean checkInputs,
            Path baseDir) {
        Object storedRaw = report.get(REPORT_HASH_FIELD);
        String stored = storedRaw instanceof String s ? s : null;

        Object schemaRaw = report.get("report_schema_version");
        String schemaVersion = schemaRaw instanceof String s ? s : null;

        String tool = null;
        Object toolBlock = report.get("tool");
        if (toolBlock instanceof Map<?, ?> toolMap) {
            Object name = toolMap.get("name");
            Object version = toolMap.get("version");
            if (name instanceof String nameStr && version instanceof String versionStr) {
                tool = nameStr + " " + versionStr;
            }
        }
        Object overallRaw = report.get("overall_status");
        String overallStatus = overallRaw instanceof String s ? s : null;

        List<InputFingerprintCheck> inputChecks = new ArrayList<>();
        if (checkInputs) {
            Object rawInputs = report.get("inputs");
            if (rawInputs instanceof List<?> inputList) {
                for (Object item : inputList) {
                    if (!(item instanceof Map<?, ?> itemMap)) {
                        continue;
                    }
                    InputFingerprintCheck checked = checkInputFingerprint(itemMap, baseDir);
                    if (checked != null) {
                        inputChecks.add(checked);
                    }
                }
            }
        }

        String computed;
        try {
            computed = computeReportSha256(report);
        } catch (RuntimeException ex) {
            return new ReportVerification(
                    path,
                    false,
                    stored,
                    "",
                    "report payload is not canonically serializable: " + ex.getMessage(),
                    schemaVersion,
                    tool,
                    overallStatus,
                    List.copyOf(inputChecks));
        }

        boolean valid;
        String reason;
        if (stored == null) {
            valid = false;
            reason = "'" + REPORT_HASH_FIELD + "' is missing from the report";
        } else if (!SHA256_RE.matcher(stored).matches()) {
            valid = false;
            reason = "'" + REPORT_HASH_FIELD + "' is not a 64-character lowercase hex digest";
        } else if (!constantTimeEquals(stored, computed)) {
            valid = false;
            reason = "report payload digest does not match report_sha256 "
                    + "(report was modified or corrupted)";
        } else {
            valid = true;
            reason = "report payload matches report_sha256";
        }

        return new ReportVerification(
                path,
                valid,
                stored,
                computed,
                reason,
                schemaVersion,
                tool,
                overallStatus,
                List.copyOf(inputChecks));
    }

    /** Load {@code audit_report.json} from disk and verify its integrity hash. */
    public static ReportVerification verifyReportFile(String pathText, boolean checkInputs) {
        Path filePath = Path.of(pathText);
        String displayPath = PosixPath.of(filePath);
        if (!Files.isRegularFile(filePath)) {
            throw new InputException("report file not found: " + displayPath);
        }
        String text;
        try {
            byte[] raw = Files.readAllBytes(filePath);
            text = DatasetLoader.decodeUtf8Sig(raw,
                    "cannot read report file " + displayPath + ": not valid UTF-8");
        } catch (IOException ex) {
            throw new InputException("cannot read report file " + displayPath + ": "
                    + ex.getMessage(), ex);
        }
        Object payload;
        try {
            payload = Json.parse(text);
        } catch (JsonParseException ex) {
            throw new InputException("report file is not valid JSON: " + ex.getMessage());
        }
        if (!(payload instanceof Map<?, ?> payloadMap)) {
            throw new InputException("report JSON must be an object");
        }
        Map<String, Object> report = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : payloadMap.entrySet()) {
            report.put(String.valueOf(entry.getKey()), entry.getValue());
        }
        return verifyReportDict(report, displayPath, checkInputs, Path.of("").toAbsolutePath());
    }

    // ------------------------------------------------------------------
    // Markdown rendering
    // ------------------------------------------------------------------

    private static String cell(Object value) {
        if (value == null) {
            return "-";
        }
        String text = Values.pyStr(value);
        if (text.isEmpty()) {
            return "-";
        }
        return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip();
    }

    private static List<String> table(List<String> headers, List<List<Object>> rows) {
        List<String> lines = new ArrayList<>();
        lines.add("| " + String.join(" | ", headers) + " |");
        lines.add("| " + String.join(" | ", Collections.nCopies(headers.size(), "---")) + " |");
        for (List<Object> row : rows) {
            List<String> cells = new ArrayList<>();
            for (Object value : row) {
                cells.add(cell(value));
            }
            lines.add("| " + String.join(" | ", cells) + " |");
        }
        return lines;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static List<Object> asList(Object value) {
        return (List<Object>) value;
    }

    /** Render the JSON report structure as a human-readable audit report. */
    public static String renderMarkdown(Map<String, Object> report) {
        List<String> lines = new ArrayList<>();
        Map<String, Object> tool = asMap(report.get("tool"));
        Map<String, Object> counts = asMap(report.get("counts"));
        Map<String, Object> reconciliation = asMap(report.get("reconciliation"));
        Map<String, Object> totals = asMap(reconciliation.get("totals"));
        List<Object> groups = asList(reconciliation.get("groups"));
        Map<String, Object> parameters = asMap(report.get("parameters"));
        Map<String, Object> errorRows = asMap(report.get("error_rows"));
        List<Object> findings = asList(report.get("findings"));
        List<Object> inputs = asList(report.get("inputs"));
        List<Object> checks = asList(report.get("checks"));

        lines.add("# Regulatory Data Quality Audit Report");
        lines.add("");
        lines.add("- **Overall status:** `" + report.get("overall_status") + "`");
        lines.add("- **Generated (UTC):** `" + report.get("generated_at_utc") + "`");
        lines.add("- **Tool:** `" + tool.get("name") + " " + tool.get("version") + "` "
                + "(report schema v" + report.get("report_schema_version") + ")");
        lines.add("- **Summary:** " + counts.get("errors") + " error(s), "
                + counts.get("warnings") + " warning(s) across "
                + counts.get("rows_evaluated") + " data row(s), "
                + counts.get("rules_evaluated") + " rules evaluated");
        lines.add("");

        // 1. Inputs -----------------------------------------------------------
        lines.add("## 1. Inputs and Integrity Fingerprints");
        lines.add("");
        lines.add("SHA-256 digests are computed over the raw bytes of each input file. "
                + "They bind this report to the exact data that was validated.");
        lines.add("");
        List<List<Object>> inputRows = new ArrayList<>();
        for (Object itemObj : inputs) {
            Map<String, Object> item = asMap(itemObj);
            List<Object> row = new ArrayList<>();
            row.add(item.get("dataset"));
            row.add("`" + item.get("path") + "`");
            row.add(item.get("format"));
            row.add(item.get("row_count"));
            row.add(item.get("size_bytes"));
            row.add("`" + item.get("sha256") + "`");
            inputRows.add(row);
        }
        lines.addAll(table(
                List.of("Dataset", "Path", "Format", "Rows", "Size (bytes)", "SHA-256"),
                inputRows));
        lines.add("");

        // 2. Parameters -------------------------------------------------------
        lines.add("## 2. Validation Parameters");
        lines.add("");
        List<List<Object>> paramRows = new ArrayList<>();
        for (Map.Entry<String, Object> entry : parameters.entrySet()) {
            Object value = entry.getValue();
            Object rendered;
            if (value instanceof List<?> list) {
                List<String> parts = new ArrayList<>();
                for (Object item : list) {
                    parts.add(Values.pyStr(item));
                }
                rendered = String.join(", ", parts);
            } else {
                rendered = value;
            }
            List<Object> row = new ArrayList<>();
            row.add(entry.getKey());
            row.add(rendered);
            paramRows.add(row);
        }
        lines.addAll(table(List.of("Parameter", "Value"), paramRows));
        lines.add("");

        // 3. Checks -----------------------------------------------------------
        lines.add("## 3. Check Results");
        lines.add("");
        List<List<Object>> checkRows = new ArrayList<>();
        for (Object checkObj : checks) {
            Map<String, Object> check = asMap(checkObj);
            List<Object> row = new ArrayList<>();
            row.add(check.get("title"));
            row.add(check.get("rules_evaluated"));
            row.add(check.get("errors"));
            row.add(check.get("warnings"));
            row.add(check.get("status"));
            checkRows.add(row);
        }
        lines.addAll(table(
                List.of("Check", "Rules evaluated", "Errors", "Warnings", "Status"),
                checkRows));
        lines.add("");

        // 4. Reconciliation ---------------------------------------------------
        lines.add("## 4. Reconciliation Detail");
        lines.add("");
        lines.add("- **Reconciliation status:** `" + reconciliation.get("status") + "`");
        lines.add("- **Tolerance (per group and metric):** " + reconciliation.get("tolerance"));
        lines.add("- **Ledger rows:** " + totals.get("trade_rows_total") + " total, "
                + totals.get("trade_rows_excluded_error")
                + " excluded for validation errors, "
                + totals.get("trade_rows_excluded_status")
                + " excluded by status (statuses excluded from aggregation: see parameters)");
        lines.add("- **Aggregated ledger:** " + totals.get("ledger_trade_count") + " trades, "
                + "notional " + totals.get("ledger_total_notional") + ", net "
                + totals.get("ledger_total_net_amount"));
        lines.add("- **Aggregated summary:** " + totals.get("summary_trade_count") + " trades, "
                + "notional " + totals.get("summary_total_notional") + ", net "
                + totals.get("summary_total_net_amount"));
        lines.add("- **Difference (ledger - summary):** count " + totals.get("count_difference")
                + ", notional " + totals.get("notional_difference") + ", net "
                + totals.get("net_difference"));
        lines.add("- **Groups:** " + totals.get("matched_groups") + " matched, "
                + totals.get("mismatched_groups") + " unmatched out of "
                + groups.size() + " group(s) evaluated");
        lines.add("");
        if (!groups.isEmpty()) {
            List<List<Object>> groupRows = new ArrayList<>();
            for (Object groupObj : groups) {
                Map<String, Object> group = asMap(groupObj);
                List<Object> row = new ArrayList<>();
                row.add(group.get("portfolio"));
                row.add(group.get("currency"));
                row.add(group.get("ledger_trade_count"));
                row.add(group.get("summary_trade_count"));
                row.add(group.get("count_diff"));
                row.add(group.get("ledger_total_notional"));
                row.add(group.get("summary_total_notional"));
                row.add(group.get("notional_diff"));
                row.add(group.get("ledger_total_net_amount"));
                row.add(group.get("summary_total_net_amount"));
                row.add(group.get("net_diff"));
                row.add(group.get("status"));
                groupRows.add(row);
            }
            lines.addAll(table(
                    List.of(
                            "Portfolio",
                            "Currency",
                            "Ledger count",
                            "Summary count",
                            "Count diff",
                            "Ledger notional",
                            "Summary notional",
                            "Notional diff",
                            "Ledger net",
                            "Summary net",
                            "Net diff",
                            "Status"),
                    groupRows));
        } else {
            lines.add("_No reconciliation groups were available._");
        }
        lines.add("");

        // 5. Findings ---------------------------------------------------------
        lines.add("## 5. Findings");
        lines.add("");
        if (findings.isEmpty()) {
            lines.add("No findings. All " + counts.get("rules_evaluated")
                    + " configured rules passed for both datasets.");
        } else {
            lines.add("`Row` is the 1-based record number inside the dataset "
                    + "(CSV: first data row after the header is row 1).");
            lines.add("");
            List<List<Object>> findingRows = new ArrayList<>();
            int index = 1;
            for (Object findingObj : findings) {
                Map<String, Object> finding = asMap(findingObj);
                List<Object> row = new ArrayList<>();
                row.add(index);
                row.add(finding.get("severity"));
                row.add(finding.get("rule"));
                row.add(finding.get("dataset"));
                row.add(finding.get("row"));
                row.add(finding.get("field"));
                row.add(finding.get("value"));
                row.add(finding.get("message"));
                findingRows.add(row);
                index++;
            }
            lines.addAll(table(
                    List.of("#", "Severity", "Rule", "Dataset", "Row", "Field", "Value", "Message"),
                    findingRows));
        }
        lines.add("");

        // 6. Error rows -------------------------------------------------------
        lines.add("## 6. Error Rows");
        lines.add("");
        for (String dataset : List.of("trades", "summary")) {
            Object rawRows = errorRows.get(dataset);
            List<?> rows = rawRows instanceof List<?> list ? list : List.of();
            if (!rows.isEmpty()) {
                List<String> parts = new ArrayList<>();
                for (Object r : rows) {
                    parts.add(Values.pyStr(r));
                }
                lines.add("- **" + dataset + ":** rows " + String.join(", ", parts));
            } else {
                lines.add("- **" + dataset + ":** none");
            }
        }
        lines.add("");

        // 7. Attestation ------------------------------------------------------
        lines.add("## 7. Attestation");
        lines.add("");
        lines.add("This report was generated automatically by `" + tool.get("name") + " "
                + tool.get("version") + "`. Re-running the tool with the recorded parameters "
                + "against inputs that have identical SHA-256 fingerprints reproduces the same "
                + "findings; only the generation timestamp differs.");
        lines.add("");
        lines.add("- **Integrity hash (`report_sha256`):** `" + report.get(REPORT_HASH_FIELD) + "`");
        lines.add("- **Integrity algorithm:** SHA-256 over the canonical JSON representation "
                + "of this report (object keys sorted, compact separators, UTF-8, no ASCII "
                + "escaping), excluding the `report_sha256` field itself. The input file "
                + "fingerprints in Section 1 are part of the hashed payload.");
        lines.add("");
        lines.add("Verify integrity with:");
        lines.add("");
        lines.add("```bash");
        lines.add("./regcheck --verify-report <path/to/audit_report.json>");
        lines.add("```");
        lines.add("");

        return String.join("\n", lines);
    }

    // ------------------------------------------------------------------
    // Writing
    // ------------------------------------------------------------------

    /** Write {@code audit_report.json} and {@code audit_report.md} into {@code outDir}. */
    public static Map<String, Path> writeReports(Map<String, Object> report, String outDir)
            throws IOException {
        Path directory = Path.of(outDir);
        Files.createDirectories(directory);

        Path jsonPath = directory.resolve(JSON_FILENAME);
        Path markdownPath = directory.resolve(MARKDOWN_FILENAME);

        Files.writeString(jsonPath, Json.pretty(report) + "\n", StandardCharsets.UTF_8);
        Files.writeString(markdownPath, renderMarkdown(report), StandardCharsets.UTF_8);

        Map<String, Path> paths = new LinkedHashMap<>();
        paths.put("json", jsonPath);
        paths.put("markdown", markdownPath);
        return paths;
    }
}
