package com.regcheck.rules;

import com.regcheck.model.Finding;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** SCHEMA_MISSING_COLUMN: every contract column exists in the header. */
public final class RequiredColumnsRule implements DatasetRule {

    private static final List<String> RULE_IDS = List.of("SCHEMA_MISSING_COLUMN");

    private final List<String> requiredColumns;

    public RequiredColumnsRule(List<String> requiredColumns) {
        this.requiredColumns = List.copyOf(requiredColumns);
    }

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(DatasetContext context) {
        Set<String> present = new HashSet<>(context.loaded().columns());
        List<Finding> findings = new ArrayList<>();
        for (String column : requiredColumns) {
            if (!present.contains(column)) {
                findings.add(RuleCatalog.makeFinding(
                        "SCHEMA_MISSING_COLUMN",
                        context.dataset(),
                        "Required column '" + column + "' is missing from the "
                                + context.dataset() + " dataset header.",
                        null,
                        column,
                        null));
            }
        }
        return findings;
    }
}
