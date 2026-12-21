package com.regcheck.rules;

import com.regcheck.model.NormalizedSummary;

import java.math.BigDecimal;

/** Context handed to the reconciliation rule for one (portfolio, currency) group. */
public record GroupReconciliationContext(
        String portfolio,
        String currency,
        boolean hasLedger,
        int ledgerCount,
        BigDecimal ledgerNotional,
        BigDecimal ledgerNet,
        NormalizedSummary summary,
        Integer summaryRow,
        BigDecimal tolerance) {
}
