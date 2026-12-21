package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.Values;

import java.time.LocalDate;
import java.util.List;

/** TYPE_INVALID_DATE + DATE_OUT_OF_RANGE for trade_date. */
public final class TradeDateRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("TYPE_INVALID_DATE", "DATE_OUT_OF_RANGE");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("trade_date")) {
            return List.of();
        }
        Object rawDate = context.values().get("trade_date");
        LocalDate tradeDate = Values.parseDate(rawDate);
        if (tradeDate == null) {
            return List.of(RuleCatalog.makeFinding(
                    "TYPE_INVALID_DATE",
                    context.dataset(),
                    "Invalid date '" + Values.asText(rawDate) + "'; expected ISO format YYYY-MM-DD.",
                    context.rowNumber(),
                    "trade_date",
                    Values.asText(rawDate)));
        }
        ValidationConfig config = context.config();
        if (tradeDate.isBefore(config.dateFrom()) || tradeDate.isAfter(config.dateTo())) {
            return List.of(RuleCatalog.makeFinding(
                    "DATE_OUT_OF_RANGE",
                    context.dataset(),
                    "trade_date " + tradeDate + " is outside the allowed window "
                            + config.dateFrom() + " to " + config.dateTo() + ".",
                    context.rowNumber(),
                    "trade_date",
                    tradeDate.toString()));
        }
        return List.of();
    }
}
