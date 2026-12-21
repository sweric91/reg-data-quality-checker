package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.json.Json;
import com.regcheck.model.ValidationResult;
import com.regcheck.report.ReportVerification;
import com.regcheck.report.Reports;
import com.regcheck.validator.Validator;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Report integrity hash and --verify-report tests. */
class ReportIntegrityTest extends RegcheckTestCase {

    static final Instant FIXED_TIME = Instant.parse("2026-12-18T12:00:00Z");

    @Test
    void test_report_contains_deterministic_sha256() {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        Map<String, Object> first = Reports.buildReport(result, FIXED_TIME);
        Map<String, Object> second = Reports.buildReport(result, FIXED_TIME);
        String firstHash = (String) first.get(Reports.REPORT_HASH_FIELD);
        assertEquals(firstHash, second.get(Reports.REPORT_HASH_FIELD));
        assertTrue(firstHash.matches("^[0-9a-f]{64}$"));
        assertEquals(Reports.computeReportSha256(first), firstHash);
        assertTrue(Reports.verifyReportDict(first, "<memory>", false, null).valid());
    }

    @Test
    void test_markdown_attestation_includes_report_hash() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        String markdown = Reports.renderMarkdown(report);
        assertTrue(markdown.contains((String) report.get(Reports.REPORT_HASH_FIELD)));
        assertTrue(markdown.contains("report_sha256"));
        assertTrue(markdown.contains("--verify-report"));
    }

    @Test
    void test_input_fingerprint_cross_check_statuses() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        Map<String, Object> report = Reports.buildReport(result, FIXED_TIME);
        ReportVerification verification = Reports.verifyReportDict(
                report, "<memory>", true, PROJECT_ROOT);
        assertTrue(verification.valid());
        List<String> statuses = new ArrayList<>();
        for (var check : verification.inputs()) {
            statuses.add(check.status());
        }
        assertEquals(List.of("MATCH", "MATCH"), statuses);
    }

    @Test
    void test_cli_verify_report_round_trip_and_tamper() throws Exception {
        Path outDir = tmp.resolve("out_verify");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--timestamp", "2026-12-18T12:00:00Z",
                "--quiet");
        assertEquals(0, cli.code());
        Path reportPath = outDir.resolve("audit_report.json");
        ReportVerification verification = Reports.verifyReportFile(reportPath.toString(), true);
        assertTrue(verification.valid());

        cli = invokeCli("--verify-report", reportPath.toString());
        assertEquals(0, cli.code());
        assertTrue(cli.stdout().contains("Integrity: VALID"));

        Map<String, Object> payload = readJson(reportPath);
        asMap(asMap(payload.get("reconciliation")).get("totals"))
                .put("ledger_total_notional", "1.00");
        Files.writeString(reportPath, Json.pretty(payload));
        cli = invokeCli("--verify-report", reportPath.toString());
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("Integrity: INVALID"));
    }

    @Test
    void test_verify_report_missing_trades_without_verify_flag_exits_two() {
        CliResult cli = invokeCli("--summary", CLEAN_SUMMARY.toString());
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("regcheck: error:"));
    }
}
