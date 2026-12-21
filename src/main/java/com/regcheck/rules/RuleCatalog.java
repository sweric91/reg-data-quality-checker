package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.RuleDefinition;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Single source of truth for rule ids, check groups, severities and descriptions.
 *
 * <p>The validator and audit report both derive their tables from this catalog.
 * Adding a new rule is: (1) declare it in {@link #RULE_DEFINITIONS}, (2) implement
 * the {@link Rule} protocol, (3) add it to the appropriate registry in
 * {@link RuleRegistries}.
 */
public final class RuleCatalog {

    /** A named group of rules shown in the report's check summary. */
    public record CheckGroup(String id, String title) {
    }

    public static final List<CheckGroup> CHECK_GROUPS = List.of(
            new CheckGroup("schema", "Schema validation"),
            new CheckGroup("type", "Type & format validation"),
            new CheckGroup("domain", "Domain-code validation"),
            new CheckGroup("threshold", "Threshold & range validation"),
            new CheckGroup("uniqueness", "Uniqueness validation"),
            new CheckGroup("reconciliation", "Ledger-to-summary reconciliation"));

    public static final List<RuleDefinition> RULE_DEFINITIONS = List.of(
            // -- schema --------------------------------------------------------
            new RuleDefinition("SCHEMA_MISSING_COLUMN", "schema", "ERROR",
                    "A required column is missing from the dataset header.", "dataset"),
            new RuleDefinition("SCHEMA_EMPTY_DATASET", "schema", "ERROR",
                    "The dataset has a header but contains no data rows.", "dataset"),
            new RuleDefinition("SCHEMA_REQUIRED_FIELD", "schema", "ERROR",
                    "A required field is blank or missing on a row.", "shared"),
            // -- type ----------------------------------------------------------
            new RuleDefinition("TYPE_INVALID_DATE", "type", "ERROR",
                    "A date value cannot be parsed as strict ISO YYYY-MM-DD.", "trades"),
            new RuleDefinition("TYPE_INVALID_DECIMAL", "type", "ERROR",
                    "An amount value cannot be parsed as a finite decimal number.", "shared"),
            new RuleDefinition("TYPE_INVALID_INTEGER", "type", "ERROR",
                    "A count value cannot be parsed as an integer.", "summary"),
            // -- domain --------------------------------------------------------
            new RuleDefinition("CURRENCY_INVALID", "domain", "ERROR",
                    "The currency code is not in the configured ISO 4217 allow-list.", "shared"),
            new RuleDefinition("INSTRUMENT_INVALID", "domain", "ERROR",
                    "The instrument type is not in the configured allow-list.", "trades"),
            new RuleDefinition("STATUS_INVALID", "domain", "ERROR",
                    "The trade status is not in the configured allow-list.", "trades"),
            // -- threshold -----------------------------------------------------
            new RuleDefinition("DATE_OUT_OF_RANGE", "threshold", "ERROR",
                    "A trade date falls outside the configured reporting window.", "trades"),
            new RuleDefinition("AMOUNT_NOT_POSITIVE", "threshold", "ERROR",
                    "A notional amount is below the configured minimum (zero or negative by default).",
                    "trades"),
            new RuleDefinition("NEGATIVE_TRADE_COUNT", "threshold", "ERROR",
                    "A summary trade_count is negative.", "summary"),
            new RuleDefinition("AMOUNT_THRESHOLD_EXCEEDED", "threshold", "ERROR",
                    "A notional amount exceeds the configured upper threshold.", "trades"),
            new RuleDefinition("NET_AMOUNT_THRESHOLD_EXCEEDED", "threshold", "ERROR",
                    "The absolute net amount exceeds the configured upper threshold.", "trades"),
            new RuleDefinition("SUMMARY_TOTAL_NEGATIVE", "threshold", "ERROR",
                    "A summary total_notional is negative.", "summary"),
            new RuleDefinition("AMOUNT_PRECISION", "threshold", "WARNING",
                    "An amount carries more decimal places than the configured scale.", "shared"),
            // -- uniqueness ----------------------------------------------------
            new RuleDefinition("DUPLICATE_TRADE_ID", "uniqueness", "ERROR",
                    "A trade_id appears more than once in the ledger.", "trades"),
            new RuleDefinition("DUPLICATE_SUMMARY_KEY", "uniqueness", "ERROR",
                    "A (portfolio, currency) group appears more than once in the summary.", "summary"),
            // -- reconciliation ------------------------------------------------
            new RuleDefinition("RECON_MISSING_IN_SUMMARY", "reconciliation", "ERROR",
                    "An eligible ledger group has no corresponding summary row.", "reconciliation"),
            new RuleDefinition("RECON_MISSING_IN_LEDGER", "reconciliation", "ERROR",
                    "A summary row has no eligible ledger trades behind it.", "reconciliation"),
            new RuleDefinition("RECON_COUNT_MISMATCH", "reconciliation", "ERROR",
                    "The ledger and summary trade counts differ for a group.", "reconciliation"),
            new RuleDefinition("RECON_NOTIONAL_MISMATCH", "reconciliation", "ERROR",
                    "The ledger and summary total notional differ beyond tolerance.", "reconciliation"),
            new RuleDefinition("RECON_NET_MISMATCH", "reconciliation", "ERROR",
                    "The ledger and summary total net amount differ beyond tolerance.", "reconciliation"));

    /** Rule id -> definition (insertion order = catalog order). */
    public static final Map<String, RuleDefinition> RULE_REGISTRY = buildRegistry();

    /** Backwards-compatible dict view: rule id -> {check, severity, description}. */
    public static final Map<String, Map<String, String>> RULE_CATALOG = buildCatalogView();

    private RuleCatalog() {
    }

    private static Map<String, RuleDefinition> buildRegistry() {
        Map<String, RuleDefinition> registry = new LinkedHashMap<>();
        for (RuleDefinition definition : RULE_DEFINITIONS) {
            if (registry.put(definition.ruleId(), definition) != null) {
                throw new IllegalStateException("duplicate rule id: " + definition.ruleId());
            }
        }
        return Collections.unmodifiableMap(registry);
    }

    private static Map<String, Map<String, String>> buildCatalogView() {
        Map<String, Map<String, String>> catalog = new LinkedHashMap<>();
        for (RuleDefinition definition : RULE_DEFINITIONS) {
            Map<String, String> meta = new LinkedHashMap<>();
            meta.put("check", definition.check());
            meta.put("severity", definition.severity());
            meta.put("description", definition.description());
            catalog.put(definition.ruleId(), Collections.unmodifiableMap(meta));
        }
        return Collections.unmodifiableMap(catalog);
    }

    /** Create a {@link Finding} populated from the rule catalog. */
    public static Finding makeFinding(
            String rule,
            String dataset,
            String message,
            Integer row,
            String field,
            String value) {
        RuleDefinition definition = RULE_REGISTRY.get(rule);
        if (definition == null) {
            throw new IllegalArgumentException("unknown rule id: " + rule);
        }
        return new Finding(
                rule,
                definition.check(),
                definition.severity(),
                dataset,
                message,
                row,
                field,
                value);
    }

    /** Rule ids covered by a check group, in catalog order. */
    public static List<String> ruleIdsForCheck(String checkId) {
        List<String> ids = new ArrayList<>();
        for (RuleDefinition definition : RULE_DEFINITIONS) {
            if (definition.check().equals(checkId)) {
                ids.add(definition.ruleId());
            }
        }
        return ids;
    }
}
