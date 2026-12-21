package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.config.ConfigLoader;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;

/** The three shipped regulatory profiles load, enforce and run via --config. */
class RegulatoryProfileTest extends RegcheckTestCase {

    static final List<String> REGULATORY_PROFILES = List.of(
            "otc_trade_reporting.json",
            "ifrs9_ledger_recon.json",
            "internal_control_sox.json");

    private Path profilePath(String name) {
        return CONFIG_DIR.resolve(name);
    }

    @Test
    void test_shipped_profile_set_is_exactly_the_three_regulatory_profiles() throws IOException {
        List<String> shipped = new ArrayList<>();
        try (Stream<Path> stream = Files.list(CONFIG_DIR)) {
            for (Path path : stream.toList()) {
                if (path.getFileName().toString().endsWith(".json")) {
                    shipped.add(path.getFileName().toString());
                }
            }
        }
        shipped.sort(null);
        List<String> expected = new ArrayList<>(REGULATORY_PROFILES);
        expected.sort(null);
        assertEquals(expected, shipped);
    }

    @Test
    void test_every_profile_loads_into_validation_config_without_error() throws IOException {
        for (String name : REGULATORY_PROFILES) {
            Path path = profilePath(name);
            ValidationConfig config = ConfigLoader.loadConfigFile(path.toString());
            assertEquals(config, ValidationConfig.fromDict(config.toDict()), name);
            String text = Files.readString(path);
            assertEquals(config, ConfigLoader.parseConfigText(text), name);
            // A full explicit profile: every schema key present and nothing else.
            Map<String, Object> payload = readJson(path);
            assertEquals(new ValidationConfig().toDict().keySet(), payload.keySet(), name);
        }
    }

    @Test
    void test_otc_reporting_profile_is_strict_on_domains_and_scale() {
        ValidationConfig config = ConfigLoader.loadConfigFile(
                profilePath("otc_trade_reporting.json").toString());
        ValidationConfig defaults = new ValidationConfig();
        assertEquals(2, config.maxDecimalPlaces());
        assertTrue(config.reconciliationTolerance().compareTo(new BigDecimal("0.01")) == 0);
        assertTrue(defaults.allowedCurrencies().containsAll(config.allowedCurrencies()));
        assertTrue(config.allowedCurrencies().size() < defaults.allowedCurrencies().size());
        assertFalse(config.allowedCurrencies().contains("CNY"));
        assertFalse(config.allowedCurrencies().contains("HKD"));
        assertEquals(
                Set.of("CDS", "FX_FORWARD", "FX_SWAP", "IRS"),
                new HashSet<>(config.allowedInstruments()));
        assertFalse(config.allowedInstruments().contains("BOND"));
        assertTrue(config.minNotional().compareTo(new BigDecimal("100000.00")) == 0);
        assertTrue(config.maxNotional().compareTo(new BigDecimal("10000000000.00")) == 0);
    }

    @Test
    void test_ifrs9_profile_requires_zero_tolerance_tie_out() {
        ValidationConfig config = ConfigLoader.loadConfigFile(
                profilePath("ifrs9_ledger_recon.json").toString());
        assertEquals(0, config.reconciliationTolerance().compareTo(new BigDecimal("0.00")));
        assertEquals(2, config.maxDecimalPlaces());
        assertEquals(new ValidationConfig().allowedCurrencies(), config.allowedCurrencies());
        assertEquals(new ValidationConfig().allowedInstruments(), config.allowedInstruments());
    }

    @Test
    void test_sox_profile_tightens_thresholds_and_tolerance() {
        ValidationConfig config = ConfigLoader.loadConfigFile(
                profilePath("internal_control_sox.json").toString());
        ValidationConfig defaults = new ValidationConfig();
        assertEquals(0, config.reconciliationTolerance().compareTo(new BigDecimal("0.00")));
        assertTrue(config.maxNotional().compareTo(defaults.maxNotional()) < 0);
        assertTrue(config.maxAbsNetAmount().compareTo(defaults.maxAbsNetAmount()) < 0);
        assertTrue(config.minNotional().compareTo(defaults.minNotional()) > 0);
        assertEquals(2, config.maxDecimalPlaces());
    }

    @Test
    void test_every_profile_runs_via_cli_on_clean_and_failing_samples() {
        for (String name : REGULATORY_PROFILES) {
            Path configPath = profilePath(name);
            Path cleanOut = tmp.resolve("out_" + name + "_clean");
            CliResult clean = invokeCli(
                    "--trades", CLEAN_TRADES.toString(),
                    "--summary", CLEAN_SUMMARY.toString(),
                    "--config", configPath.toString(),
                    "--out-dir", cleanOut.toString(),
                    "--timestamp", "2026-01-02T03:04:05Z",
                    "--quiet");
            assertEquals(0, clean.code(), name + ": " + clean.stderr() + clean.stdout());
            Map<String, Object> report = readJson(cleanOut.resolve("audit_report.json"));
            assertEquals("PASS", report.get("overall_status"), name);
            assertEquals(
                    com.regcheck.json.Json.canonical(
                            ConfigLoader.loadConfigFile(configPath.toString()).toDict()),
                    com.regcheck.json.Json.canonical(report.get("parameters")), name);
            CliResult verify = invokeCli(
                    "--verify-report", cleanOut.resolve("audit_report.json").toString());
            assertEquals(0, verify.code(), name);
            assertTrue(verify.stdout().contains("Integrity: VALID"), name);

            Path failingOut = tmp.resolve("out_" + name + "_failing");
            CliResult failing = invokeCli(
                    "--trades", FAILING_TRADES.toString(),
                    "--summary", FAILING_SUMMARY.toString(),
                    "--config", configPath.toString(),
                    "--out-dir", failingOut.toString(),
                    "--quiet");
            assertEquals(1, failing.code(), name);
            Map<String, Object> failingReport = readJson(failingOut.resolve("audit_report.json"));
            assertEquals("FAIL", failingReport.get("overall_status"), name);
        }
    }

    @Test
    void test_ifrs9_zero_tolerance_flags_one_cent_break_that_default_tolerance_accepts() {
        List<Map<String, Object>> trades = List.of(
                tradeRow("notional_amount", "1000000.00", "net_amount", "100.00"));
        List<Map<String, Object>> summary = List.of(
                summaryRow("total_notional", "1000000.01", "total_net_amount", "100.00"));
        ValidationResult defaultResult = runPair(trades, summary);
        // Difference 0.01 is equal to the default tolerance and passes.
        assertEquals("PASS", defaultResult.status());
        ValidationConfig profile = ConfigLoader.loadConfigFile(
                profilePath("ifrs9_ledger_recon.json").toString());
        ValidationResult strictResult = runPair(trades, summary, profile);
        assertEquals("FAIL", strictResult.status());
        List<Finding> findings = findingsFor(strictResult, "RECON_NOTIONAL_MISMATCH");
        assertEquals(1, findings.size());
        assertTrue(findings.get(0).message().contains("tolerance 0.00"));
    }

    @Test
    void test_otc_profile_rejects_instrument_and_currency_outside_its_allow_list() {
        ValidationConfig profile = ConfigLoader.loadConfigFile(
                profilePath("otc_trade_reporting.json").toString());
        Map<String, Object> bondTrade = tradeRow(
                "instrument_type", "BOND",
                "currency", "USD",
                "notional_amount", "1000000.00",
                "net_amount", "10.00");
        Map<String, Object> bondSummary = summaryRow(
                "currency", "USD", "total_notional", "1000000.00", "total_net_amount", "10.00");
        assertEquals("PASS", runPair(List.of(bondTrade), List.of(bondSummary)).status());
        ValidationResult result = runPair(List.of(bondTrade), List.of(bondSummary), profile);
        assertEquals("FAIL", result.status());
        assertEquals(1, findingsFor(result, "INSTRUMENT_INVALID").size());

        Map<String, Object> cnyTrade = tradeRow(
                "currency", "CNY",
                "instrument_type", "IRS",
                "notional_amount", "1000000.00",
                "net_amount", "10.00");
        Map<String, Object> cnySummary = summaryRow(
                "currency", "CNY", "total_notional", "1000000.00", "total_net_amount", "10.00");
        assertEquals("PASS", runPair(List.of(cnyTrade), List.of(cnySummary)).status());
        result = runPair(List.of(cnyTrade), List.of(cnySummary), profile);
        assertEquals("FAIL", result.status());
        Set<String> datasets = new HashSet<>();
        for (Finding finding : findingsFor(result, "CURRENCY_INVALID")) {
            datasets.add(finding.dataset());
        }
        assertEquals(Set.of("trades", "summary"), datasets);
    }

    @Test
    void test_sox_profile_flags_amounts_above_its_tightened_caps() {
        ValidationConfig profile = ConfigLoader.loadConfigFile(
                profilePath("internal_control_sox.json").toString());
        Map<String, Object> bigNotionalTrade = tradeRow(
                "notional_amount", "8500000000.00", "net_amount", "100.00");
        Map<String, Object> bigNotionalSummary = summaryRow(
                "total_notional", "8500000000.00", "total_net_amount", "100.00");
        assertEquals("PASS", runPair(List.of(bigNotionalTrade), List.of(bigNotionalSummary)).status());
        ValidationResult result = runPair(
                List.of(bigNotionalTrade), List.of(bigNotionalSummary), profile);
        assertEquals("FAIL", result.status());
        assertEquals(1, findingsFor(result, "AMOUNT_THRESHOLD_EXCEEDED").size());

        Map<String, Object> bigNetTrade = tradeRow(
                "notional_amount", "1000000.00", "net_amount", "26000000.00");
        Map<String, Object> bigNetSummary = summaryRow(
                "total_notional", "1000000.00", "total_net_amount", "26000000.00");
        assertEquals("PASS", runPair(List.of(bigNetTrade), List.of(bigNetSummary)).status());
        result = runPair(List.of(bigNetTrade), List.of(bigNetSummary), profile);
        assertEquals("FAIL", result.status());
        assertEquals(1, findingsFor(result, "NET_AMOUNT_THRESHOLD_EXCEEDED").size());
    }
}
