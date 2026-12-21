package com.regcheck.rules;

import com.regcheck.model.DatasetContracts;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * The ordered, declarative set of rules executed by the validator.
 *
 * <p>The registries must cover the rule catalog exactly; that invariant is checked
 * in the static initializer (fail fast if a rule is declared but not wired in).
 */
public final class RuleRegistries {

    public static final List<DatasetRule> TRADE_DATASET_RULES = List.of(
            new RequiredColumnsRule(DatasetContracts.TRADE_REQUIRED_COLUMNS),
            new NonEmptyDatasetRule());

    public static final List<DatasetRule> SUMMARY_DATASET_RULES = List.of(
            new RequiredColumnsRule(DatasetContracts.SUMMARY_REQUIRED_COLUMNS),
            new NonEmptyDatasetRule());

    public static final List<RowRule> TRADE_ROW_RULES = List.of(
            new RequiredFieldsRule(DatasetContracts.TRADE_REQUIRED_COLUMNS),
            new TradeIdUniquenessRule(),
            new TradeDateRule(),
            new CurrencyDomainRule(),
            new InstrumentDomainRule(),
            new StatusDomainRule(),
            new NotionalAmountRule(),
            new NetAmountRule());

    public static final List<RowRule> SUMMARY_ROW_RULES = List.of(
            new RequiredFieldsRule(DatasetContracts.SUMMARY_REQUIRED_COLUMNS),
            new CurrencyDomainRule(),
            new SummaryTradeCountRule(),
            new SummaryTotalNotionalRule(),
            new SummaryTotalNetAmountRule(),
            new SummaryKeyUniquenessRule());

    public static final List<ReconciliationRule> RECONCILIATION_RULES = List.of(
            new GroupReconciliationRule());

    private static final Set<String> REGISTERED_RULE_IDS = computeRegisteredRuleIds();

    static {
        Set<String> catalogIds = new LinkedHashSet<>(RuleCatalog.RULE_REGISTRY.keySet());
        if (!REGISTERED_RULE_IDS.equals(catalogIds)) {
            Set<String> missing = new LinkedHashSet<>(catalogIds);
            missing.removeAll(REGISTERED_RULE_IDS);
            Set<String> extra = new LinkedHashSet<>(REGISTERED_RULE_IDS);
            extra.removeAll(catalogIds);
            throw new IllegalStateException(
                    "rule registry mismatch: missing implementations=" + missing
                            + ", undeclared rules=" + extra);
        }
    }

    private RuleRegistries() {
    }

    /** Every rule id covered by the active rule registries. */
    public static Set<String> registeredRuleIds() {
        return REGISTERED_RULE_IDS;
    }

    private static Set<String> computeRegisteredRuleIds() {
        Set<String> ids = new LinkedHashSet<>();
        for (List<? extends Rule> registry : List.of(
                TRADE_DATASET_RULES,
                SUMMARY_DATASET_RULES,
                TRADE_ROW_RULES,
                SUMMARY_ROW_RULES,
                RECONCILIATION_RULES)) {
            for (Rule rule : registry) {
                ids.addAll(rule.ruleIds());
            }
        }
        return Collections.unmodifiableSet(ids);
    }
}
