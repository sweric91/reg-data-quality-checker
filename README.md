# reg-data-quality-checker

[![CI](https://github.com/sweric91/reg-data-quality-checker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/sweric91/reg-data-quality-checker/actions/workflows/ci.yml)

Lightweight Python validation & audit-trail toolkit for regulatory reporting datasets
(schema, threshold, reconciliation, and audit report).

Pure Python 3 standard library. No third-party dependencies.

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
  aggregated summary.
- **Ledger-to-summary reconciliation** per `(portfolio, currency)` group with an explicit
  tolerance.
- **An audit-trail report** (`audit_report.md` and `audit_report.json`) that records the
  generation timestamp (UTC), SHA-256 fingerprints of every input file, the full parameter
  set, rule-by-rule results, every finding with its row number, and the list of error rows.
- **A machine-readable exit code** (`0` pass, `1` validation failure, `2` usage/input error)
  so the same check can run in CI pipelines and pre-submission gates.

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
  +-------------------------------------------------------+
  |  regcheck.validator                                   |
  |    load_dataset()      read + SHA-256 + shape metadata|
  |    validate_trades()   schema -> type -> domain ->    |
  |                        thresholds -> uniqueness       |
  |    validate_summary()  same contract for summary      |
  |    reconcile()         aggregate eligible ledger rows |
  |                        per (portfolio, currency) and  |
  |                        compare with summary, tol.     |
  +-------------------------------------------------------+
            |  ValidationResult (findings, reconciliation,
            |                    parameters, fingerprints)
            v
  +-------------------------------------------------------+
  |  regcheck.report                                      |
  |    build_report()      JSON structure + check summary |
  |    render_markdown()   human-readable audit report    |
  |    write_reports()     audit_report.md + .json        |
  +-------------------------------------------------------+
            |
            v
  out/audit_report.md   out/audit_report.json   exit code 0 / 1 / 2
```

### Repository layout

```text
reg-data-quality-checker/
├── regcheck/
│   ├── __init__.py        package version
│   ├── __main__.py        python3 -m regcheck entry point
│   ├── validator.py       dataset loading, rule catalog, validation, reconciliation
│   ├── report.py          audit report builder (Markdown + JSON)
│   └── cli.py             argparse CLI and exit-code handling
├── sample_data/
│   ├── trades.csv         24 synthetic trades (clean pass case)
│   ├── summary.csv        matching summary (7 portfolio/currency groups)
│   └── failing/
│       ├── trades.csv     20 synthetic trades with deliberate violations
│       └── summary.csv    summary with deliberate count/notional/net mismatches
├── tests/
│   └── test_validator.py  79 unittest cases (unit + report + CLI)
├── .github/workflows/
│   └── ci.yml             GitHub Actions: tests + sample runs on Python 3.10-3.12
├── pyproject.toml
├── LICENSE
└── README.md
```

---

## Quick start

Requirements: Python 3.9 or newer (CI verifies 3.10, 3.11, and 3.12). Nothing to install.

```bash
git clone https://github.com/sweric91/reg-data-quality-checker.git
cd reg-data-quality-checker

# 1) Clean sample: expect PASS and exit code 0
python3 -m regcheck \
  --trades sample_data/trades.csv \
  --summary sample_data/summary.csv \
  --out-dir out/clean

# 2) Failing sample: expect FAIL and exit code 1
python3 -m regcheck \
  --trades sample_data/failing/trades.csv \
  --summary sample_data/failing/summary.csv \
  --out-dir out/failing

# 3) Unit tests
python3 -m unittest discover -s tests -v
```

Optional editable install (exposes the `regcheck` console script):

```bash
pip install -e .
regcheck --trades sample_data/trades.csv --summary sample_data/summary.csv --out-dir out/
```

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
rounding; numbers are also accepted and parsed as decimals from their text form.

---

## CLI reference

```text
python3 -m regcheck --trades PATH --summary PATH [options]
```

| Option | Default | Description |
| --- | --- | --- |
| `--trades PATH` | required | Trade-level ledger dataset (`.csv` or `.json`) |
| `--summary PATH` | required | Aggregated summary dataset (`.csv` or `.json`) |
| `--out-dir DIR` | `out` | Output directory for `audit_report.md` and `audit_report.json` |
| `--date-from YYYY-MM-DD` | `2020-01-01` | Earliest allowed `trade_date` (inclusive) |
| `--date-to YYYY-MM-DD` | `2030-12-31` | Latest allowed `trade_date` (inclusive) |
| `--min-notional DECIMAL` | `0.01` | Minimum allowed `notional_amount` |
| `--max-notional DECIMAL` | `10000000000` | Maximum allowed `notional_amount` |
| `--max-abs-net DECIMAL` | `1000000000` | Maximum allowed absolute `net_amount` |
| `--tolerance DECIMAL` | `0.01` | Reconciliation tolerance per group and metric |
| `--allowed-currencies CSV` | `AUD,CAD,CHF,CNY,EUR,GBP,HKD,JPY,KRW,SGD,USD` | Allowed currency codes |
| `--fail-on-warning` | off | Treat `PASS_WITH_WARNINGS` as exit code `1` |
| `--timestamp ISO-8601` | current UTC time | Override the report timestamp for reproducible reports |
| `--quiet` | off | Suppress the console summary |
| `--version` | | Print the version |

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Validation passed: `PASS`, or `PASS_WITH_WARNINGS` (without `--fail-on-warning`) |
| `1` | Validation failed: at least one `ERROR`, or warnings with `--fail-on-warning` |
| `2` | Usage or input error: missing/unreadable file, unsupported format, invalid configuration |

### Validation status

| Status | Condition |
| --- | --- |
| `PASS` | No findings |
| `PASS_WITH_WARNINGS` | No `ERROR` findings, at least one `WARNING` |
| `FAIL` | At least one `ERROR` finding |

---

## Sample output

Console output for the clean sample:

```text
regcheck 1.0.0 - regulatory reporting data quality check
Overall status: PASS (errors: 0, warnings: 0)

Inputs
  trades   rows=24    errors=0   warnings=0   sha256=adf6fbd762c15f4f...
  summary  rows=7     errors=0   warnings=0   sha256=9295928ba1020774...
  reconciliation: 7/7 groups matched (status: PASS, tolerance: 0.01)

Reports
  out/clean/audit_report.md
  out/clean/audit_report.json
```

Excerpt from `audit_report.md` for the failing sample:

```markdown
# Regulatory Data Quality Audit Report

- **Overall status:** `FAIL`
- **Generated (UTC):** `2026-12-18T12:43:33Z`
- **Tool:** `regcheck 1.0.0` (report schema v1.0)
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
| `checks[]` | Per check group: `id`, `title`, `rules_evaluated`, `errors`, `warnings`, `status` |
| `findings[]` | `severity`, `rule`, `check`, `dataset`, `row`, `field`, `value`, `message` |
| `error_rows` | Sorted row numbers with `ERROR` findings, per dataset (`trades`, `summary`) |
| `reconciliation` | `status`, `tolerance`, `totals`, and per-group `groups[]` detail |

`row` is the 1-based record number inside its dataset. For CSV files the first data row
after the header is row 1 (the header is not counted). For JSON arrays the first object is
row 1. Dataset-level findings (for example a missing column) carry `row: null`.

---

## Rule reference

All 23 rules are defined in one catalog in `regcheck/validator.py`; the report's check
summary is generated from the same catalog.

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

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main`, pull request, and manual
dispatch:

- Matrix: Python `3.10`, `3.11`, `3.12` on `ubuntu-latest`.
- `python -m unittest discover -s tests -v` must pass.
- The clean sample must exit `0`; the failing sample must exit `1` (asserted by the
  workflow).
- Both audit report sets are uploaded as workflow artifacts.

Known limitations of CI coverage: outcomes are verified on Linux only. The package targets
Python 3.9+, but the matrix starts at 3.10 because GitHub's hosted `ubuntu-latest` runner no
longer ships a Python 3.9 build; Python 3.13+ is not yet in the matrix either.

---

## Design decisions

- **Standard library only.** No install step, no supply-chain surface, runs anywhere
  Python 3 is available (including locked-down corporate environments).
- **Exact decimal arithmetic.** All amounts are parsed and summed as `Decimal`, never
  binary floating point; JSON numbers are decoded directly into `Decimal`.
- **Strict, explicit formats.** Dates must be `YYYY-MM-DD`; currency and status codes are
  matched exactly against allow-lists (no implicit case folding).
- **Deterministic output.** Findings are sorted by dataset, row, rule, and field. With a
  fixed `--timestamp`, the JSON report is byte-for-byte reproducible for identical inputs.
- **Fingerprint-based evidence.** Every report carries SHA-256 digests and byte sizes of
  the input files, binding the findings to the exact data that was evaluated.
- **Single rule catalog.** Rule ids, check groups, and severities are declared once and
  shared by the validator, the report, and this documentation.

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

---

## License

MIT — see [LICENSE](LICENSE).
