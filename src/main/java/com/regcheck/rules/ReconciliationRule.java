package com.regcheck.rules;

import java.util.List;

/** A declarative rule that reconciles one group against the summary. */
public interface ReconciliationRule extends Rule {

    GroupReconciliationResult evaluateGroup(GroupReconciliationContext context);
}
