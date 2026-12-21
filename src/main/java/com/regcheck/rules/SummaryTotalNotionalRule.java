package com.regcheck.rules;

import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.Values;

import java.math.BigDecimal;
import java.util.List;

/**
 * TYPE_INVALID_DECIMAL, SUMMARY_TOTAL_NEGATIVE and AMOUNT_PRECISION for
 * {@code summary.total_notional}.
 */
public final class SummaryTotalNotionalRule implements RowRule {

    private static final List<String> RULE_IDS = List.of(
            "TYPE_INVALID_DECIMAL", "SUMMARY_TOTAL_NEGATIVE", "AMOUNT_PRECISION");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("total_notional")) {
            return List.of();
        }
        Object rawTotal = context.values().get("total_notional");
        BigDecimal totalNotional = Values.parseDecimal(rawTotal);
        if (totalNotional == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset(),
                    "Invalid decimal value '" + Values.asText(rawTotal) + "' for total_notional.",
                    context.rowNumber(),
                    "total_notional",
                    Values.asText(rawTotal)));
        }
        ValidationConfig config = context.config();
        if (totalNotional.signum() < 0) {
            return List.of(RuleCatalog.makeFinding(
                    "SUMMARY_TOTAL_NEGATIVE",
                    context.dataset(),
                    "total_notional " + Decimals.decStr(totalNotional) + " must not be negative.",
                    context.rowNumber(),
                    "total_notional",
                    Decimals.decStr(totalNotional)));
        }
        if (Decimals.decimalPlaces(totalNotional) > config.maxDecimalPlaces()) {
            return List.of(RuleCatalog.makeFinding(
                    "AMOUNT_PRECISION",
                    context.dataset(),
                    "total_notional " + Decimals.decStr(totalNotional) + " has more than "
                            + config.maxDecimalPlaces() + " decimal places.",
                    context.rowNumber(),
                    "total_notional",
                    Decimals.decStr(totalNotional)));
        }
        return List.of();
    }
}
