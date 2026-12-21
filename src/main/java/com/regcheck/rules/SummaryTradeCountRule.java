package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.math.BigInteger;
import java.util.List;

/** TYPE_INVALID_INTEGER + NEGATIVE_TRADE_COUNT for {@code summary.trade_count}. */
public final class SummaryTradeCountRule implements RowRule {

    private static final List<String> RULE_IDS = List.of(
            "TYPE_INVALID_INTEGER", "NEGATIVE_TRADE_COUNT");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("trade_count")) {
            return List.of();
        }
        Object rawCount = context.values().get("trade_count");
        BigInteger tradeCount = Values.parseInt(rawCount);
        if (tradeCount == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_INTEGER",
                    context.dataset(),
                    "Invalid integer value '" + Values.asText(rawCount) + "' for trade_count.",
                    context.rowNumber(),
                    "trade_count",
                    Values.asText(rawCount)));
        }
        if (tradeCount.signum() < 0) {
            return List.of(RuleCatalog.makeFinding(
                    "NEGATIVE_TRADE_COUNT",
                    context.dataset(),
                    "trade_count " + tradeCount + " must not be negative.",
                    context.rowNumber(),
                    "trade_count",
                    tradeCount.toString()));
        }
        return List.of();
    }
}
