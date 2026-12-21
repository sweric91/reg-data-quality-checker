package com.regcheck.model;

import java.math.BigDecimal;
import java.math.BigInteger;

/** Validated, normalized view of one aggregated summary row. */
public record NormalizedSummary(
        String portfolio,
        String currency,
        BigInteger tradeCount,
        BigDecimal totalNotional,
        BigDecimal totalNetAmount) {
}
