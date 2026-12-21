package com.regcheck.rules;

import com.regcheck.model.Finding;
import com.regcheck.model.Values;

import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/** STATUS_INVALID for trade rows. */
public final class StatusDomainRule implements RowRule {

    private static final List<String> RULE_IDS = List.of("STATUS_INVALID");

    @Override
    public List<String> ruleIds() {
        return RULE_IDS;
    }

    @Override
    public List<Finding> evaluate(RowContext context) {
        if (!context.values().containsKey("status")) {
            return List.of();
        }
        String status = Values.cleanStr(context.values().get("status"));
        if (status == null) {
            status = "";
        }
        Set<String> allowedStatuses = context.config().allowedStatuses();
        if (allowedStatuses.contains(status)) {
            return List.of();
        }
        String allowed = String.join(", ", new TreeSet<>(allowedStatuses));
        return List.of(RuleCatalog.makeFinding(
                "STATUS_INVALID",
                context.dataset(),
                "Status '" + status + "' is not in the allowed list: " + allowed + ".",
                context.rowNumber(),
                "status",
                status));
    }
}
