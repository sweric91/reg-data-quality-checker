package com.regcheck.rules;

import com.regcheck.model.Finding;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.List;

/** Outcome of reconciling one group: status, findings and computed diffs. */
public record GroupReconciliationResult(
        String status,
        List<Finding> findings,
        BigInteger countDiff,
        BigDecimal notionalDiff,
        BigDecimal netDiff) {
}
