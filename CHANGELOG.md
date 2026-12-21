# Changelog

## 2.0.0 (2026-12-22) — Java edition

- Rewrote the toolkit from Python 3 to **Java 17+** (JDK standard library only at
  runtime) under `src/main/java/com/regcheck/`.
- Kept the public contract: same repository URL, CLI flags and exit codes, 23-rule
  catalog, three regulatory profiles (`configs/*.json`), report schema `1.1`, and the
  canonical `report_sha256` integrity protocol (Python-generated reports verify under
  the Java CLI).
- Replaced Python modules with `model`, `config`, `json`, `rules`, `validator`,
  `report`, `cli` and `util` packages; exact decimal arithmetic now uses
  `java.math.BigDecimal` with a 50-digit `MathContext` (`ROUND_HALF_UP`).
- Ported the complete test suite to JUnit 5: 125 tests across 12 test classes
  (unit, CLI, report, integrity, config and regulatory profiles, property/fuzz).
- Added two build paths: `./build.sh` (javac + jar, optional JUnit console run) and
  Maven (`pom.xml`); CI runs Java 17 and 21 plus a `javac`-only job.
- Ported the benchmark to `benchmarks/Benchmark.java` and refreshed
  `benchmarks/results.json`; added ADR-004 (Python → Java migration).

## 1.2.0 (2026-12-18)

- Declarative rule engine (23 catalogued rules), exact-decimal policy, external JSON
  configuration profiles (`--config`) with three shipped regulatory profiles, report
  integrity hash (`report_sha256`), `--verify-report`, formal specification, ADRs,
  TPM runbook, benchmark and property-based tests.

## 1.1.0 / 1.0.0 (2026-12-18)

- Initial release: schema, type, domain, threshold, uniqueness and reconciliation
  checks with Markdown/JSON audit reports, CSV/JSON inputs and exit-code contract.
