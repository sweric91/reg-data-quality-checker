package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.ArrayList;
import java.util.List;

/**
 * SCHEMA_REQUIRED_FIELD: required fields are present and non-blank.
 *
 * <p>Runs first for a row and populates {@code context.values()} with the non-blank
 * required values that downstream rules operate on.
 */
public final class RequiredFieldsRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("SCHEMA_REQUIRED_FIELD");

    private final List<String> requiredColumns;

    public RequiredFieldsRule(List<String> requiredColumns) {
        this.requiredColumns = List.copyOf(requiredColumns);
    }

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        List<Finding> findings = new ArrayList<>();
        for (String column : requiredColumns) {
            if (!context.columns().contains(column)) {
                continue;
            }
            Object rawValue = context.raw().get(column);
            if (Values.isBlank(rawValue)) {
                findings.add(RuleCatalog.makeFinding(
                        "SCHEMA_REQUIRED_FIELD",
                        context.dataset(),
                        "Required field '" + column + "' is blank or missing.",
                        context.rowNumber(),
                        column,
                        Values.asText(rawValue)));
            } else {
                context.values().put(column, rawValue);
            }
        }
        return findings;
    }
}
