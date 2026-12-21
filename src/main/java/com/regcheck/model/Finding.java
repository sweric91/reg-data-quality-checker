package com.regcheck.model;

import java.util.LinkedHashMap;
import java.util.Map;

/** A single rule violation (or warning) detected in a dataset. */
public record Finding(
        String rule,
        String check,
        String severity,
        String dataset,
        String message,
        Integer row,
        String field,
        String value) {

    /** JSON-friendly map with the declared report keys. */
    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("severity", severity);
        out.put("rule", rule);
        out.put("check", check);
        out.put("dataset", dataset);
        out.put("row", row);
        out.put("field", field);
        out.put("value", value);
        out.put("message", message);
        return out;
    }
}
