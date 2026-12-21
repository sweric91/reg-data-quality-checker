package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import java.math.BigInteger;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Ledger-to-summary reconciliation tests. */
class ReconciliationTest extends RegcheckTestCase {

    @Test
    void test_baseline_pair_reconciles() {
        Baseline baseline = baselinePair();
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertEquals("PASS", result.status());
        assertEquals("PASS", result.reconciliation().status());
        Map<String, Object> totals = result.reconciliation().totals();
        assertEquals(4, totals.get("trade_rows_total"));
        assertEquals(1, totals.get("trade_rows_excluded_status"));
        assertEquals(0, totals.get("trade_rows_excluded_error"));
        assertEquals(3, totals.get("ledger_trade_count"));
        assertEquals(BigInteger.valueOf(3), totals.get("summary_trade_count"));
        assertEquals("1700000.00", totals.get("ledger_total_notional"));
        assertEquals("1700000.00", totals.get("summary_total_notional"));
        assertEquals("85.50", totals.get("ledger_total_net_amount"));
        assertEquals(2, totals.get("matched_groups"));
    }

    @Test
    void test_count_mismatch() {
        Baseline baseline = baselinePair();
        baseline.summary().get(0).put("trade_count", "3");
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        List<Finding> findings = findingsFor(result, "RECON_COUNT_MISMATCH");
        assertEquals(1, findings.size());
        assertEquals("RATES-KRW/KRW", findings.get(0).value());
        assertEquals("FAIL", result.status());
        assertEquals("FAIL", result.reconciliation().status());
        assertEquals(List.of(), result.errorRows().get("trades"));
        assertEquals(List.of(), result.errorRows().get("summary"));
    }

    @Test
    void test_notional_mismatch_beyond_tolerance() {
        Baseline baseline = baselinePair();
        baseline.summary().get(0).put("total_notional", "1500000.02");
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        List<Finding> findings = findingsFor(result, "RECON_NOTIONAL_MISMATCH");
        assertEquals(1, findings.size());
        assertEquals("total_notional", findings.get(0).field());
        assertTrue(findings.get(0).message().contains("tolerance 0.01"));
    }

    @Test
    void test_difference_equal_to_tolerance_passes() {
        Baseline baseline = baselinePair();
        baseline.summary().get(0).put("total_notional", "1500000.01");
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertEquals("PASS", result.status());
        assertEquals("MATCHED", result.reconciliation().groups().get(0).get("status"));
    }

    @Test
    void test_net_mismatch_beyond_tolerance() {
        Baseline baseline = baselinePair();
        baseline.summary().get(1).put("total_net_amount", "25.49"); // diff 0.01 == tolerance
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertEquals("PASS", result.status());

        baseline.summary().get(1).put("total_net_amount", "25.48"); // diff 0.02 > tolerance
        result = runPair(baseline.trades(), baseline.summary());
        List<Finding> findings = findingsFor(result, "RECON_NET_MISMATCH");
        assertEquals(1, findings.size());
        assertEquals("FX-G10/USD", findings.get(0).value());
    }

    @Test
    void test_custom_tolerance() {
        Baseline baseline = baselinePair();
        baseline.summary().get(0).put("total_notional", "1500400.00"); // difference -400
        ValidationConfig config = ValidationConfig.fromDict(
                map("reconciliation_tolerance", "400"));
        ValidationResult result = runPair(baseline.trades(), baseline.summary(), config);
        assertEquals("PASS", result.status());

        config = ValidationConfig.fromDict(map("reconciliation_tolerance", "399.99"));
        result = runPair(baseline.trades(), baseline.summary(), config);
        assertEquals(1, findingsFor(result, "RECON_NOTIONAL_MISMATCH").size());
    }

    @Test
    void test_missing_in_summary() {
        Baseline baseline = baselinePair();
        List<Map<String, Object>> summary = new ArrayList<>(baseline.summary().subList(1, 2));
        ValidationResult result = runPair(baseline.trades(), summary);
        List<Finding> findings = findingsFor(result, "RECON_MISSING_IN_SUMMARY");
        assertEquals(1, findings.size());
        assertEquals("RATES-KRW/KRW", findings.get(0).value());
        Map<String, Object> group = null;
        for (Map<String, Object> candidate : result.reconciliation().groups()) {
            if ("RATES-KRW".equals(candidate.get("portfolio"))) {
                group = candidate;
                break;
            }
        }
        assertEquals("MISSING_IN_SUMMARY", group.get("status"));
        assertNull(group.get("summary_trade_count"));
        assertEquals(2, group.get("ledger_trade_count"));
    }

    @Test
    void test_missing_in_ledger() {
        Baseline baseline = baselinePair();
        baseline.summary().add(summaryRow(
                "portfolio", "CREDIT-APAC",
                "currency", "USD",
                "trade_count", "1",
                "total_notional", "100.00",
                "total_net_amount", "1.00"));
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        List<Finding> findings = findingsFor(result, "RECON_MISSING_IN_LEDGER");
        assertEquals(1, findings.size());
        assertEquals("CREDIT-APAC/USD", findings.get(0).value());
        assertTrue(findings.get(0).message().contains("row 3"));
    }

    @Test
    void test_cancelled_trades_are_excluded_from_aggregation() {
        Baseline baseline = baselinePair();
        // If the cancelled trade were included, the KRW totals would not match.
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertEquals("PASS", result.status());
        Map<String, Object> krw = null;
        for (Map<String, Object> candidate : result.reconciliation().groups()) {
            if ("RATES-KRW".equals(candidate.get("portfolio"))) {
                krw = candidate;
                break;
            }
        }
        assertEquals(2, krw.get("ledger_trade_count"));
        assertEquals("1500000.00", krw.get("ledger_total_notional"));
    }

    @Test
    void test_including_cancelled_trade_in_summary_is_a_mismatch() {
        Baseline baseline = baselinePair();
        baseline.summary().get(0).put("trade_count", "3");
        baseline.summary().get(0).put("total_notional", "2499999.00");
        baseline.summary().get(0).put("total_net_amount", "1059.00");
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertTrue(rules(result).contains("RECON_COUNT_MISMATCH"));
    }

    @Test
    void test_rows_with_errors_are_excluded_from_reconciliation() {
        Baseline baseline = baselinePair();
        baseline.trades().get(2).put("notional_amount", "bad"); // FX-G10/USD row becomes invalid
        ValidationResult result = runPair(baseline.trades(), baseline.summary());
        assertEquals(List.of(3), result.errorRows().get("trades"));
        assertTrue(rules(result).contains("TYPE_INVALID_DECIMAL"));
        assertTrue(rules(result).contains("RECON_MISSING_IN_LEDGER"));
        assertEquals(1, result.reconciliation().totals().get("trade_rows_excluded_error"));
        assertEquals(2, result.reconciliation().totals().get("ledger_trade_count"));
    }

    @Test
    void test_empty_ledger_and_empty_summary_produce_no_missing_findings() {
        ValidationResult result = runPair(List.of(), List.of());
        long emptyCount = rules(result).stream().filter("SCHEMA_EMPTY_DATASET"::equals).count();
        assertEquals(2, emptyCount);
        assertEquals(List.of(), result.reconciliation().groups());
    }
}
