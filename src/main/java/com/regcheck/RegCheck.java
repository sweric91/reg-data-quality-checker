package com.regcheck;

/**
 * regcheck - lightweight data quality validation and audit-trail toolkit for
 * regulatory reporting datasets.
 *
 * <p>Java 25+ standard library only (no runtime dependencies).
 *
 * <p>Modules:
 * <ul>
 *   <li>{@code com.regcheck.model} - data contracts, ValidationConfig, exact-decimal policy</li>
 *   <li>{@code com.regcheck.config} - external JSON configuration profiles (--config)</li>
 *   <li>{@code com.regcheck.rules} - declarative rule catalog and rule implementations</li>
 *   <li>{@code com.regcheck.validator} - dataset loading, rule orchestration, reconciliation</li>
 *   <li>{@code com.regcheck.report} - audit report generation (Markdown + JSON) and integrity hashes</li>
 *   <li>{@code com.regcheck.cli} - command-line interface</li>
 *   <li>{@code com.regcheck.json} - minimal JSON reader/writer</li>
 *   <li>{@code com.regcheck.util} - path helpers</li>
 * </ul>
 *
 * <p>Design decisions are recorded in {@code docs/ADR.md} (including ADR-004, the
 * Python 3 to Java migration and the Java 17 to 25 upgrade) and the operating model in
 * {@code docs/TPM_RUNBOOK.md}.
 */
public final class RegCheck {

    /** Tool version (Java edition; see docs/ADR.md ADR-004 for the Python to Java migration). */
    public static final String VERSION = "2.1.0";

    private RegCheck() {
    }
}
