package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Command-line interface tests. */
class CliTest extends RegcheckTestCase {

    @Test
    void test_clean_sample_exits_zero_and_writes_reports() {
        Path outDir = tmp.resolve("out_clean");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString());
        assertEquals(0, cli.code());
        assertTrue(cli.stdout().contains("Overall status: PASS"));
        assertTrue(cli.stdout().contains("reconciliation: 7/7 groups matched"));
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("PASS", report.get("overall_status"));
        assertTrue(Files.isRegularFile(outDir.resolve("audit_report.md")));
    }

    @Test
    void test_failing_sample_exits_one() {
        Path outDir = tmp.resolve("out_failing");
        CliResult cli = invokeCli(
                "--trades", FAILING_TRADES.toString(),
                "--summary", FAILING_SUMMARY.toString(),
                "--out-dir", outDir.toString());
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("Overall status: FAIL"));
        assertTrue(cli.stdout().contains("... and 7 more"));
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("FAIL", report.get("overall_status"));
        assertEquals(16, ((Number) asMap(report.get("counts")).get("errors")).intValue());
    }

    @Test
    void test_missing_input_file_exits_two() {
        CliResult cli = invokeCli(
                "--trades", tmp.resolve("missing.csv").toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", tmp.resolve("out").toString());
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("regcheck: error:"));
    }

    @Test
    void test_invalid_threshold_configuration_exits_two() {
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", tmp.resolve("out").toString(),
                "--date-from", "2030-01-01",
                "--date-to", "2020-01-01");
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("invalid configuration"));
    }

    @Test
    void test_bad_decimal_argument_exits_two() {
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--max-notional", "abc");
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("regcheck: error:"));
    }

    @Test
    void test_fail_on_warning_flag() {
        Path trades = writeCsv("trades.csv", TRADE_HEADER,
                List.of(tradeRow("net_amount", "100.123")));
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER,
                List.of(summaryRow("total_net_amount", "100.12")));
        String[] baseArgs = {
                "--trades", trades.toString(),
                "--summary", summary.toString(),
                "--out-dir", tmp.resolve("out_warn").toString()
        };

        CliResult cli = invokeCli(baseArgs);
        assertEquals(0, cli.code());
        assertTrue(cli.stdout().contains("Overall status: PASS_WITH_WARNINGS"));

        String[] withFlag = new String[baseArgs.length + 1];
        System.arraycopy(baseArgs, 0, withFlag, 0, baseArgs.length);
        withFlag[baseArgs.length] = "--fail-on-warning";
        cli = invokeCli(withFlag);
        assertEquals(1, cli.code());
    }

    @Test
    void test_timestamp_override_is_written_to_reports() {
        Path outDir = tmp.resolve("out_ts");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--timestamp", "2026-01-02T03:04:05Z");
        assertEquals(0, cli.code());
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("2026-01-02T03:04:05Z", report.get("generated_at_utc"));
    }

    @Test
    void test_quiet_suppresses_console_output() {
        Path outDir = tmp.resolve("out_quiet");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--quiet");
        assertEquals(0, cli.code());
        assertEquals("", cli.stdout());
        assertEquals("", cli.stderr());
        assertTrue(Files.isRegularFile(outDir.resolve("audit_report.md")));
    }

    @Test
    void test_custom_thresholds_via_cli() {
        Path trades = writeCsv("trades.csv", TRADE_HEADER,
                List.of(tradeRow("notional_amount", "500000.00")));
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER,
                List.of(summaryRow("total_notional", "500000.00")));
        Path outDir = tmp.resolve("out_threshold");
        CliResult cli = invokeCli(
                "--trades", trades.toString(),
                "--summary", summary.toString(),
                "--out-dir", outDir.toString(),
                "--max-notional", "100000");
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("AMOUNT_THRESHOLD_EXCEEDED"));
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("100000", asMap(report.get("parameters")).get("max_notional"));
    }

    @Test
    void test_allowed_currencies_via_cli() {
        Path outDir = tmp.resolve("out_currencies");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--allowed-currencies", "USD,EUR");
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("CURRENCY_INVALID"));
    }

    @Test
    void test_version_flag() {
        CliResult cli = invokeCli("--version");
        assertEquals(0, cli.code());
        assertTrue(cli.stdout().contains("regcheck " + RegCheck.VERSION));
    }

    @Test
    void test_module_entry_point_runs_as_subprocess() throws IOException, InterruptedException {
        Path outDir = tmp.resolve("out_subprocess");
        Path classes = Files.isDirectory(PROJECT_ROOT.resolve("out/classes"))
                ? PROJECT_ROOT.resolve("out/classes")
                : PROJECT_ROOT.resolve("target/classes");
        Path javaBin = Path.of(System.getProperty("java.home"), "bin", "java");
        ProcessBuilder builder = new ProcessBuilder(
                javaBin.toString(),
                "-cp", classes.toString(),
                "com.regcheck.Main",
                "--trades", "sample_data/trades.csv",
                "--summary", "sample_data/summary.csv",
                "--out-dir", outDir.toString());
        builder.directory(PROJECT_ROOT.toFile());
        builder.redirectErrorStream(true);
        Process process = builder.start();
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        int returnCode = process.waitFor();
        assertEquals(0, returnCode, output);
        assertTrue(output.contains("Overall status: PASS"), output);
        assertTrue(Files.isRegularFile(outDir.resolve("audit_report.json")));
        assertTrue(Files.isRegularFile(outDir.resolve("audit_report.md")));
    }
}
