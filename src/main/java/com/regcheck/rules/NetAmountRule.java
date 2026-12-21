package com.regcheck.rules;

import com.regcheck.model.Decimals;
import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.Values;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * TYPE_INVALID_DECIMAL, NET_AMOUNT_THRESHOLD_EXCEEDED and AMOUNT_PRECISION for
 * {@code trades.net_amount}.
 */
public final class NetAmountRule implements RowRule {

    private static final List<String> RULE_IDS = List.of(
            "TYPE_INVALID_DECIMAL",
            "NET_AMOUNT_THRESHOLD_EXCEEDED",
            "AMOUNT_PRECISION");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("net_amount")) {
            return List.of();
        }
        Object rawNet = context.values().get("net_amount");
        BigDecimal netAmount = Values.parseDecimal(rawNet);
        if (netAmount == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset(),
                    "Invalid decimal value '" + Values.asText(rawNet) + "' for net_amount.",
                    context.rowNumber(),
                    "net_amount",
                    Values.asText(rawNet)));
        }
        List<Finding> findings = new ArrayList<>();
        ValidationConfig config = context.config();
        if (Decimals.abs(netAmount).compareTo(config.maxAbsNetAmount()) > 0) {
            findings.add(RuleCatalog.makeFinding(
                    "NET_AMOUNT_THRESHOLD_EXCEEDED",
                    context.dataset(),
                    "Absolute net_amount " + Decimals.decStr(Decimals.abs(netAmount))
                            + " exceeds the configured threshold "
                            + Decimals.decStr(config.maxAbsNetAmount()) + ".",
                    context.rowNumber(),
                    "net_amount",
                    Decimals.decStr(netAmount)));
        }
        if (Decimals.decimalPlaces(netAmount) > config.maxDecimalPlaces()) {
            findings.add(RuleCatalog.makeFinding(
                    "AMOUNT_PRECISION",
                    context.dataset(),
                    "net_amount " + Decimals.decStr(netAmount) + " has more than "
                            + config.maxDecimalPlaces() + " decimal places.",
                    context.rowNumber(),
                    "net_amount",
                    Decimals.decStr(netAmount)));
        }
        return findings;
    }
}
