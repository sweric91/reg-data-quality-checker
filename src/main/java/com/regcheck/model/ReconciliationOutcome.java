package com.regcheck.model;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Result of ledger-to-summary reconciliation: status, tolerance, totals and groups. */
public record ReconciliationOutcome(
        String status,
        String tolerance,
        Map<String, Object> totals,
        List<Map<String, Object>> groups) {

    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("status", status);
        out.put("tolerance", tolerance);
        out.put("totals", new LinkedHashMap<>(totals));
        List<Object> groupCopies = new ArrayList<>();
        for (Map<String, Object> group : groups) {
            groupCopies.add(new LinkedHashMap<>(group));
        }
        out.put("groups", groupCopies);
        return out;
    }
}
