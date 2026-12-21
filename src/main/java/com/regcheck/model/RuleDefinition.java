package com.regcheck.model;

/** Declarative metadata for one rule id in the rule catalog. */
public record RuleDefinition(
        String ruleId,
        String check,
        String severity,
        String description,
        String scope) {
}
