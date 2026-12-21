package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/** INSTRUMENT_INVALID for trade rows. */
public final class InstrumentDomainRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("INSTRUMENT_INVALID");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("instrument_type")) {
            return List.of();
        }
        String instrumentType = Values.cleanStr(context.values().get("instrument_type"));
        if (instrumentType == null) {
            instrumentType = "";
        }
        Set<String> allowedInstruments = context.config().allowedInstruments();
        if (allowedInstruments.contains(instrumentType)) {
            return List.of();
        }
        String allowed = String.join(", ", new TreeSet<>(allowedInstruments));
        return List.of(RuleCatalog.makeFinding(
                "INSTRUMENT_INVALID",
                context.dataset(),
                "Instrument type '" + instrumentType + "' is not in the allowed list: "
                        + allowed + ".",
                context.rowNumber(),
                "instrument_type",
                instrumentType));
    }
}
