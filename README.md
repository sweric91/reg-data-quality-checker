# reg-data-quality-checker

[![CI](https://github.com/sweric91/reg-data-quality-checker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sweric91/reg-data-quality-checker/actions/workflows/ci.yml)

Lightweight **Java 25+** validation & audit-trail toolkit for regulatory reporting datasets
(schema, threshold, reconciliation, and audit report).

JDK standard library only at runtime. No third-party runtime dependencies. Tests use JUnit 5
(test scope only). Build with `javac` alone (`./build.sh`) or with Maven (`pom.xml`).

> **v2.1.0 — Java 25 (LTS) edition.** The tool was rebuilt from Python 3 to Java in
> v2.0.0 and moved to **Java 25 (LTS)** (release target 25, CI on Temurin 25) in v2.1.0,
> keeping the exact CLI contract, the 23-rule catalog, the three regulatory profiles, the
> report schema (`1.1`) and the `report_sha256` integrity scheme. The history is recorded
> in [`docs/ADR.md`](docs/ADR.md) (ADR-004 Python → Java migration, ADR-005 Java 17 → 25
> upgrade); the repository URL and all existing links are unchanged.

---

## Executive snapshot

| What | Where |
| --- | --- |
| Purpose | Control-check a trade-level ledger against its aggregated summary and produce tamper-evident audit evidence |
| Implementation | Java 25+ (LTS; release target 25, CI on Temurin 25), `com.regcheck.*` packages, JDK standard library only at runtime |
| Rules | 23 catalogued rules in 6 check groups (schema, type, domain, threshold, uniqueness, reconciliation) |
| Profiles | 3 effective-dated JSON profiles: `configs/otc_trade_reporting.json`, `configs/ifrs9_ledger_recon.json`, `configs/internal_control_sox.json` |
| Tests | 125 JUnit 5 tests (unit, CLI, report, integrity, profile, property/fuzz), CI on Java 25 (Temurin) |
| Evidence | `audit_report.json` (schema v1.1) + `audit_report.md`, input SHA-256 fingerprints, canonical `report_sha256` |
| Exit codes | `0` pass / valid report · `1` validation failure or tampered report · `2` usage or input error |

---

## Why This Matters for Financial IT & TPM

Regulatory reporting is a control problem before it is a data problem. For an
Application Manager / TPM the questions that decide whether a submission is defensible
are operational: *did the control run before the deadline, were the inputs pinned to
fingerprints, was a break blocked or waived, by whom, and with what evidence?*

This repository is a compact, working answer to those questions:

- **Detective control design** — a declarative catalog of 23 rules across schema, type,
  domain, threshold, uniqueness and ledger-to-summary reconciliation, with explicit
  `ERROR` vs `WARNING` severities that map to *block submission* vs *correct by T+1*.
- **Reconciliation ownership** — group-level tie-outs per `(portfolio, currency)` with a
  declared tolerance, including a `0.00` zero-tolerance IFRS 9 profile, on exact
  `BigDecimal` arithmetic with a 50-digit `MathContext` so a break is real and never
  floating-point noise.
- **Control governance** — effective-dated JSON profiles for OTC trade reporting,
  IFRS 9 ledger reconciliation and SOX/ICOFR audit evidence; profile changes go through
  version control and the effective `parameters` are recorded in every report.
- **Audit evidence** — deterministic reports with input SHA-256 fingerprints and a
  canonical `report_sha256` verifiable with one command, with its limits stated plainly
  (tamper-evident, not a signature).
- **Operating model** — a TPM runbook for the T+0/T+1 batch gate, escalation, vendor
  feed incidents and evidence retention, plus five ADRs that record *why* the
  architecture is what it is (including the Python → Java migration and the Java 25 upgrade).
- **Runs where Java runs** — one JDK 25+ runtime, no installable dependency tree and no
  native/Python runtime assumptions: suitable for locked-down, Java-standardised
  enterprise environments.

| Regulatory profile (`configs/`) | Control it evidences | Defining setting |
| --- | --- | --- |
| [`otc_trade_reporting.json`](configs/otc_trade_reporting.json) | OTC derivatives trade reporting (CFTC/EMIR-style) | strict currency/instrument allow-lists, notional range, 2-decimal scale |
| [`ifrs9_ledger_recon.json`](configs/ifrs9_ledger_recon.json) | IFRS 9 ledger-to-subledger reconciliation | `reconciliation_tolerance: "0.00"` (exact tie-out) |
| [`internal_control_sox.json`](configs/internal_control_sox.json) | SOX/ICOFR internal-control audit evidence | tightened notional/net caps, `0.00` tolerance, 2-decimal scale |

Deep dives: [`docs/ADR.md`](docs/ADR.md) (design decisions incl. ADR-004 Java migration and ADR-005 Java 25 upgrade) ·
[`docs/TPM_RUNBOOK.md`](docs/TPM_RUNBOOK.md) (operational gate runbook) ·
[`configs/`](configs/) (regulatory profiles) ·
[`docs/SPECIFICATION.md`](docs/SPECIFICATION.md) (formal specification).

---

## Why this exists

Regulatory reporting runs on control evidence. OTC derivative trade reporting, financial
statement disclosures, and internal reporting packs are assembled from ledgers and
aggregates that move between systems, spreadsheets, and people. Three failure modes are
recurring and expensive:

1. **Silent data defects** — a missing column, a blank counterparty, a malformed date, or an
   out-of-range notional reaches the report because the upstream extract "looked fine".
2. **Broken tie-outs** — the ledger and the summary report drift apart (a dropped trade, a
   double count, a cancelled trade that was aggregated anyway, a rounding difference nobody
   explained).
3. **Weak audit trail** — the check was run, but there is no record of *which exact file*
   was checked, *with which thresholds*, *when*, and *which rows* failed. Reviewers and
   auditors then re-perform the work manually.

`regcheck` addresses all three with one small, deterministic command:

- **Schema, type, domain, threshold and uniqueness checks** on a trade-level ledger and its
  aggregated summary, expressed as a **declarative rule registry** of 23 catalogued rules.
- **Exact `java.math.BigDecimal` arithmetic everywhere** (50-digit `MathContext`,
  `ROUND_HALF_UP` policy, no binary float for money, no rounding during checks) with a
  documented quantization helper.
- **Ledger-to-summary reconciliation** per `(portfolio, currency)` group with an explicit
  tolerance and formal conservation invariants.
- **External JSON configuration profiles** (`--config`) for thresholds, allow-lists and
  tolerance; defaults stay 100% backwards compatible and CLI flags override the profile.
- **An audit-trail report** (`audit_report.md` and `audit_report.json`) that records the
  generation timestamp (UTC), SHA-256 fingerprints of every input file, the full parameter
  set, rule-by-rule results, every finding with its row number, the list of error rows, and
  a deterministic **`report_sha256` integrity hash**.
- **Report integrity verification** (`./regcheck --verify-report <path>`) that detects
  tampering with any field of a stored `audit_report.json`.
- **A machine-readable exit code** (`0` pass, `1` validation failure, `2` usage/input error)
  so the same check can run in CI pipelines and pre-submission gates.

Formal specification (data model, invariants, state machine, complexity, integrity protocol):
[`docs/SPECIFICATION.md`](docs/SPECIFICATION.md). Architecture decisions (ADRs):
[`docs/ADR.md`](docs/ADR.md). Operational gate runbook:
[`docs/TPM_RUNBOOK.md`](docs/TPM_RUNBOOK.md).

> All data in `sample_data/` is synthetic and fictional. This repository is a self-contained
> portfolio sample, not a production regulatory engine (see [Limitations](#limitations)).

---

## What it checks

| Layer | What is validated | Example rule ids |
| --- | --- | --- |
| Schema | Required columns present; required fields non-blank; datasets not empty | `SCHEMA_MISSING_COLUMN`, `SCHEMA_REQUIRED_FIELD`, `SCHEMA_EMPTY_DATASET` |
| Type & format | ISO dates (`YYYY-MM-DD`), finite decimal amounts, integer counts | `TYPE_INVALID_DATE`, `TYPE_INVALID_DECIMAL`, `TYPE_INVALID_INTEGER` |
| Domain codes | Currency allow-list, instrument type, trade status | `CURRENCY_INVALID`, `INSTRUMENT_INVALID`, `STATUS_INVALID` |
| Thresholds | Date window, notional minimum/maximum, absolute net amount cap, decimal scale | `DATE_OUT_OF_RANGE`, `AMOUNT_NOT_POSITIVE`, `AMOUNT_THRESHOLD_EXCEEDED`, `NET_AMOUNT_THRESHOLD_EXCEEDED`, `AMOUNT_PRECISION` |
| Uniqueness | `trade_id` uniqueness in the ledger, `(portfolio, currency)` uniqueness in the summary | `DUPLICATE_TRADE_ID`, `DUPLICATE_SUMMARY_KEY` |
| Reconciliation | Group counts, total notional, total net amount: ledger vs summary, within tolerance | `RECON_MISSING_IN_SUMMARY`, `RECON_MISSING_IN_LEDGER`, `RECON_COUNT_MISMATCH`, `RECON_NOTIONAL_MISMATCH`, `RECON_NET_MISMATCH` |

See the full [rule reference](#rule-reference) for all 23 rules.

---

## Architecture

```text
  trades.csv / trades.json          summary.csv / summary.json
  (trade-level ledger)              (aggregated report)
            |                                   |
            v                                   v
  +--------------------------------------------------------+
  |  com.regcheck.model                                    |
  |    Decimals (MathContext prec=50, HALF_UP),            |
  |    ValidationConfig, Finding, DatasetMeta,             |
  |    ValidationResult, Values (parsing helpers)          |
  |  com.regcheck.config                                   |
  |    ConfigLoader  JSON profile loader (--config)        |
  |  com.regcheck.json                                     |
  |    Json  reader + canonical/pretty writer (no deps)    |
  +--------------------------------------------------------+
            |
            v
  +--------------------------------------------------------+
  |  com.regcheck.rules                                    |
  |    RuleCatalog  23 RULE_DEFINITIONS + CHECK_GROUPS     |
  |    Rule / DatasetRule / RowRule / ReconciliationRule   |
  |    RuleRegistries  ordered rule registries             |
  +--------------------------------------------------------+
            |
            v
  +--------------------------------------------------------+
  |  com.regcheck.validator                                |
  |    DatasetLoader / CsvReader                           |
  |      read + UTF-8 + SHA-256 + shape metadata           |
  |    Validator.validateTrades()   iterate trade rules    |
  |    Validator.validateSummary()  iterate summary rules  |
  |    Validator.reconcile()        O(N+M) hash-map        |
  |      aggregation per (portfolio, currency) + compare   |
  +--------------------------------------------------------+
            |  ValidationResult (findings, reconciliation,
            |                    parameters, fingerprints)
            v
  +--------------------------------------------------------+
  |  com.regcheck.report                                   |
  |    Reports.buildReport()      JSON structure + check   |
  |                               summary + report_sha256  |
  |    Reports.renderMarkdown()   human-readable report    |
  |    Reports.writeReports()     audit_report.md + .json  |
  |    Reports.verifyReportFile() --verify-report verify   |
  +--------------------------------------------------------+
            |
            v
  out/audit_report.md   out/audit_report.json   exit code 0 / 1 / 2
```

### Repository layout

```text
reg-data-quality-checker/
├── src/main/java/com/regcheck/
│   ├── RegCheck.java        tool version (2.1.0)
│   ├── Main.java            java -jar entry point
│   ├── model/               data contracts, ValidationConfig, exact-decimal policy
│   ├── config/              external JSON configuration profile loader (--config)
│   ├── json/                minimal JSON reader/writer (canonical + pretty)
│   ├── rules/               rule catalog + rule implementations + registries (23 rules)
│   ├── validator/           dataset loading (CSV/JSON), rule orchestration, reconciliation
│   ├── report/              audit report builder (Markdown + JSON) + integrity verify
│   ├── cli/                 command-line parser and exit-code handling
│   └── util/                path helpers
├── src/test/java/com/regcheck/
│   ├── TestSupport.java            shared fixtures / CLI helper
│   ├── SampleAndSchemaTest.java    sample datasets + schema validation
│   ├── TypeAndDomainTest.java      type/format + domain-code validation
│   ├── ThresholdAndUniquenessTest.java
│   ├── ReconciliationTest.java
│   ├── InputFormatTest.java
│   ├── ReportTest.java
│   ├── CliTest.java
│   ├── ConfigProfileTest.java
│   ├── RegulatoryProfileTest.java
│   ├── RuleEngineAndDecimalTest.java
│   ├── ReportIntegrityTest.java
│   └── PropertyBasedTest.java      permutation, conservation, tamper, fuzz
├── configs/
│   ├── otc_trade_reporting.json    OTC derivatives trade reporting profile (strict domains)
│   ├── ifrs9_ledger_recon.json     IFRS 9 ledger-to-subledger recon (0.00 tolerance)
│   └── internal_control_sox.json   SOX/ICOFR audit evidence profile (tightened caps)
├── docs/
│   ├── SPECIFICATION.md   formal spec: invariants, state machine, complexity, hash
│   ├── ADR.md             architecture decision records (Decimal, stdlib, integrity, Java migration)
│   └── TPM_RUNBOOK.md     T+0/T+1 batch gate, ERROR/WARNING triage, vendor incidents, evidence
├── benchmarks/
│   ├── Benchmark.java     synthetic 10k/100k-row throughput & scaling benchmark
│   └── results.json       recorded benchmark results (Java 25, Linux amd64)
├── sample_data/
│   ├── trades.csv         24 synthetic trades (clean pass case)
│   ├── summary.csv        matching summary (7 portfolio/currency groups)
│   └── failing/
│       ├── trades.csv     20 synthetic trades with deliberate violations
│       └── summary.csv    summary with deliberate count/notional/net mismatches
├── .github/workflows/
│   └── ci.yml             GitHub Actions: Maven tests + sample runs on Java 25, javac-only build
├── pom.xml                Maven build (Java 25 release target, JUnit 5 test dependency)
├── build.sh               javac-only build (jar + benchmark; optional test run)
├── regcheck               CLI launcher script (uses out/ or target/ jar)
├── LICENSE
└── README.md
```

---

## Quick start

**Requirements:** JDK 25 or newer (CI verifies JDK 25 LTS on Temurin). No runtime
dependencies to download.

```bash
git clone https://github.com/sweric91/reg-data-quality-checker.git
cd reg-data-quality-checker

# 0) Build — javac only (no Maven needed), produces out/regcheck.jar
./build.sh
#    ...or with Maven: mvn -q package   (produces target/regcheck.jar)

# 1) Clean sample: expect PASS and exit code 0
./regcheck --trades sample_data/trades.csv \
  --summary sample_data/summary.csv \
  --out-dir out/clean

# 2) Failing sample: expect FAIL and exit code 1
./regcheck --trades sample_data/failing/trades.csv \
  --summary sample_data/failing/summary.csv \
  --out-dir out/failing

# 3) With a shipped regulatory configuration profile (or any JSON profile)
./regcheck --trades sample_data/trades.csv \
  --summary sample_data/summary.csv \
  --config configs/otc_trade_reporting.json \
  --out-dir out/clean

# 4) Verify the integrity hash of a generated report (exit 0 valid / 1 tampered)
./regcheck --verify-report out/clean/audit_report.json

# 5) Unit + property-based tests (JUnit 5, 125 tests)
mvn verify
#    ...or without Maven (needs the JUnit console launcher jar):
JUNIT_JAR=/path/to/junit-platform-console-standalone-1.14.5.jar ./build.sh test

# 6) Synthetic performance benchmark (10,000 and 100,000 rows)
java -cp out/classes:out/bench-classes Benchmark
```

You can also run the jar directly without the launcher:

```bash
java -jar out/regcheck.jar --trades sample_data/trades.csv --summary sample_data/summary.csv --out-dir out/
# or, after Maven build:
java -jar target/regcheck.jar --trades sample_data/trades.csv --summary sample_data/summary.csv --out-dir out/
```

`--input`, `--recon` and `--output` are accepted as aliases of `--trades`, `--summary` and
`--out-dir`.

### Input contracts

`trades` dataset (CSV with a header row, or JSON array of objects):

| Column | Type | Notes |
| --- | --- | --- |
| `trade_id` | string | Required; must be unique across the ledger |
| `trade_date` | date | Required; strict `YYYY-MM-DD`; must fall inside the reporting window |
| `portfolio` | string | Required; part of the reconciliation group key |
| `instrument_type` | enum | Required; default allow-list: `BOND`, `CDS`, `EQUITY_SWAP`, `FX_FORWARD`, `FX_SWAP`, `IRS` |
| `currency` | ISO 4217 | Required; default allow-list: `AUD`, `CAD`, `CHF`, `CNY`, `EUR`, `GBP`, `HKD`, `JPY`, `KRW`, `SGD`, `USD` |
| `notional_amount` | decimal | Required; must be `>= min_notional` and `<= max_notional`; at most 2 decimal places by default |
| `net_amount` | decimal | Required; `abs(net_amount) <= max_abs_net_amount`; signed |
| `counterparty_id` | string | Required |
| `status` | enum | Required; default allow-list: `ACTIVE`, `MATURED`, `CANCELLED` |

`summary` dataset:

| Column | Type | Notes |
| --- | --- | --- |
| `portfolio` | string | Required; group key with `currency`; unique per summary |
| `currency` | ISO 4217 | Required; group key with `portfolio` |
| `trade_count` | integer | Required; must not be negative |
| `total_notional` | decimal | Required; must not be negative |
| `total_net_amount` | decimal | Required; signed |

JSON inputs are arrays of objects, for example:

```json
[
  {
    "trade_id": "TR-2026-0001",
    "trade_date": "2026-01-05",
    "portfolio": "RATES-KRW",
    "instrument_type": "IRS",
    "currency": "KRW",
    "notional_amount": "5000000000.00",
    "net_amount": "12500000.00",
    "counterparty_id": "CP-001",
    "status": "ACTIVE"
  }
]
```

Decimal values should be passed as strings in JSON to avoid binary floating-point
rounding; numbers are also accepted and parsed exactly as `BigDecimal` from their text form.

---

## CLI reference

```text
./regcheck --trades PATH --summary PATH [options]
java -jar out/regcheck.jar --trades PATH --summary PATH [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `--trades PATH` (alias `--input`) | required* | Trade-level ledger dataset (`.csv` or `.json`) |
| `--summary PATH` (alias `--recon`) | required* | Aggregated summary dataset (`.csv` or `.json`) |
| `--out-dir DIR` (alias `--output`) | `out` | Output directory for `audit_report.md` and `audit_report.json` |
| `--config PATH` | none | JSON configuration profile (thresholds, allow-lists, tolerance); CLI flags override it |
| `--verify-report PATH` | none | Verify the `report_sha256` of an existing `audit_report.json` and exit (no validation run) |
| `--date-from YYYY-MM-DD` | `2020-01-01` | Earliest allowed `trade_date` (inclusive) |
| `--date-to YYYY-MM-DD` | `2030-12-31` | Latest allowed `trade_date` (inclusive) |
| `--min-notional DECIMAL` | `0.01` | Minimum allowed `notional_amount` |
| `--max-notional DECIMAL` | `10000000000` | Maximum allowed `notional_amount` |
| `--max-abs-net DECIMAL` | `1000000000` | Maximum allowed absolute `net_amount` |
| `--tolerance DECIMAL` | `0.01` | Reconciliation tolerance per group and metric |
| `--max-decimal-places INT` | `2` | Decimal scale before `AMOUNT_PRECISION` warns |
| `--allowed-currencies CSV` | `AUD,CAD,CHF,CNY,EUR,GBP,HKD,JPY,KRW,SGD,USD` | Allowed currency codes |
| `--allowed-instruments CSV` | `BOND,CDS,EQUITY_SWAP,FX_FORWARD,FX_SWAP,IRS` | Allowed instrument types |
| `--allowed-statuses CSV` | `ACTIVE,MATURED,CANCELLED` | Allowed trade statuses |
| `--excluded-statuses CSV` | `CANCELLED` | Statuses excluded from reconciliation aggregation (`""` for none) |
| `--fail-on-warning` | off | Treat `PASS_WITH_WARNINGS` as exit code `1` |
| `--timestamp ISO-8601` | current UTC time | Override the report timestamp for reproducible reports |
| `--quiet` | off | Suppress the console summary |
| `--version` | | Print the version (`regcheck 2.1.0`) |
| `-h, --help` | | Print usage and exit |

\* `--trades` and `--summary` are required only for a validation run; `--verify-report`
is a standalone mode that needs neither.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Validation passed (`PASS`, or `PASS_WITH_WARNINGS` without `--fail-on-warning`); or `--verify-report` confirmed a valid report |
| `1` | Validation failed (at least one `ERROR`, or warnings with `--fail-on-warning`); or `--verify-report` detected a tampered/invalid report |
| `2` | Usage or input error: missing/unreadable file, unsupported format, invalid configuration, unreadable report |

### Validation status

| Status | Condition |
| --- | --- |
| `PASS` | No findings |
| `PASS_WITH_WARNINGS` | No `ERROR` findings, at least one `WARNING` |
| `FAIL` | At least one `ERROR` finding |

---

## Configuration profiles (`--config`)

A profile is a flat JSON object using the same keys as the report's `parameters`
block. Every key is optional; omitted keys keep the defaults (so `{}` is identical to
running without a profile). Explicit CLI flags override values from the profile:

```text
defaults  <  --config profile  <  explicit CLI flags
```

```json
{
  "date_from": "2026-01-01",
  "date_to": "2026-12-31",
  "min_notional": "0.01",
  "max_notional": "500000000",
  "max_abs_net_amount": "10000000",
  "allowed_currencies": ["USD", "EUR", "KRW"],
  "allowed_instruments": ["IRS", "FX_FORWARD"],
  "allowed_statuses": ["ACTIVE", "MATURED", "CANCELLED"],
  "excluded_statuses": ["CANCELLED"],
  "reconciliation_tolerance": "0.01",
  "max_decimal_places": 2
}
```

Decimal values may be JSON strings or numbers (numbers are decoded directly to exact
`BigDecimal`). Unknown keys, wrong types, non-finite decimals, empty allow-lists and
inconsistent ranges are rejected with exit code `2`. The effective configuration is
recorded in the report's `parameters` block.

### Shipped regulatory profiles (`configs/`)

Three ready-to-use profiles come with the repository. Each is a complete profile
(all 11 schema keys) validated by the unit tests against `ValidationConfig`, and each
passes the clean sample and blocks the failing sample:

| Profile | Control purpose | Key parameters |
| --- | --- | --- |
| [`configs/otc_trade_reporting.json`](configs/otc_trade_reporting.json) | OTC derivatives trade reporting (CFTC/EMIR-style): strict currency and instrument allow-lists, notional range, 2-decimal scale | Currencies `AUD CAD CHF EUR GBP JPY KRW SGD USD`; instruments `CDS FX_FORWARD FX_SWAP IRS`; notional `100,000.00 – 10,000,000,000.00`; `max_abs_net_amount 50,000,000.00`; tolerance `0.01`; `max_decimal_places 2` |
| [`configs/ifrs9_ledger_recon.json`](configs/ifrs9_ledger_recon.json) | IFRS 9 ledger-to-subledger reconciliation: exact, **zero-tolerance** tie-out | `reconciliation_tolerance "0.00"`; default currency and instrument allow-lists; notional `0.01 – 10,000,000,000.00`; `max_decimal_places 2` |
| [`configs/internal_control_sox.json`](configs/internal_control_sox.json) | SOX/ICOFR internal-control audit evidence: tightened thresholds and exact tie-out | notional `10,000.00 – 8,000,000,000.00`; `max_abs_net_amount 25,000,000.00`; tolerance `0.00`; `max_decimal_places 2` |

```bash
./regcheck --trades trades.csv --summary summary.csv \
  --config configs/ifrs9_ledger_recon.json --out-dir out/ifrs9
```

Thresholds are applied to the amount as reported (no currency conversion), so calibrate
them per reporting currency and portfolio. Changing a profile is a versioned change
(PR + control-owner approval); the TPM gate procedure is in
[`docs/TPM_RUNBOOK.md`](docs/TPM_RUNBOOK.md).

---

## Report integrity (`report_sha256` & `--verify-report`)

`audit_report.json` includes a top-level `report_sha256` field: the SHA-256 digest of
the canonical JSON serialization of the whole report payload excluding `report_sha256`
itself (object keys sorted, compact `,`/`:` separators, UTF-8, no ASCII escaping).
The payload covers `inputs[].sha256` fingerprints, `parameters`, `checks`,
`findings`, `error_rows` and `reconciliation`, so any semantic change to the report
changes the digest. Formatting/key-order changes in the file do not.

```bash
# Verify a report: exit 0 = VALID, 1 = INVALID/tampered, 2 = unreadable
./regcheck --verify-report out/clean/audit_report.json
```

```text
regcheck 2.1.0 - report integrity verification
Report: out/clean/audit_report.json
Tool: regcheck 2.1.0 (report schema v1.1)
Reported overall status: PASS
Stored report_sha256:   17fc69c537d128f2ebdab0bfe7194f66f5dd601d3d054f77ba541baf8c2b0fc6
Computed report_sha256: 17fc69c537d128f2ebdab0bfe7194f66f5dd601d3d054f77ba541baf8c2b0fc6
Integrity: VALID - report payload matches its SHA-256 integrity hash

Input fingerprint cross-check (informational; does not change report_sha256 validity):
  trades   MATCH    sha256=adf6fbd762c15f4f... path=sample_data/trades.csv
  summary  MATCH    sha256=9295928ba1020774... path=sample_data/summary.csv
```

`report_sha256` is an unkeyed hash: it is tamper-evident against corruption and
modification of a stored report, but an actor who edits the report *and* recomputes
the hash can produce a self-consistent file. For non-repudiation, sign the digest
externally (HMAC/KMS key or detached signature).

The canonical JSON writer in `com.regcheck.json.Json` reproduces the exact byte layout
used for hashing (sorted keys, compact separators, UTF-8, Python-`json`-compatible string
escaping) so existing Python-generated reports remain verifiable: the Java CLI verified
reports produced by the previous tool version byte-for-byte during the migration.

---

## Exact decimal arithmetic

All monetary values, thresholds and reconciliation sums use `java.math.BigDecimal`;
no binary `float`/`double` is involved:

- CSV values parse from their exact text; JSON fractional numbers are decoded directly
  to `BigDecimal` (literal scale preserved); programmatic doubles convert through
  `BigDecimal.valueOf(x)` (their shortest decimal string form).
- Every validation/reconciliation run applies `Decimals.CONTEXT =
  MathContext(50, RoundingMode.HALF_UP)`, so realistic portfolio sums are exact with no
  intermediate rounding.
- Checks compare exact decimals; nothing is quantized before comparison. `HALF_UP` is the
  declared policy for explicit quantization (`Decimals.quantizeDecimal`).
- Reports serialize decimals as plain base-10 strings (`BigDecimal.toPlainString()`),
  never scientific notation.

> Note: `BigDecimal` has no signed zero, so an input literal `-0.00` is normalized to
> `0.00` in findings (the Python implementation printed `-0.00`). This is documented in
> ADR-004 / ADR-005; it does not affect validation decisions.

---

## Declarative rule engine

All 23 rules live in `com.regcheck.rules.RuleCatalog` as `RuleDefinition` metadata plus
rule classes implementing `DatasetRule` / `RowRule` (`ruleIds()` + `evaluate(context)`)
or `ReconciliationRule` (`evaluateGroup(context)`). `Validator` orchestrates typed
contexts (`DatasetContext`, `RowContext`, `GroupReconciliationContext`) and iterates
ordered registries (`TRADE_DATASET_RULES`, `TRADE_ROW_RULES`, `SUMMARY_DATASET_RULES`,
`SUMMARY_ROW_RULES`, `RECONCILIATION_RULES`) held in `RuleRegistries`. In the static
initializer the registry is checked against the catalog: every rule id must be implemented
and no rule may emit an undeclared id. Adding a rule means declaring it in
`RULE_DEFINITIONS`, implementing the interface, and adding it to a registry.

---

## Sample output

Console output for the clean sample:

```text
regcheck 2.1.0 - regulatory reporting data quality check
Overall status: PASS (errors: 0, warnings: 0)

Inputs
  trades   rows=24    errors=0   warnings=0   sha256=adf6fbd762c15f4f...
  summary  rows=7     errors=0   warnings=0   sha256=9295928ba1020774...
  reconciliation: 7/7 groups matched (status: PASS, tolerance: 0.01)

Reports
  out/clean/audit_report.md
  out/clean/audit_report.json
  report_sha256: 17fc69c537d128f2ebdab0bfe7194f66f5dd601d3d054f77ba541baf8c2b0fc6
```

(The hash shown is for `--timestamp 2026-12-18T12:00:00Z`; without a fixed timestamp the
`generated_at_utc` field — and therefore the hash — changes with the run time.)

Excerpt from `audit_report.md` for the failing sample:

```markdown
# Regulatory Data Quality Audit Report

- **Overall status:** `FAIL`
- **Generated (UTC):** `2026-12-18T12:00:00Z`
- **Tool:** `regcheck 2.1.0` (report schema v1.1)
- **Summary:** 16 error(s), 1 warning(s) across 26 data row(s), 23 rules evaluated

## 1. Inputs and Integrity Fingerprints

| Dataset | Path | Format | Rows | Size (bytes) | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| trades | `sample_data/failing/trades.csv` | csv | 20 | 1673 | `9628a9f0472350fdfb865b2b2e454973b8d56b7e2bbb302b6aac9aa5269bb37c` |
| summary | `sample_data/failing/summary.csv` | csv | 6 | 283 | `5bb91fa1cdc454695ca22c638c81cf7d4358d046e91ace643ac9b417065342db` |

## 5. Findings

| # | Severity | Rule | Dataset | Row | Field | Value | Message |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | ERROR | AMOUNT_THRESHOLD_EXCEEDED | trades | 4 | notional_amount | 12500000000.00 | notional_amount 12500000000.00 exceeds the configured threshold 10000000000. |
| 2 | ERROR | CURRENCY_INVALID | trades | 5 | currency | ZZZ | Currency code 'ZZZ' is not in the allowed list: AUD, CAD, ..., USD. |
| 3 | ERROR | DATE_OUT_OF_RANGE | trades | 9 | trade_date | 2019-11-28 | trade_date 2019-11-28 is outside the allowed window 2020-01-01 to 2030-12-31. |
...
| 17 | ERROR | RECON_NOTIONAL_MISMATCH | reconciliation | - | total_notional | RATES-USD/USD | portfolio='RATES-USD', currency='USD': ledger total notional 25000000.00 vs summary 26000000.00 (difference -1000000.00, tolerance 0.01). |

## 6. Error Rows

- **trades:** rows 4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18
- **summary:** none
```

### Audit report JSON structure

`audit_report.json` is the machine-readable twin of the Markdown report:

| Field | Content |
| --- | --- |
| `report_schema_version`, `tool` | Report schema version and tool name/version |
| `generated_at_utc` | Generation timestamp in UTC (`YYYY-MM-DDTHH:MM:SSZ`) |
| `overall_status` | `PASS`, `PASS_WITH_WARNINGS`, or `FAIL` |
| `counts` | Error/warning counts, datasets, rows evaluated, rules evaluated, findings total |
| `parameters` | Every threshold and allow-list used for the run |
| `inputs[]` | Per dataset: `dataset`, `path`, `format`, `sha256`, `size_bytes`, `row_count`, `columns` |
| `checks[]` | Per check group: `id`, `title`, `rules_evaluated`, `rules`, `errors`, `warnings`, `status` |
| `findings[]` | `severity`, `rule`, `check`, `dataset`, `row`, `field`, `value`, `message` |
| `error_rows` | Sorted row numbers with `ERROR` findings, per dataset (`trades`, `summary`) |
| `reconciliation` | `status`, `tolerance`, `totals`, and per-group `groups[]` detail |
| `report_sha256` | Deterministic SHA-256 of the canonical report payload (all fields above; excludes itself) |

`row` is the 1-based record number inside its dataset. For CSV files the first data row
after the header is row 1 (the header is not counted). For JSON arrays the first object is
row 1. Dataset-level findings (for example a missing column) carry `row: null`.

---

## Rule reference

All 23 rules are defined in one catalog in `src/main/java/com/regcheck/rules/RuleCatalog.java`;
the report's check summary and the static registry consistency check are generated from the
same catalog.

| Rule | Check group | Severity | Description |
| --- | --- | --- | --- |
| `SCHEMA_MISSING_COLUMN` | Schema | ERROR | A required column is missing from the dataset header |
| `SCHEMA_EMPTY_DATASET` | Schema | ERROR | The dataset has a header but contains no data rows |
| `SCHEMA_REQUIRED_FIELD` | Schema | ERROR | A required field is blank or missing on a row |
| `TYPE_INVALID_DATE` | Type | ERROR | A date value cannot be parsed as strict ISO `YYYY-MM-DD` |
| `TYPE_INVALID_DECIMAL` | Type | ERROR | An amount value cannot be parsed as a finite decimal number |
| `TYPE_INVALID_INTEGER` | Type | ERROR | A count value cannot be parsed as an integer |
| `CURRENCY_INVALID` | Domain | ERROR | Currency code not in the configured ISO 4217 allow-list |
| `INSTRUMENT_INVALID` | Domain | ERROR | Instrument type not in the configured allow-list |
| `STATUS_INVALID` | Domain | ERROR | Trade status not in the configured allow-list |
| `DATE_OUT_OF_RANGE` | Threshold | ERROR | Trade date outside the configured reporting window |
| `AMOUNT_NOT_POSITIVE` | Threshold | ERROR | Notional below the configured minimum (zero or negative by default) |
| `AMOUNT_THRESHOLD_EXCEEDED` | Threshold | ERROR | Notional exceeds the configured upper threshold |
| `NET_AMOUNT_THRESHOLD_EXCEEDED` | Threshold | ERROR | Absolute net amount exceeds the configured upper threshold |
| `SUMMARY_TOTAL_NEGATIVE` | Threshold | ERROR | Summary `total_notional` is negative |
| `NEGATIVE_TRADE_COUNT` | Threshold | ERROR | Summary `trade_count` is negative |
| `AMOUNT_PRECISION` | Threshold | WARNING | Amount carries more decimal places than the configured scale (default 2) |
| `DUPLICATE_TRADE_ID` | Uniqueness | ERROR | `trade_id` appears more than once in the ledger |
| `DUPLICATE_SUMMARY_KEY` | Uniqueness | ERROR | `(portfolio, currency)` appears more than once in the summary |
| `RECON_MISSING_IN_SUMMARY` | Reconciliation | ERROR | An eligible ledger group has no corresponding summary row |
| `RECON_MISSING_IN_LEDGER` | Reconciliation | ERROR | A summary row has no eligible ledger trades behind it |
| `RECON_COUNT_MISMATCH` | Reconciliation | ERROR | Trade counts differ for a group |
| `RECON_NOTIONAL_MISMATCH` | Reconciliation | ERROR | Total notional differs beyond tolerance |
| `RECON_NET_MISMATCH` | Reconciliation | ERROR | Total net amount differs beyond tolerance |

---

## Reconciliation semantics

The reconciliation step is the core control, so its rules are stated explicitly:

1. **Eligibility.** A ledger row enters the aggregation only if it has *no* `ERROR`-level
   finding. A single malformed row cannot silently inflate a group total; it is reported
   as a finding and listed in `error_rows`. `WARNING`-level findings do not exclude a row.
2. **Status filter.** Eligible trades whose `status` is in `excluded_statuses`
   (default: `CANCELLED`) are excluded from aggregation. The report records how many rows
   were excluded for errors and how many for status.
3. **Grouping.** Trades are grouped by `(portfolio, currency)` and aggregated to
   `trade_count`, `total_notional`, and `total_net_amount`.
4. **Comparison.** Each group present in either dataset is compared. A metric is flagged
   only when `abs(ledger - summary) > tolerance`; a difference **equal to** the tolerance
   passes. A group missing from either side is reported with its own rule.
5. **Totals.** Overall totals and differences are reported for context, and every group's
   ledger value, summary value, difference, and status (`MATCHED`, `MISMATCH`,
   `MISSING_IN_SUMMARY`, `MISSING_IN_LEDGER`) appear in the report.

---

## Sample datasets

Both datasets are entirely fictional and were generated for this repository.

### `sample_data/` — clean pass case

- **24 trades** across four portfolios (`RATES-KRW`, `RATES-USD`, `FX-G10`, `CREDIT-APAC`),
  five currencies, four instrument types, dates from 2026-01 to 2026-11.
- **22 eligible trades** across **7 `(portfolio, currency)` groups**; **2 trades are
  `CANCELLED`** and are excluded from the summary (rows 22 and 24), demonstrating the
  status filter.
- `summary.csv` holds matching group counts, notional, and net totals.
- Expected result: `PASS`, 0 findings, exit code `0`.

### `sample_data/failing/` — intentional mismatch case

- **20 trades** containing one deliberate violation per rule family: notional above
  threshold (row 4), unsupported currency `ZZZ` (row 5), date outside the window (row 9),
  non-positive notional (row 10), invalid status (row 11), duplicate `trade_id` (row 12),
  impossible date `2026-13-40` (row 13), non-numeric notional `N/A` (row 14), invalid
  instrument (row 15), net amount above threshold (row 16), excess decimal scale
  (row 17, warning), blank counterparty (row 18), plus one `CANCELLED` trade (row 19) that
  is correctly excluded.
- `summary.csv` (6 rows) contains deliberate reconciliation breaks:
  - `FX-G10 / USD` — net amount mismatch (ledger `-12000.00` vs summary `6500.00`)
  - `RATES-KRW / KRW` — trade count mismatch (ledger `2` vs summary `3`)
  - `RATES-USD / USD` — notional mismatch (ledger `25000000.00` vs summary `26000000.00`);
    its net difference of `-0.002` stays within the `0.01` tolerance and is *not* flagged,
    demonstrating tolerance handling
  - `FX-G10 / GBP` — ledger group missing from the summary
  - `CREDIT-APAC / JPY` — summary row with no eligible ledger trades
- Expected result: `FAIL`, 16 errors, 1 warning, 17 findings, exit code `1`.

---

## Performance benchmark

`benchmarks/Benchmark.java` generates deterministic clean synthetic datasets (seed
`20261218`) and measures `Validator.validate()` end-to-end (CSV load + SHA-256 + rules +
reconciliation) plus `Reports.buildReport()`. Recorded results (Java 25.0.5.1 Temurin,
Linux amd64, 3 repeats, median; see `benchmarks/results.json`):

| Trades rows | Summary groups | validate median (s) | validate min (s) | report median (s) | Total median (s) | Trades/sec | Scaling vs 10k | Allocated MB/run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 9 | 0.0917 | 0.0847 | 0.0011 | 0.0963 | 109,103 | 1.00x | 49.3 |
| 100,000 | 9 | 0.4863 | 0.3937 | 0.0008 | 0.4870 | 205,644 | 5.31x | 488.2 |

10× rows → 5.31× validate time (ratio-to-linear 0.53), consistent with the
`O(N + M)` hash-map reconciliation described in
[`docs/SPECIFICATION.md`](docs/SPECIFICATION.md) (the larger size benefits from JIT
warm-up). Timings are hardware-dependent; rebuild and run
`java -cp out/classes:out/bench-classes Benchmark` to reproduce on your machine.

For reference, the previous Python 3.12 implementation measured 1.6013 s median validate
time for 100,000 rows on its recorded machine; the Java run above is ≈3× faster on the
same workload shape (different host, so treat as directional).

---

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main`, pull request, and manual
dispatch:

- **Test matrix:** Java `25` (Temurin) on `ubuntu-latest`.
  - `mvn -B -ntp verify` must pass — 125 JUnit 5 tests in total across 12 test classes
    (unit, schema/type/domain/threshold/uniqueness/reconciliation, config profiles,
    regulatory profiles, report, report integrity, CLI, and property/fuzz tests).
  - The clean sample must exit `0`; the failing sample must exit `1` (asserted by the
    workflow); the OTC profile run must exit `0`.
  - `--verify-report` must exit `0` for untampered reports and `1` for a tampered copy.
  - Audit reports are uploaded as workflow artifacts.
- **javac-only job:** JDK 25, `./build.sh` (no Maven), `./regcheck --version`, clean
  sample run and `--verify-report` — proving the zero-build-tool path works.

Known limitations of CI coverage: outcomes are verified on Linux only. The code targets
Java 25 bytecode/APIs (`--release 25`) and is exercised on JDK 25 (Temurin); older JDKs
(17, 21) are not in the matrix.

---

## Design decisions

- **JDK standard library only at runtime.** No install step, no runtime supply-chain
  surface, runs anywhere a JDK 25+ is available (including locked-down corporate
  environments). JUnit 5 is a test-scope dependency only.
- **Exact decimal arithmetic.** All amounts are parsed and summed as `BigDecimal` inside a
  50-digit `MathContext`, never binary floating point; JSON numbers are decoded directly
  into `BigDecimal`; rounding occurs only through an explicit policy helper.
- **Declarative rule registry.** Every rule is a catalogued object behind `DatasetRule` /
  `RowRule` / `ReconciliationRule` interfaces; the orchestrator has no per-rule branches
  and the registry is verified against the catalog in a static initializer.
- **Strict, explicit formats.** Dates must be `YYYY-MM-DD`; currency and status codes are
  matched exactly against allow-lists (no implicit case folding).
- **Deterministic output.** Findings are sorted by dataset, row, rule, and field; groups
  by key. With a fixed `--timestamp`, the JSON report and its `report_sha256` are
  byte-for-byte reproducible for identical inputs.
- **Fingerprint-based evidence.** Every report carries SHA-256 digests and byte sizes of
  the input files, binding the findings to the exact data that was evaluated, plus a
  canonical `report_sha256` covering the whole report payload.
- **Single rule catalog.** Rule ids, check groups, severities and descriptions are
  declared once and shared by the validator, the report, and this documentation.
- **Formal specification + property tests.** Conservation invariants, state transitions
  and complexity are written in `docs/SPECIFICATION.md` and exercised by randomized
  property tests in `src/test/java/com/regcheck/PropertyBasedTest.java`.
- **Documented decisions and operating model.** The load-bearing choices (exact
  `BigDecimal`, zero-dependency standard-library architecture, SHA-256 integrity evidence
  vs PKI signatures, and the Python → Java migration) are recorded in
  [`docs/ADR.md`](docs/ADR.md); the T+0/T+1 gate, triage, vendor incident and
  evidence-retention procedures are in [`docs/TPM_RUNBOOK.md`](docs/TPM_RUNBOOK.md).

---

## Limitations

- The datasets are flat files (`.csv`, `.json`). Database extractors, file watchers, and
  scheduling are intentionally out of scope.
- Notional thresholds are applied to the amount as reported, without currency conversion.
  For multi-currency books, set thresholds appropriate to the reporting convention or
  normalise to the reporting currency upstream.
- Reconciliation compares one ledger file against one summary file at group level. It does
  not perform trade-level matching between two ledgers.
- A CSV row with extra cells beyond the header is not flagged; extra cells are ignored.
- `regcheck` validates structure, domains, thresholds, and tie-outs. It does not validate
  business meaning (for example whether a notional is *plausible* for an instrument) and
  it is not a substitute for regulatory review, sign-off, or a production control
  framework.
- `report_sha256` is an unkeyed hash for tamper evidence, not a cryptographic signature;
  an actor who edits a report and recomputes the hash yields a self-consistent file.
  Sign the digest externally (HMAC/KMS key or detached signature) when non-repudiation is
  required.
- `BigDecimal` has no signed zero: `-0.00` is normalized to `0.00` (the Python version
  preserved the sign in findings). Validation decisions are identical.
- JSON dataset parsing is strict RFC 8259 JSON (plus `NaN`/`Infinity` literals accepted
  for parity with Python's `json` module); comments and trailing commas are rejected.

---

## License

MIT — see [LICENSE](LICENSE).
