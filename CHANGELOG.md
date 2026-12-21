# Changelog

## 2.1.0 (2026-12-22) — Java 25 (LTS)

- Upgraded the Java edition from the v2.0.0 baseline to **Java 25 (LTS)**: `pom.xml`
  (`maven.compiler.release` and maven-compiler-plugin `<release>`) and `./build.sh`
  now compile with `--release 25`.
- CI (`.github/workflows/ci.yml`) runs on **Temurin JDK 25 only** — the Maven test
  job (`Tests (Java 25)`) and the `javac`-only job. The previous Java 17 / 21 matrix
  is retired.
- Build tooling refreshed for JDK 25: maven-compiler-plugin 3.16.0,
  maven-surefire-plugin 3.7.0, maven-jar-plugin 3.5.1, JUnit Jupiter 5.14.5
  (test scope only; runtime remains JDK standard library only).
- Removed a deprecated API from the benchmark harness: `Thread.getId()` →
  `Thread.threadId()` (JDK 19+).
- Verified on Temurin JDK 25.0.5.1: `mvn -B -ntp verify` and `./build.sh test`
  pass 125/125 tests; clean sample exits `0`, failing sample exits `1`, OTC profile
  exits `0`, `--verify-report` reports `VALID`.
- Refreshed `benchmarks/results.json` on Java 25 (10,000 rows: 0.0917 s validate
  median; 100,000 rows: 0.4863 s validate median) and added ADR-005.
- Tool version `2.1.0` (`RegCheck.VERSION`); report schema stays `1.1` and the
  `report_sha256` protocol is unchanged.

## 2.0.0 (2026-12-22) — Java edition

- Rewrote the toolkit from Python 3 to **Java** (JDK standard library only at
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
  Maven (`pom.xml`); CI runs Java plus a `javac`-only job.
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
