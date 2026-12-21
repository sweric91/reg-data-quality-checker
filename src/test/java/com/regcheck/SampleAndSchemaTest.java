package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.model.Finding;
import com.regcheck.model.ValidationResult;
import com.regcheck.validator.Validator;
import java.math.BigInteger;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.jupiter.api.Test;

/** Sample dataset expectations and schema validation tests. */
class SampleAndSchemaTest extends RegcheckTestCase {

    // ==========================================================================
    // 1. Sample datasets shipped with the repository
    // ==========================================================================

    @Test
    void test_clean_sample_passes() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        assertEquals("PASS", result.status());
        assertEquals(List.of(), result.findings());
        assertEquals(0, result.errorCount());
        assertEquals(0, result.warningCount());
        assertEquals(31, result.rowsEvaluated());
        assertEquals("PASS", result.reconciliation().status());
        Map<String, Object> totals = result.reconciliation().totals();
        assertEquals(7, totals.get("ledger_groups"));
        assertEquals(7, totals.get("summary_groups"));
        assertEquals(7, totals.get("matched_groups"));
        assertEquals(0, totals.get("mismatched_groups"));
        assertEquals(22, totals.get("ledger_trade_count"));
        assertEquals(BigInteger.valueOf(22), totals.get("summary_trade_count"));
        assertEquals(2, totals.get("trade_rows_excluded_status"));
        assertEquals(0, totals.get("trade_rows_excluded_error"));
        assertEquals("0.00", totals.get("notional_difference"));
        assertEquals("0.00", totals.get("net_difference"));
    }

    @Test
    void test_clean_sample_cancelled_trades_excluded_from_totals() {
        ValidationResult result = Validator.validate(
                CLEAN_TRADES.toString(), CLEAN_SUMMARY.toString());
        Map<String, Object> krw = null;
        for (Map<String, Object> group : result.reconciliation().groups()) {
            if ("RATES-KRW".equals(group.get("portfolio"))) {
                krw = group;
                break;
            }
        }
        // 6 of the 8 RATES-KRW rows are active/matured; 2 are CANCELLED.
        assertEquals(6, krw.get("ledger_trade_count"));
        assertEquals(BigInteger.valueOf(6), krw.get("summary_trade_count"));
        assertEquals("MATCHED", krw.get("status"));
    }

    @Test
    void test_failing_sample_reports_every_expected_rule() {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        assertEquals("FAIL", result.status());
        assertEquals(16, result.errorCount());
        assertEquals(1, result.warningCount());
        assertEquals(
                Set.of(
                        "AMOUNT_THRESHOLD_EXCEEDED",
                        "CURRENCY_INVALID",
                        "DATE_OUT_OF_RANGE",
                        "AMOUNT_NOT_POSITIVE",
                        "STATUS_INVALID",
                        "DUPLICATE_TRADE_ID",
                        "TYPE_INVALID_DATE",
                        "TYPE_INVALID_DECIMAL",
                        "INSTRUMENT_INVALID",
                        "NET_AMOUNT_THRESHOLD_EXCEEDED",
                        "SCHEMA_REQUIRED_FIELD",
                        "RECON_COUNT_MISMATCH",
                        "RECON_MISSING_IN_LEDGER",
                        "RECON_MISSING_IN_SUMMARY",
                        "RECON_NET_MISMATCH",
                        "RECON_NOTIONAL_MISMATCH"),
                new HashSet<>(rules(result, "ERROR")));
        assertEquals(Set.of("AMOUNT_PRECISION"), new HashSet<>(rules(result, "WARNING")));
        assertEquals(
                List.of(4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18),
                result.errorRows().get("trades"));
        assertEquals(List.of(), result.errorRows().get("summary"));
    }

    @Test
    void test_failing_sample_reconciliation_groups() {
        ValidationResult result = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        Map<String, Map<String, Object>> byKey = new HashMap<>();
        for (Map<String, Object> group : result.reconciliation().groups()) {
            byKey.put(group.get("portfolio") + "/" + group.get("currency"), group);
        }
        assertEquals("MATCHED", byKey.get("CREDIT-APAC/USD").get("status"));
        assertEquals("MATCHED", byKey.get("FX-G10/EUR").get("status"));
        assertEquals("MISMATCH", byKey.get("FX-G10/USD").get("status"));
        assertEquals("-18500.00", byKey.get("FX-G10/USD").get("net_diff"));
        assertEquals("MISMATCH", byKey.get("RATES-KRW/KRW").get("status"));
        assertEquals(BigInteger.valueOf(-1), byKey.get("RATES-KRW/KRW").get("count_diff"));
        assertEquals("MISMATCH", byKey.get("RATES-USD/USD").get("status"));
        assertEquals("-1000000.00", byKey.get("RATES-USD/USD").get("notional_diff"));
        // Net difference of -0.002 is within the 0.01 tolerance: no finding.
        assertEquals("-0.002", byKey.get("RATES-USD/USD").get("net_diff"));
        assertEquals("MISSING_IN_SUMMARY", byKey.get("FX-G10/GBP").get("status"));
        assertEquals("MISSING_IN_LEDGER", byKey.get("CREDIT-APAC/JPY").get("status"));
        List<String> netRules = new ArrayList<>();
        for (Finding finding : findingsFor(result, "RECON_NET_MISMATCH")) {
            netRules.add(finding.value());
        }
        assertEquals(List.of("FX-G10/USD"), netRules);
    }

    @Test
    void test_repeated_validation_is_deterministic() {
        ValidationResult first = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        ValidationResult second = Validator.validate(
                FAILING_TRADES.toString(), FAILING_SUMMARY.toString());
        assertEquals(first.findings(), second.findings());
    }

    // ==========================================================================
    // 2. Schema validation
    // ==========================================================================

    @Test
    void test_missing_column_is_reported() {
        List<String> header = new ArrayList<>(TRADE_HEADER);
        header.remove("counterparty_id");
        Map<String, Object> row = tradeRow();
        List<String> cells = new ArrayList<>();
        for (String column : header) {
            cells.add(String.valueOf(row.get(column)));
        }
        String text = String.join(",", header) + "\n" + String.join(",", cells) + "\n";
        Path trades = writeRaw("trades.csv", text);
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(summaryRow()));
        ValidationResult result = Validator.validate(trades.toString(), summary.toString());
        List<Finding> missing = findingsFor(result, "SCHEMA_MISSING_COLUMN");
        assertEquals(1, missing.size());
        assertEquals("trades", missing.get(0).dataset());
        assertEquals("counterparty_id", missing.get(0).field());
        assertNull(missing.get(0).row());
        assertEquals("FAIL", result.status());
    }

    @Test
    void test_missing_summary_column_is_reported() {
        List<String> header = new ArrayList<>(SUMMARY_HEADER);
        header.remove("total_net_amount");
        String text = String.join(",", header) + "\n" + "RATES-KRW,KRW,1,1000000.00\n";
        Path trades = writeCsv("trades.csv", TRADE_HEADER, List.of(tradeRow()));
        Path summary = writeRaw("summary.csv", text);
        ValidationResult result = Validator.validate(trades.toString(), summary.toString());
        List<Finding> missing = findingsFor(result, "SCHEMA_MISSING_COLUMN");
        List<String> observed = new ArrayList<>();
        for (Finding finding : missing) {
            observed.add(finding.dataset() + "/" + finding.field());
        }
        assertEquals(List.of("summary/total_net_amount"), observed);
    }

    @Test
    void test_empty_dataset_is_reported() {
        ValidationResult result = runPair(List.of(), List.of());
        List<String> datasets = new ArrayList<>();
        for (Finding finding : findingsFor(result, "SCHEMA_EMPTY_DATASET")) {
            datasets.add(finding.dataset());
        }
        datasets.sort(null);
        assertEquals(List.of("summary", "trades"), datasets);
    }

    @Test
    void test_blank_required_field_is_reported_with_row_number() {
        List<Map<String, Object>> trades = List.of(
                tradeRow("trade_id", "TR-1"),
                tradeRow("trade_id", "TR-2", "counterparty_id", ""));
        ValidationResult result = runPair(trades, List.of(summaryRow()));
        List<Finding> required = findingsFor(result, "SCHEMA_REQUIRED_FIELD");
        assertEquals(1, required.size());
        assertEquals(2, required.get(0).row());
        assertEquals("counterparty_id", required.get(0).field());
        assertEquals(List.of(2), result.errorRows().get("trades"));
    }

    @Test
    void test_missing_json_key_is_treated_as_blank_required_field() {
        List<Object> trades = List.of(
                map(
                        "trade_id", "TR-1",
                        "trade_date", "2026-01-05",
                        "portfolio", "RATES-KRW",
                        "instrument_type", "IRS",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", "100.00",
                        "status", "ACTIVE"),
                map(
                        "trade_id", "TR-2",
                        "trade_date", "2026-01-06",
                        "portfolio", "RATES-KRW",
                        "instrument_type", "IRS",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", "100.00",
                        "counterparty_id", "CP-002",
                        "status", "ACTIVE"));
        Path tradesPath = writeJson("trades.json", trades);
        Path summaryPath = writeJson("summary.json", List.of(summaryRow()));
        ValidationResult result = Validator.validate(tradesPath.toString(), summaryPath.toString());
        List<Finding> required = findingsFor(result, "SCHEMA_REQUIRED_FIELD");
        List<String> observed = new ArrayList<>();
        for (Finding finding : required) {
            observed.add(finding.row() + "/" + finding.field());
        }
        assertEquals(List.of("1/counterparty_id"), observed);
    }
}
