package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.config.ConfigLoader;
import com.regcheck.json.Json;
import com.regcheck.model.ConfigException;
import com.regcheck.model.ValidationConfig;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** External configuration profile (--config) tests. */
class ConfigProfileTest extends RegcheckTestCase {

    private Path writeConfig(Object payload) {
        return writeRaw("profile.json", Json.pretty(payload));
    }

    @Test
    void test_empty_profile_equals_default_config() {
        Path path = writeConfig(new LinkedHashMap<String, Object>());
        assertEquals(new ValidationConfig().toDict(), ConfigLoader.loadConfigFile(path.toString()).toDict());
        assertEquals(new ValidationConfig(), ConfigLoader.parseConfigText("{}"));
    }

    @Test
    void test_config_from_dict_round_trip() {
        Map<String, Object> payload = map(
                "date_from", "2026-01-01",
                "date_to", "2026-12-31",
                "min_notional", "1.00",
                "max_notional", "500000",
                "max_abs_net_amount", "25000",
                "allowed_currencies", List.of("USD", "KRW"),
                "allowed_instruments", List.of("IRS"),
                "allowed_statuses", List.of("ACTIVE"),
                "excluded_statuses", List.of(),
                "reconciliation_tolerance", "0.50",
                "max_decimal_places", 3);
        ValidationConfig config = ValidationConfig.fromDict(payload);
        assertEquals(config, ValidationConfig.fromDict(config.toDict()));
        assertEquals(new ValidationConfig(), ValidationConfig.fromDict(new LinkedHashMap<>()));
    }

    @Test
    void test_profile_via_cli_injects_thresholds_and_tolerance() {
        Path configPath = writeConfig(map(
                "max_notional", "500000",
                "allowed_currencies", List.of("USD"),
                "reconciliation_tolerance", "0.50"));
        Path trades = writeCsv("trades.csv", TRADE_HEADER, List.of(
                tradeRow("currency", "USD", "notional_amount", "600000.00", "net_amount", "10.00")));
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(
                summaryRow("currency", "USD", "total_notional", "600000.00",
                        "total_net_amount", "10.00")));
        Path outDir = tmp.resolve("out_profile");
        CliResult cli = invokeCli(
                "--trades", trades.toString(),
                "--summary", summary.toString(),
                "--out-dir", outDir.toString(),
                "--config", configPath.toString());
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("AMOUNT_THRESHOLD_EXCEEDED"));
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        Map<String, Object> parameters = asMap(report.get("parameters"));
        assertEquals("500000", parameters.get("max_notional"));
        assertEquals(List.of("USD"), parameters.get("allowed_currencies"));
        assertEquals("0.50", parameters.get("reconciliation_tolerance"));
    }

    @Test
    void test_cli_flag_overrides_profile_value() {
        Path configPath = writeConfig(map("max_notional", "500000"));
        Path trades = writeCsv("trades.csv", TRADE_HEADER, List.of(
                tradeRow("currency", "USD", "notional_amount", "600000.00", "net_amount", "10.00")));
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(
                summaryRow("currency", "USD", "total_notional", "600000.00",
                        "total_net_amount", "10.00")));
        Path outDir = tmp.resolve("out_override");
        CliResult cli = invokeCli(
                "--trades", trades.toString(),
                "--summary", summary.toString(),
                "--out-dir", outDir.toString(),
                "--config", configPath.toString(),
                "--max-notional", "10000000");
        assertEquals(0, cli.code());
        Map<String, Object> report = readJson(outDir.resolve("audit_report.json"));
        assertEquals("10000000", asMap(report.get("parameters")).get("max_notional"));
    }

    @Test
    void test_profile_without_config_is_identity() {
        Path outPlain = tmp.resolve("out_plain");
        Path outProfile = tmp.resolve("out_profile_empty");
        Path configPath = writeConfig(new LinkedHashMap<String, Object>());
        String[] base = {
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--timestamp", "2026-01-02T03:04:05Z"
        };
        CliResult r1 = invokeCli(concat(base, "--out-dir", outPlain.toString(), "--quiet"));
        CliResult r2 = invokeCli(concat(base, "--out-dir", outProfile.toString(),
                "--config", configPath.toString(), "--quiet"));
        assertEquals(0, r1.code());
        assertEquals(0, r2.code());
        Map<String, Object> reportPlain = readJson(outPlain.resolve("audit_report.json"));
        Map<String, Object> reportProfile = readJson(outProfile.resolve("audit_report.json"));
        assertEquals(Json.canonical(reportPlain), Json.canonical(reportProfile));
    }

    private static String[] concat(String[] base, String... extra) {
        String[] out = new String[base.length + extra.length];
        System.arraycopy(base, 0, out, 0, base.length);
        System.arraycopy(extra, 0, out, base.length, extra.length);
        return out;
    }

    @Test
    void test_new_cli_domain_and_precision_flags() {
        Path outDir = tmp.resolve("out_new_flags");
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir.toString(),
                "--max-decimal-places", "1");
        assertEquals(0, cli.code());
        assertTrue(cli.stdout().contains("Overall status: PASS_WITH_WARNINGS"));

        Path outDir2 = tmp.resolve("out_empty_excluded");
        cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", outDir2.toString(),
                "--excluded-statuses", "");
        assertEquals(1, cli.code());
        assertTrue(cli.stdout().contains("RECON_COUNT_MISMATCH"));
    }

    @Test
    void test_invalid_profiles_are_rejected() {
        List<Map<String, Object>> cases = List.of(
                map("unknown_key", 1),
                map("date_from", "2026/01/01"),
                map("min_notional", "NaN"),
                map("allowed_currencies", List.of()),
                map("allowed_currencies", "USD,EUR"),
                map("reconciliation_tolerance", "-1"),
                map("max_decimal_places", -1),
                map("date_from", "2030-01-01", "date_to", "2020-01-01"),
                map("min_notional", "100", "max_notional", "10"),
                map("allowed_statuses", List.of("")),
                map("max_abs_net_amount", true));
        for (Map<String, Object> payload : cases) {
            assertThrows(ConfigException.class, () -> ValidationConfig.fromDict(payload),
                    "payload=" + payload);
        }
    }

    @Test
    void test_malformed_config_files_exit_two() {
        Path badJson = writeRaw("bad_profile.json", "{not json");
        Path nonObject = writeRaw("list_profile.json", "[1, 2]");
        for (Path path : List.of(badJson, nonObject, tmp.resolve("missing.json"))) {
            CliResult cli = invokeCli(
                    "--trades", CLEAN_TRADES.toString(),
                    "--summary", CLEAN_SUMMARY.toString(),
                    "--out-dir", tmp.resolve("out_bad_cfg").toString(),
                    "--config", path.toString());
            assertEquals(2, cli.code(), "path=" + path);
            assertTrue(cli.stderr().contains("regcheck: error: invalid configuration"));
        }
    }

    @Test
    void test_unknown_profile_key_via_cli_exits_two() {
        Path path = writeConfig(map("max_notional", "10", "bogus", 1));
        CliResult cli = invokeCli(
                "--trades", CLEAN_TRADES.toString(),
                "--summary", CLEAN_SUMMARY.toString(),
                "--out-dir", tmp.resolve("out_unknown").toString(),
                "--config", path.toString());
        assertEquals(2, cli.code());
        assertTrue(cli.stderr().contains("unknown configuration key"));
    }
}
