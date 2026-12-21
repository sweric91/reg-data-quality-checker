package com.regcheck.model;

import java.math.BigDecimal;
import java.time.LocalDate;

/** Validated, normalized view of one trade-level ledger row. */
public record NormalizedTrade(
        String tradeId,
        LocalDate tradeDate,
        String portfolio,
        String instrumentType,
        String currency,
        BigDecimal notionalAmount,
        BigDecimal netAmount,
        String counterpartyId,
        String status) {
}
