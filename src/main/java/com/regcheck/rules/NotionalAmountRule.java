package com.regcheck.rules;

import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.Values;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * TYPE_INVALID_DECIMAL, AMOUNT_NOT_POSITIVE, AMOUNT_THRESHOLD_EXCEEDED and
 * AMOUNT_PRECISION for {@code trades.notional_amount}.
 */
public final class NotionalAmountRule implements RowRule {

    private static final List<String> RULE_IDS = List.of(
            "TYPE_INVALID_DECIMAL",
            "AMOUNT_NOT_POSITIVE",
            "AMOUNT_THRESHOLD_EXCEEDED",
            "AMOUNT_PRECISION");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("notional_amount")) {
            return List.of();
        }
        Object rawNotional = context.values().get("notional_amount");
        BigDecimal notional = Values.parseDecimal(rawNotional);
        if (notional == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset(),
                    "Invalid decimal value '" + Values.asText(rawNotional) + "' for notional_amount.",
                    context.rowNumber(),
                    "notional_amount",
                    Values.asText(rawNotional)));
        }
        List<Finding> findings = new ArrayList<>();
        ValidationConfig config = context.config();
        if (notional.compareTo(config.minNotional()) < 0) {
            findings.add(RuleCatalog.makeFinding(
                    "AMOUNT_NOT_POSITIVE",
                    context.dataset(),
                    "notional_amount " + Decimals.decStr(notional) + " is below the minimum "
                            + "allowed value " + Decimals.decStr(config.minNotional()) + ".",
                    context.rowNumber(),
                    "notional_amount",
                    Decimals.decStr(notional)));
        } else if (notional.compareTo(config.maxNotional()) > 0) {
            findings.add(RuleCatalog.makeFinding(
                    "AMOUNT_THRESHOLD_EXCEEDED",
                    context.dataset(),
                    "notional_amount " + Decimals.decStr(notional) + " exceeds the configured "
                            + "threshold " + Decimals.decStr(config.maxNotional()) + ".",
                    context.rowNumber(),
                    "notional_amount",
                    Decimals.decStr(notional)));
        }
        if (Decimals.decimalPlaces(notional) > config.maxDecimalPlaces()) {
            findings.add(RuleCatalog.makeFinding(
                    "AMOUNT_PRECISION",
                    context.dataset(),
                    "notional_amount " + Decimals.decStr(notional) + " has more than "
                            + config.maxDecimalPlaces() + " decimal places.",
                    context.rowNumber(),
                    "notional_amount",
                    Decimals.decStr(notional)));
        }
        return findings;
    }
}
