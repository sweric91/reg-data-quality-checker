package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.ValidationConfig;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Context handed to row-level rules for one record. */
public final class RowContext {

    private final String dataset;
    private final int rowNumber;
    private final Map<String, Object> raw;
    private final Set<String> columns;
    private final ValidationConfig config;
    private final SharedState shared;
    private final Map<String, Object> values = new LinkedHashMap<>();
    private final List<Finding> findings = new ArrayList<>();

    public RowContext(
            String dataset,
            int rowNumber,
            Map<String, Object> raw,
            Set<String> columns,
            ValidationConfig config,
            SharedState shared) {
        this.dataset = dataset;
        this.rowNumber = rowNumber;
        this.raw = raw;
        this.columns = columns;
        this.config = config;
        this.shared = shared;
    }

    public String dataset() {
        return dataset;
    }

    public int rowNumber() {
        return rowNumber;
    }

    public Map<String, Object> raw() {
        return raw;
    }

    public Set<String> columns() {
        return columns;
    }

    public ValidationConfig config() {
        return config;
    }

    public SharedState shared() {
        return shared;
    }

    /** Non-blank required values populated by the required-fields rule. */
    public Map<String, Object> values() {
        return values;
    }

    public List<Finding> findings() {
        return findings;
    }

    public void emit(String ruleId, String fieldName, String message, String value) {
        findings.add(RuleCatalog.makeFinding(ruleId, dataset, message, rowNumber, fieldName, value));
    }

    public boolean hasError() {
        for (Finding finding : findings) {
            if ("ERROR".equals(finding.severity())) {
                return true;
            }
        }
        return false;
    }
}
