package com.regcheck.rules;

import com.regcheck.model.Finding;

import java.util.List;

/** SCHEMA_EMPTY_DATASET: the dataset has at least one data row. */
public final class NonEmptyDatasetRule implements DatasetRule {

    private static final List<String> RULE_IDS = List.of("SCHEMA_EMPTY_DATASET");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(DatasetContext context) {
        if (context.loaded().meta().rowCount() == 0) {
            return List.of(RuleCatalog.makeFinding(
                    "SCHEMA_EMPTY_DATASET",
                    context.dataset(),
                    "The " + context.dataset() + " dataset contains a header but no data rows.",
                    null,
                    null,
                    null));
        }
        return List.of();
    }
}
