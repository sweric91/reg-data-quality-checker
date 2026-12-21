package com.regcheck.rules;

import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.math.BigDecimal;
import java.util.List;

/** TYPE_INVALID_DECIMAL + AMOUNT_PRECISION for {@code summary.total_net_amount}. */
public final class SummaryTotalNetAmountRule implements RowRule {

    private static final List<String> RULE_IDS = List.of(
            "TYPE_INVALID_DECIMAL", "AMOUNT_PRECISION");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("total_net_amount")) {
            return List.of();
        }
        Object rawTotal = context.values().get("total_net_amount");
        BigDecimal totalNet = Values.parseDecimal(rawTotal);
        if (totalNet == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset(),
                    "Invalid decimal value '" + Values.asText(rawTotal) + "' for total_net_amount.",
                    context.rowNumber(),
                    "total_net_amount",
                    Values.asText(rawTotal)));
        }
        if (Decimals.decimalPlaces(totalNet) > context.config().maxDecimalPlaces()) {
            return List.of(RuleCatalog.makeFinding(
                    "AMOUNT_PRECISION",
                    context.dataset(),
                    "total_net_amount " + Decimals.decStr(totalNet) + " has more than "
                            + context.config().maxDecimalPlaces() + " decimal places.",
                    context.rowNumber(),
                    "total_net_amount",
                    Decimals.decStr(totalNet)));
        }
        return List.of();
    }
}
