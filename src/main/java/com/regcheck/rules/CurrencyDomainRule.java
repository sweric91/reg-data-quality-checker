package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/** CURRENCY_INVALID for both trades and summary rows. */
public final class CurrencyDomainRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("CURRENCY_INVALID");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("currency")) {
            return List.of();
        }
        String currency = Values.cleanStr(context.values().get("currency"));
        if (currency == null) {
            currency = "";
        }
        Set<String> allowedCurrencies = context.config().allowedCurrencies();
        if (allowedCurrencies.contains(currency)) {
            return List.of();
        }
        String allowed = String.join(", ", new TreeSet<>(allowedCurrencies));
        return List.of(RuleCatalog.makeFinding(
                "CURRENCY_INVALID",
                context.dataset(),
                "Currency code '" + currency + "' is not in the allowed list: " + allowed + ".",
                context.rowNumber(),
                "currency",
                currency));
    }
}
