package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.json.Json;
import com.regcheck.model.ValidationResult;
import com.regcheck.report.Reports;
import com.regcheck.validator.Validator;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.jupiter.api.Test;

/** Audit report generation (JSON + Markdown) tests. */
class ReportTest extends RegcheckTestCase {

    static final Instant FIXED_TIME = Instant.parse("2026-12-18T12:00:00Z");

    @Test
    void test_report_json_structure_and_fingerprints() throws IOException {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);

        assertEquals("2026-12-18T12:00:00Z", report.get("generated_at_utc"));
        assertEquals("FAIL", report.get("overall_status"));
        Map<String, Object> tool = asMap(report.get("tool"));
        assertEquals("regcheck", tool.get("name"));
        assertEquals(RegCheck.VERSION, tool.get("version"));
        assertEquals("1.1", report.get("report_schema_version"));
        Map<String, Object> counts = asMap(report.get("counts"));
        assertEquals(16, counts.get("errors"));
        assertEquals(1, counts.get("warnings"));
        assertEquals(26, counts.get("rows_evaluated"));
        assertEquals(17, counts.get("findings_total"));

        // Input fingerprints must match the raw file bytes.
        Map<String, Object> tradesInput = asMap(asList(report.get("inputs")).get(0));
        Map<String, Object> summaryInput = asMap(asList(report.get("inputs")).get(1));
        assertEquals("trades", tradesInput.get("dataset"));
        assertEquals(sha256File(FAILING_TRADES), tradesInput.get("sha256"));
        assertEquals(Files.size(FAILING_TRADES), tradesInput.get("size_bytes"));
        assertEquals(20, tradesInput.get("row_count"));
        assertEquals("summary", summaryInput.get("dataset"));
        assertEquals(sha256File(FAILING_SUMMARY), summaryInput.get("sha256"));
        assertEquals(6, summaryInput.get("row_count"));

        // Error row numbers are reported per dataset.
        Map<String, Object> errorRows = asMap(report.get("error_rows"));
        assertEquals(List.of(4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18), errorRows.get("trades"));
        assertEquals(List.of(), errorRows.get("summary"));

        // Check summary covers every check group.
        List<String> ids = new ArrayList<>();
        int rulesEvaluated = 0;
        int errors = 0;
        int warnings = 0;
        for (Object checkObj : asList(report.get("checks"))) {
            Map<String, Object> check = asMap(checkObj);
            ids.add((String) check.get("id"));
            rulesEvaluated += asInt(check.get("rules_evaluated"));
            errors += asInt(check.get("errors"));
            warnings += asInt(check.get("warnings"));
        }
        assertEquals(
                List.of("schema", "type", "domain", "threshold", "uniqueness", "reconciliation"),
                ids);
        assertEquals(23, rulesEvaluated);
        assertEquals(16, errors);
        assertEquals(1, warnings);

        // Findings are JSON friendly dicts with the declared keys.
        Map<String, Object> finding = asMap(asList(report.get("findings")).get(0));
        Set<String> keys = new HashSet<>(finding.keySet());
        assertEquals(
                Set.of("severity", "rule", "check", "dataset", "row", "field", "value", "message"),
                keys);

        // Reconciliation block.
        Map<String, Object> recon = asMap(report.get("reconciliation"));
        assertEquals("FAIL", recon.get("status"));
        assertEquals("0.01", recon.get("tolerance"));
        assertEquals(7, asList(recon.get("groups")).size());
        assertEquals(2, asMap(recon.get("totals")).get("matched_groups"));
    }

    @Test
    void test_report_is_json_serializable() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        String text = Json.pretty(report);
        Object parsed = Json.parse(text);
        assertEquals(Json.canonical(report), Json.canonical(parsed));
    }

    @Test
    void test_report_with_fixed_timestamp_is_reproducible() {
        Map<String, Object> first = Reports.buildReport(
                Validator.validate(FAILING_TRADES.toString(), FAILING_SUMMARY.toString()),
                FIXED_TIME);
        Map<String, Object> second = Reports.buildReport(
                Validator.validate(FAILING_TRADES.toString(), FAILING_SUMMARY.toString()),
                FIXED_TIME);
        assertEquals(first, second);
        assertEquals(Reports.renderMarkdown(first), Reports.renderMarkdown(second));
    }

    @Test
    void test_naive_timestamp_is_treated_as_utc() {
        Path outDir = tmp.resolve("out_naive");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--timestamp", "2026-01-02T03:04:05",
                "--quiet");
        assertEquals(0, cli.code(), cli.stderr());
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("2026-01-02T03:04:05Z", report.get("generated_at_utc"));
    }

    @Test
    void test_write_reports_creates_both_files() throws IOException {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        Path outDir = tmp.resolve("out").resolve("nested");
        Map<String, Path> paths = Reports.writeReports(report, outDir.toString());
        assertTrue(Files.isRegularFile(paths.get("json")));
        assertTrue(Files.isRegularFile(paths.get("markdown")));
        assertEquals("audit_report.json", paths.get("json").getFileName().toString());
        assertEquals("audit_report.md", paths.get("markdown").getFileName().toString());
        Map<String, Object> reloaded = readJson(paths.get("json"));
        assertEquals(Json.canonical(report), Json.canonical(reloaded));
    }

    @Test
    void test_markdown_report_contains_evidence_sections() {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        String markdown = Reports.renderMarkdown(report);

        for (String heading : List.of(
                "# Regulatory Data Quality Audit Report",
                "## 1. Inputs and Integrity Fingerprints",
                "## 2. Validation Parameters",
                "## 3. Check Results",
                "## 4. Reconciliation Detail",
                "## 5. Findings",
                "## 6. Error Rows",
                "## 7. Attestation")) {
            assertTrue(markdown.contains(heading), heading);
        }

        assertTrue(markdown.contains("2026-12-18T12:00:00Z"));
        assertTrue(markdown.contains("`FAIL`"));
        assertTrue(markdown.contains((String) asMap(asList(report.get("inputs")).get(0)).get("sha256")));
        assertTrue(markdown.contains("RECON_NOTIONAL_MISMATCH"));
        assertTrue(markdown.contains("| trades | 4 | notional_amount |"));
        assertTrue(markdown.contains("**trades:** rows 4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18"));
        assertTrue(markdown.contains("**summary:** none"));
        // 17 findings in the table.
        assertTrue(markdown.contains("| 17 | ERROR | RECON_NOTIONAL_MISMATCH |"));
    }

    @Test
    void test_markdown_pass_report_states_no_findings() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        String markdown = Reports.renderMarkdown(report);
        assertTrue(markdown.contains("`PASS`"));
        assertTrue(markdown.contains("No findings."));
        assertTrue(markdown.contains("7 matched, 0 unmatched"));
    }

    @Test
    void test_markdown_escapes_pipe_characters_in_cells() {
        ValidationResult result = runPair(
                List.of(tradeRow("currency", "US|D")), List.of(summaryRow()));
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        String markdown = Reports.renderMarkdown(report);
        assertTrue(markdown.contains("US\\|D"));
        assertFalse(markdown.contains("| US|D |"));
    }
}
