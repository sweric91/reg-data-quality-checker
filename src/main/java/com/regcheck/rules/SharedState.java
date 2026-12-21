package com.regcheck.rules;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Mutable cross-row state shared by uniqueness rules within one dataset. */
public final class SharedState {

    private final Map<String, Integer> seenTradeIds = new LinkedHashMap<>();
    private final Map<List<String>, Integer> seenSummaryKeys = new LinkedHashMap<>();

    public Map<String, Integer> seenTradeIds() {
        return seenTradeIds;
    }

    public Map<List<String>, Integer> seenSummaryKeys() {
        return seenSummaryKeys;
    }
}
