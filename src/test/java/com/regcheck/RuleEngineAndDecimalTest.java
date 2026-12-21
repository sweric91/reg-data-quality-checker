package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.json.Json;
import com.regcheck.model.DatasetContracts;
import com.regcheck.model.Decimals;
import com.regcheck.model.RuleDefinition;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.model.Values;
import com.regcheck.rules.DatasetRule;
import com.regcheck.rules.ReconciliationRule;
import com.regcheck.rules.RowRule;
import com.regcheck.rules.Rule;
import com.regcheck.rules.RuleCatalog;
import com.regcheck.rules.RuleRegistries;
import com.regcheck.validator.Validator;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.jupiter.api.Test;

/** Declarative rule engine registry and exact decimal policy tests. */
class RuleEngineAndDecimalTest extends RegcheckTestCase {

    // ==========================================================================
    // 12. Declarative rule engine registry
    // ==========================================================================

    @Test
    void test_registry_covers_catalog_exactly() {
        assertEquals(
                new HashSet<>(RuleCatalog.RULE_REGISTRY.keySet()),
                new HashSet<>(RuleRegistries.registeredRuleIds()));
        assertEquals(23, RuleCatalog.RULE_CATALOG.size());
    }

    @Test
    void test_all_registered_rules_implement_protocols() {
        for (DatasetRule rule : RuleRegistries.TRADE_DATASET_RULES) {
            assertTrue(rule instanceof DatasetRule);
            assertTrue(!rule.ruleIds().isEmpty());
        }
        for (DatasetRule rule : RuleRegistries.SUMMARY_DATASET_RULES) {
            assertTrue(rule instanceof DatasetRule);
            assertTrue(!rule.ruleIds().isEmpty());
        }
        List<RowRule> rowRules = new ArrayList<>();
        rowRules.addAll(RuleRegistries.TRADE_ROW_RULES);
        rowRules.addAll(RuleRegistries.SUMMARY_ROW_RULES);
        for (RowRule rule : rowRules) {
            assertTrue(((Rule) rule) instanceof RowRule);
            assertTrue(!rule.ruleIds().isEmpty());
        }
        for (ReconciliationRule rule : RuleRegistries.RECONCILIATION_RULES) {
            assertTrue(rule instanceof ReconciliationRule);
            assertTrue(!rule.ruleIds().isEmpty());
        }
        assertTrue(RuleRegistries.registeredRuleIds().containsAll(
                RuleCatalog.RULE_REGISTRY.keySet()));
        assertEquals(DatasetContracts.TRADE_REQUIRED_COLUMNS.size(), 9);
    }

    @Test
    void test_definitions_match_catalog_metadata() {
        List<String> definitionIds = new ArrayList<>();
        for (RuleDefinition definition : RuleCatalog.RULE_DEFINITIONS) {
            definitionIds.add(definition.ruleId());
        }
        assertEquals(new ArrayList<>(RuleCatalog.RULE_CATALOG.keySet()), definitionIds);
        for (RuleDefinition definition : RuleCatalog.RULE_DEFINITIONS) {
            assertSame(definition, RuleCatalog.RULE_REGISTRY.get(definition.ruleId()));
            Map<String, String> meta = RuleCatalog.RULE_CATALOG.get(definition.ruleId());
            assertEquals(definition.check(), meta.get("check"));
            assertEquals(definition.severity(), meta.get("severity"));
            assertEquals(definition.description(), meta.get("description"));
        }
    }

    @Test
    void test_rule_ids_unique() {
        List<String> ids = new ArrayList<>();
        for (RuleDefinition definition : RuleCatalog.RULE_DEFINITIONS) {
            ids.add(definition.ruleId());
        }
        assertEquals(ids.size(), new HashSet<>(ids).size());
    }

    @Test
    void test_every_check_group_has_at_least_one_rule() {
        Set<String> checkIds = new HashSet<>();
        for (RuleCatalog.CheckGroup group : RuleCatalog.CHECK_GROUPS) {
            checkIds.add(group.id());
        }
        Set<String> catalogChecks = new HashSet<>();
        for (Map<String, String> meta : RuleCatalog.RULE_CATALOG.values()) {
            catalogChecks.add(meta.get("check"));
        }
        assertEquals(checkIds, catalogChecks);
    }

    // ==========================================================================
    // 13. Exact decimal policy
    // ==========================================================================

    @Test
    void test_working_decimal_context_precision() {
        assertEquals(50, Decimals.PRECISION);
        assertEquals(50, Decimals.CONTEXT.getPrecision());
        assertEquals(RoundingMode.HALF_UP, Decimals.CONTEXT.getRoundingMode());
    }

    @Test
    void test_quantize_decimal_half_up_policy() {
        assertEquals(0, Decimals.quantizeDecimal(new BigDecimal("2.345"), 2)
                .compareTo(new BigDecimal("2.35")));
        assertEquals(0, Decimals.quantizeDecimal(new BigDecimal("-2.345"), 2)
                .compareTo(new BigDecimal("-2.35")));
        assertEquals(0, Decimals.quantizeDecimal(new BigDecimal("2.344"), 2)
                .compareTo(new BigDecimal("2.34")));
        assertThrows(IllegalArgumentException.class,
                () -> Decimals.quantizeDecimal(new BigDecimal("1"), -1));
    }

    @Test
    void test_float_values_convert_through_decimal_string() {
        assertEquals(0, Values.parseDecimal(0.1).compareTo(new BigDecimal("0.1")));
        assertEquals(0, Decimals.add(Values.parseDecimal(0.1), Values.parseDecimal(0.2))
                .compareTo(new BigDecimal("0.3")));
        assertNull(Values.parseDecimal(true));
        assertNull(Values.parseDecimal(Double.NaN));
        assertNull(Values.parseDecimal(Double.POSITIVE_INFINITY));
    }

    @Test
    void test_large_sum_uses_50_digit_context_exactly() {
        String big = "100000000000000000000000000000000000000.01"; // 1e38 + 0.01 (41 digits)
        String total = "300000000000000000000000000000000000000.03";
        ValidationConfig config = ValidationConfig.fromDict(map(
                "max_notional", "1e45",
                "max_abs_net_amount", "1e45",
                "reconciliation_tolerance", "0"));
        List<Map<String, Object>> trades = List.of(
                tradeRow("trade_id", "TR-1", "notional_amount", big, "net_amount", "0.00"),
                tradeRow("trade_id", "TR-2", "notional_amount", big, "net_amount", "0.00"),
                tradeRow("trade_id", "TR-3", "notional_amount", big, "net_amount", "0.00"));
        List<Map<String, Object>> summary = List.of(
                summaryRow("trade_count", "3", "total_notional", total,
                        "total_net_amount", "0.00"));
        ValidationResult result = runPair(trades, summary, config);
        assertEquals("PASS", result.status(), result.findings().toString());
        assertEquals("0.00", result.reconciliation().totals().get("notional_difference"));
        assertEquals(total, result.reconciliation().totals().get("ledger_total_notional"));
    }

    @Test
    void test_json_numbers_are_decoded_to_exact_decimals() {
        List<Object> trades = List.of(
                map(
                        "trade_id", "TR-J1",
                        "trade_date", "2026-01-05",
                        "portfolio", "RATES-KRW",
                        "instrument_type", "IRS",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", 0.1,
                        "counterparty_id", "CP-1",
                        "status", "ACTIVE"),
                map(
                        "trade_id", "TR-J2",
                        "trade_date", "2026-01-06",
                        "portfolio", "RATES-KRW",
                        "instrument_type", "IRS",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", 0.2,
                        "counterparty_id", "CP-2",
                        "status", "ACTIVE"));
        List<Object> summary = List.of(
                map(
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "trade_count", 2,
                        "total_notional", "2000000.00",
                        "total_net_amount", "0.30"));
        PathPair paths = new PathPair(
                writeRaw("trades.json", Json.pretty(trades)),
                writeRaw("summary.json", Json.pretty(summary)));
        ValidationConfig config = ValidationConfig.fromDict(map("reconciliation_tolerance", "0"));
        ValidationResult result = Validator.validate(
                paths.trades().toString(), paths.summary().toString(), config);
        assertEquals("PASS", result.status());
        assertEquals("0.00", result.reconciliation().totals().get("net_difference"));
    }

    private record PathPair(java.nio.file.Path trades, java.nio.file.Path summary) {
    }
}
