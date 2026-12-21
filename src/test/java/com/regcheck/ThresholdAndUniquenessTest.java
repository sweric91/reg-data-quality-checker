package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.model.ConfigException;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Threshold/precision validation and uniqueness validation tests. */
class ThresholdAndUniquenessTest extends RegcheckTestCase {

    // ==========================================================================
    // 5. Threshold and precision validation
    // ==========================================================================

    @Test
    void test_date_outside_default_window() {
        for (String badDate : List.of("2019-12-31", "2031-01-01")) {
            ValidationResult result = runPair(
                    List.of(tradeRow("trade_date", badDate)), List.of(summaryRow()));
            List<Finding> findings = findingsFor(result, "DATE_OUT_OF_RANGE");
            assertEquals(1, findings.size(), "date=" + badDate);
            assertEquals(badDate, findings.get(0).value());
        }
    }

    @Test
    void test_date_window_boundaries_are_inclusive() {
        ValidationResult result = runPair(
                List.of(tradeRow("trade_date", "2020-01-01")), List.of(summaryRow()));
        assertEquals("PASS", result.status());
        result = runPair(
                List.of(tradeRow("trade_date", "2030-12-31")), List.of(summaryRow()));
        assertEquals("PASS", result.status());
    }

    @Test
    void test_custom_date_window() {
        ValidationConfig config = ValidationConfig.fromDict(
                map("date_from", "2026-01-01", "date_to", "2026-12-31"));
        ValidationResult result = runPair(
                List.of(tradeRow("trade_date", "2025-12-31")), List.of(summaryRow()), config);
        assertEquals(1, findingsFor(result, "DATE_OUT_OF_RANGE").size());
    }

    @Test
    void test_notional_must_be_positive() {
        for (String badValue : List.of("0", "0.00", "-15000000.00", "0.001")) {
            ValidationResult result = runPair(
                    List.of(tradeRow("notional_amount", badValue)), List.of(summaryRow()));
            List<Finding> findings = findingsFor(result, "AMOUNT_NOT_POSITIVE");
            assertEquals(1, findings.size(), "notional=" + badValue);
            assertEquals("notional_amount", findings.get(0).field());
        }
    }

    @Test
    void test_notional_at_minimum_boundary_passes() {
        ValidationResult result = runPair(
                List.of(tradeRow("notional_amount", "0.01")),
                List.of(summaryRow("total_notional", "0.01")));
        assertEquals("PASS", result.status());
    }

    @Test
    void test_notional_threshold_exceeded() {
        ValidationResult result = runPair(
                List.of(tradeRow("notional_amount", "10000000000.01")),
                List.of(summaryRow()));
        assertEquals(1, findingsFor(result, "AMOUNT_THRESHOLD_EXCEEDED").size());
    }

    @Test
    void test_notional_at_maximum_boundary_passes() {
        ValidationResult result = runPair(
                List.of(tradeRow("notional_amount", "10000000000.00")),
                List.of(summaryRow("total_notional", "10000000000.00")));
        assertEquals("PASS", result.status());
    }

    @Test
    void test_custom_notional_threshold() {
        ValidationConfig config = ValidationConfig.fromDict(map("max_notional", "500000"));
        ValidationResult result = runPair(
                List.of(tradeRow("notional_amount", "500000.01")), List.of(summaryRow()), config);
        assertEquals(1, findingsFor(result, "AMOUNT_THRESHOLD_EXCEEDED").size());
    }

    @Test
    void test_net_amount_threshold_exceeded_for_negative_value() {
        ValidationResult result = runPair(
                List.of(tradeRow("net_amount", "-1000000000.01")), List.of(summaryRow()));
        List<Finding> findings = findingsFor(result, "NET_AMOUNT_THRESHOLD_EXCEEDED");
        assertEquals(1, findings.size());
        assertEquals("net_amount", findings.get(0).field());
    }

    @Test
    void test_net_amount_at_boundary_passes() {
        ValidationResult result = runPair(
                List.of(tradeRow("net_amount", "-1000000000.00")),
                List.of(summaryRow("total_net_amount", "-1000000000.00")));
        assertEquals("PASS", result.status());
    }

    @Test
    void test_precision_warning_does_not_fail_validation() {
        ValidationResult result = runPair(
                List.of(tradeRow("net_amount", "100.123")),
                List.of(summaryRow("total_net_amount", "100.12")));
        assertEquals("PASS_WITH_WARNINGS", result.status());
        assertEquals(0, result.errorCount());
        assertEquals(1, result.warningCount());
        Finding warning = findingsFor(result, "AMOUNT_PRECISION").get(0);
        assertEquals("WARNING", warning.severity());
        assertEquals("net_amount", warning.field());
        assertEquals(1, warning.row());
        // Difference of 0.003 stays within the 0.01 reconciliation tolerance.
        assertEquals("MATCHED", result.reconciliation().groups().get(0).get("status"));
    }

    @Test
    void test_summary_precision_warning() {
        ValidationResult result = runPair(
                List.of(tradeRow("net_amount", "100.12")),
                List.of(summaryRow("total_net_amount", "100.120")));
        List<Finding> warnings = findingsFor(result, "AMOUNT_PRECISION");
        List<String> observed = new ArrayList<>();
        for (Finding finding : warnings) {
            observed.add(finding.dataset() + "/" + finding.field());
        }
        assertEquals(List.of("summary/total_net_amount"), observed);
    }

    @Test
    void test_three_decimal_place_notional_warning() {
        ValidationResult result = runPair(
                List.of(tradeRow("notional_amount", "1000.500")),
                List.of(summaryRow("total_notional", "1000.50")));
        assertEquals("PASS_WITH_WARNINGS", result.status());
        assertEquals(1, findingsFor(result, "AMOUNT_PRECISION").size());
    }

    @Test
    void test_invalid_config_raises_value_error() {
        assertThrows(ConfigException.class, () -> ValidationConfig.fromDict(
                map("date_from", "2030-01-01", "date_to", "2020-01-01")));
        assertThrows(ConfigException.class, () -> ValidationConfig.fromDict(
                map("min_notional", "100", "max_notional", "10")));
        assertThrows(ConfigException.class, () -> ValidationConfig.fromDict(
                map("reconciliation_tolerance", "-1")));
    }

    // ==========================================================================
    // 6. Uniqueness validation
    // ==========================================================================

    @Test
    void test_duplicate_trade_id_reported_on_later_row() {
        List<Map<String, Object>> trades = List.of(
                tradeRow("trade_id", "TR-DUP", "notional_amount", "1000000.00"),
                tradeRow("trade_id", "TR-DUP", "notional_amount", "1000000.00"));
        List<Map<String, Object>> summary = List.of(
                summaryRow("trade_count", "2", "total_notional", "2000000.00",
                        "total_net_amount", "200.00"));
        ValidationResult result = runPair(trades, summary);
        List<Finding> findings = findingsFor(result, "DUPLICATE_TRADE_ID");
        assertEquals(1, findings.size());
        assertEquals(2, findings.get(0).row());
        assertEquals("TR-DUP", findings.get(0).value());
        assertTrue(findings.get(0).message().contains("row 1"));
        // The duplicate row is excluded from reconciliation; only row 1 remains.
        assertEquals(List.of(2), result.errorRows().get("trades"));
        assertTrue(rules(result).contains("RECON_COUNT_MISMATCH"));
    }

    @Test
    void test_distinct_trade_ids_pass() {
        List<Map<String, Object>> trades = List.of(
                tradeRow("trade_id", "TR-1", "notional_amount", "500000.00",
                        "net_amount", "60.00"),
                tradeRow("trade_id", "TR-2", "notional_amount", "500000.00",
                        "net_amount", "40.00"));
        ValidationResult result = runPair(trades, List.of(
                summaryRow("trade_count", "2", "total_notional", "1000000.00",
                        "total_net_amount", "100.00")));
        assertEquals("PASS", result.status());
    }

    @Test
    void test_duplicate_summary_key_reported() {
        List<Map<String, Object>> summary = List.of(summaryRow(), summaryRow());
        ValidationResult result = runPair(List.of(tradeRow()), summary);
        List<Finding> findings = findingsFor(result, "DUPLICATE_SUMMARY_KEY");
        assertEquals(1, findings.size());
        assertEquals(2, findings.get(0).row());
        assertEquals("summary", findings.get(0).dataset());
        assertTrue(findings.get(0).message().contains("row 1"));
    }

    @Test
    void test_same_summary_key_different_currency_is_allowed() {
        List<Map<String, Object>> trades = List.of(
                tradeRow("trade_id", "TR-1", "currency", "KRW",
                        "notional_amount", "1000000.00", "net_amount", "100.00"),
                tradeRow("trade_id", "TR-2", "currency", "USD",
                        "notional_amount", "2000.00", "net_amount", "2.00"));
        List<Map<String, Object>> summary = List.of(
                summaryRow("currency", "KRW", "trade_count", "1",
                        "total_notional", "1000000.00", "total_net_amount", "100.00"),
                summaryRow("currency", "USD", "trade_count", "1",
                        "total_notional", "2000.00", "total_net_amount", "2.00"));
        ValidationResult result = runPair(trades, summary);
        assertEquals("PASS", result.status());
    }
}
