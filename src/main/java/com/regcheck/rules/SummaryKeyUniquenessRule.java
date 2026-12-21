package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.List;
import java.util.Map;

/** DUPLICATE_SUMMARY_KEY: (portfolio, currency) appears at most once. */
public final class SummaryKeyUniquenessRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("DUPLICATE_SUMMARY_KEY");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("portfolio")
                || !context.values().containsKey("currency")) {
            return List.of();
        }
        String portfolio = Values.cleanStr(context.values().get("portfolio"));
        String currency = Values.cleanStr(context.values().get("currency"));
        if (portfolio == null || currency == null) {
            return List.of();
        }
        List<String> key = List.of(portfolio, currency);
        Map<List<String>, Integer> seen = context.shared().seenSummaryKeys();
        if (!seen.containsKey(key)) {
            seen.put(key, context.rowNumber());
            return List.of();
        }
        if (context.hasError()) {
            return List.of();
        }
        return List.of(RuleCatalog.makeFinding(
                "DUPLICATE_SUMMARY_KEY",
                context.dataset(),
                "Duplicate summary group portfolio='" + portfolio + "', currency='" + currency + "' "
                        + "(first seen at row " + seen.get(key) + ").",
                context.rowNumber(),
                "portfolio,currency",
                portfolio + "/" + currency));
    }
}
