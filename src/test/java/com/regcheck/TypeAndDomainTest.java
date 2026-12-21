package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** Type/format validation and domain-code validation tests. */
class TypeAndDomainTest extends RegcheckTestCase {

    // ==========================================================================
    // 3. Type validation
    // ==========================================================================

    @Test
    void test_invalid_date_formats() {
        for (String badValue : List.of(
                "2026/01/05", "05-01-2026", "2026-02-30", "not-a-date", "20260105")) {
            ValidationResult result = runPair(
                    List.of(tradeRow("trade_date", badValue)), List.of(summaryRow()));
            List<Finding> findings = findingsFor(result, "TYPE_INVALID_DATE");
            assertEquals(1, findings.size(), "value=" + badValue);
            assertEquals(1, findings.get(0).row());
            assertEquals("trade_date", findings.get(0).field());
            assertEquals(badValue, findings.get(0).value());
        }
    }

    @Test
    void test_invalid_decimal_values() {
        for (String badValue : List.of("N/A", "12,000.00", "NaN", "Infinity", "abc")) {
            ValidationResult result = runPair(
                    List.of(tradeRow("notional_amount", badValue)), List.of(summaryRow()));
            List<Finding> findings = findingsFor(result, "TYPE_INVALID_DECIMAL");
            assertEquals(1, findings.size(), "value=" + badValue);
            assertEquals("notional_amount", findings.get(0).field());
            assertEquals(badValue, findings.get(0).value());
        }
    }

    @Test
    void test_invalid_net_amount_decimal() {
        ValidationResult result = runPair(
                List.of(tradeRow("net_amount", "1.2.3")), List.of(summaryRow()));
        List<Finding> findings = findingsFor(result, "TYPE_INVALID_DECIMAL");
        List<String> observed = new ArrayList<>();
        for (Finding finding : findings) {
            observed.add(finding.field() + "/" + finding.value());
        }
        assertEquals(List.of("net_amount/1.2.3"), observed);
    }

    @Test
    void test_summary_integer_errors() {
        ValidationResult result = runPair(
                List.of(tradeRow()), List.of(summaryRow("trade_count", "1.5")));
        List<Finding> findings = findingsFor(result, "TYPE_INVALID_INTEGER");
        assertEquals(1, findings.size());
        assertEquals("summary", findings.get(0).dataset());
        assertEquals("trade_count", findings.get(0).field());
    }

    @Test
    void test_negative_trade_count_uses_dedicated_rule() {
        ValidationResult result = runPair(
                List.of(tradeRow()), List.of(summaryRow("trade_count", "-1")));
        List<Finding> findings = findingsFor(result, "NEGATIVE_TRADE_COUNT");
        assertEquals(1, findings.size());
        assertEquals(1, findings.get(0).row());
    }

    @Test
    void test_summary_negative_total_notional() {
        ValidationResult result = runPair(
                List.of(tradeRow()), List.of(summaryRow("total_notional", "-10.00")));
        assertEquals(1, findingsFor(result, "SUMMARY_TOTAL_NEGATIVE").size());
    }

    // ==========================================================================
    // 4. Domain-code validation
    // ==========================================================================

    @Test
    void test_invalid_currency() {
        ValidationResult result = runPair(
                List.of(tradeRow("currency", "ZZZ")), List.of(summaryRow()));
        List<Finding> findings = findingsFor(result, "CURRENCY_INVALID");
        assertEquals(1, findings.size());
        assertEquals("ZZZ", findings.get(0).value());
        assertEquals("currency", findings.get(0).field());
    }

    @Test
    void test_currency_match_is_case_sensitive() {
        ValidationResult result = runPair(
                List.of(tradeRow("currency", "krw")), List.of(summaryRow()));
        assertEquals(1, findingsFor(result, "CURRENCY_INVALID").size());
    }

    @Test
    void test_custom_allowed_currencies() {
        ValidationConfig config = ValidationConfig.fromDict(
                map("allowed_currencies", List.of("USD")));
        ValidationResult result = runPair(
                List.of(tradeRow("currency", "KRW")), List.of(summaryRow()), config);
        List<Finding> findings = findingsFor(result, "CURRENCY_INVALID");
        List<String> datasets = new ArrayList<>();
        for (Finding finding : findings) {
            datasets.add(finding.dataset());
        }
        assertEquals(List.of("trades", "summary"), datasets);
        assertEquals("KRW", findings.get(0).value());
    }

    @Test
    void test_invalid_instrument() {
        ValidationResult result = runPair(
                List.of(tradeRow("instrument_type", "SWAP")), List.of(summaryRow()));
        List<Finding> findings = findingsFor(result, "INSTRUMENT_INVALID");
        assertEquals(1, findings.size());
        assertEquals("SWAP", findings.get(0).value());
    }

    @Test
    void test_invalid_status() {
        ValidationResult result = runPair(
                List.of(tradeRow("status", "SETTLED")), List.of(summaryRow()));
        List<Finding> findings = findingsFor(result, "STATUS_INVALID");
        assertEquals(1, findings.size());
        assertEquals("SETTLED", findings.get(0).value());
    }

    @Test
    void test_invalid_currency_in_summary() {
        ValidationResult result = runPair(
                List.of(tradeRow()), List.of(summaryRow("currency", "ZZZ")));
        List<Finding> findings = findingsFor(result, "CURRENCY_INVALID");
        List<String> datasets = new ArrayList<>();
        for (Finding finding : findings) {
            datasets.add(finding.dataset());
        }
        assertEquals(List.of("summary"), datasets);
    }
}
