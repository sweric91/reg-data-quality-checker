package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.List;
import java.util.Map;

/** DUPLICATE_TRADE_ID: trade_id appears at most once in the ledger. */
public final class TradeIdUniquenessRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("DUPLICATE_TRADE_ID");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("trade_id")) {
            return List.of();
        }
        String tradeId = Values.cleanStr(context.values().get("trade_id"));
        if (tradeId == null) {
            return List.of();
        }
        Map<String, Integer> seen = context.shared().seenTradeIds();
        Integer firstRow = seen.get(tradeId);
        if (firstRow != null) {
            return List.of(RuleCatalog.makeFinding(
                    "DUPLICATE_TRADE_ID",
                    context.dataset(),
                    "Duplicate trade_id '" + tradeId + "' (first seen at row " + firstRow + ").",
                    context.rowNumber(),
                    "trade_id",
                    tradeId));
        }
        seen.put(tradeId, context.rowNumber());
        return List.of();
    }
}
