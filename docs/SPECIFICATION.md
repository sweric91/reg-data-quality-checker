# regcheck — Formal Specification

This document is the formal specification of the `regcheck` validation engine:
data model, exact-decimal semantics, rule engine, state transitions,
reconciliation conservation invariants, time/space complexity, the report
integrity protocol, and the benchmark evidence.

Version: `regcheck 1.1.0` · report schema `v1.1` · Python `>=3.9` (stdlib only).

---

## 1. Scope and notation

`regcheck` validates two flat datasets:

- **Ledger** `T` — a `trades` dataset with rows `t₁ … t_N`.
- **Summary** `S` — an aggregated `summary` dataset with rows `s₁ … s_M`.

Notation:

| Symbol | Meaning |
| --- | --- |
| `N`, `M` | Number of ledger rows, summary rows |
| `K` | Number of distinct `(portfolio, currency)` groups, `K ≤ N + M` |
| `F` | Number of findings emitted |
| `τ` | `reconciliation_tolerance` (default `0.01`) |
| `G(t)` | Group key `(portfolio, currency)` of trade `t` |
| `E_err` | Ledger rows with at least one `ERROR` finding |
| `E_excl` | Eligible ledger rows whose `status ∈ excluded_statuses` |
| `E_elig` | Eligible ledger rows whose `status ∉ excluded_statuses` |

A row is **eligible** iff it has no `ERROR`-level finding. `WARNING`-level
findings (`AMOUNT_PRECISION`) never exclude a row.

---

## 2. Data contracts

### 2.1 `trades` dataset

| Column | Contract |
| --- | --- |
| `trade_id` | Non-blank string; unique across the ledger (`DUPLICATE_TRADE_ID`) |
| `trade_date` | Strict ISO `YYYY-MM-DD`; `date_from ≤ trade_date ≤ date_to` |
| `portfolio` | Non-blank string; part of `G(t)` |
| `instrument_type` | Member of `allowed_instruments` |
| `currency` | Member of `allowed_currencies` (exact case) |
| `notional_amount` | Finite decimal; `min_notional ≤ x ≤ max_notional`; scale warning if `> max_decimal_places` |
| `net_amount` | Finite signed decimal; `|x| ≤ max_abs_net_amount`; scale warning if `> max_decimal_places` |
| `counterparty_id` | Non-blank string |
| `status` | Member of `allowed_statuses`; excluded from aggregation if in `excluded_statuses` |

### 2.2 `summary` dataset

| Column | Contract |
| --- | --- |
| `portfolio` | Non-blank string; with `currency` a unique key in `S` |
| `currency` | Member of `allowed_currencies` |
| `trade_count` | Integer `≥ 0` |
| `total_notional` | Finite decimal `≥ 0`; scale warning if `> max_decimal_places` |
| `total_net_amount` | Finite signed decimal; scale warning if `> max_decimal_places` |

Missing required columns (`SCHEMA_MISSING_COLUMN`), zero data rows
(`SCHEMA_EMPTY_DATASET`) and blank required fields (`SCHEMA_REQUIRED_FIELD`)
are reported separately from type/domain/threshold findings.

### 2.3 Configuration profile

`ValidationConfig` is the total set of parameters:

```
ValidationConfig = (
  date_from, date_to,
  min_notional, max_notional, max_abs_net_amount,
  allowed_currencies, allowed_instruments, allowed_statuses, excluded_statuses,
  reconciliation_tolerance, max_decimal_places
)
```

Defaults are exactly those of regcheck `1.0.0`. A JSON profile (`--config`)
may set any subset of these flat keys; omitted keys take defaults, so `{}` is
the identity. Precedence on the CLI is:

```
defaults  <  --config profile  <  explicit CLI flags
```

Unknown keys, wrong JSON types, non-finite decimals, empty allow-lists and
internally inconsistent ranges (`date_from > date_to`,
`min_notional > max_notional`, negative caps/tolerance/scale) are rejected as
configuration errors (exit code `2`).

---

## 3. Exact decimal semantics

All monetary quantities, thresholds and sums are `decimal.Decimal`. No
monetary arithmetic uses binary `float`.

### 3.1 Parsing

- CSV values are parsed from their exact decimal text (`Decimal(text.strip())`).
- JSON numbers are decoded with `json.loads(..., parse_float=Decimal)`, so the
  literal text in the file (`0.1`) becomes `Decimal("0.1")`, never the binary
  approximation `0.10000000000000000555…`.
- A Python `float` supplied programmatically is converted via `Decimal(str(x))`
  (shortest round-trip decimal representation).
- Non-finite values (`NaN`, `Infinity`, `-Infinity`) and booleans are rejected
  as invalid decimals.

### 3.2 Working context

Every validation and reconciliation pass runs inside a fresh copy of:

```
DECIMAL_CONTEXT = Context(prec=50, rounding=ROUND_HALF_UP)
```

- Precision `50` decimal digits exceeds the input contract (2-decimal scale,
  default maximum notional `10¹⁰`) by a wide margin, so sums of realistic
  portfolios are **exact** — no intermediate rounding occurs.
- The context is applied via `decimal.localcontext(...)`, so caller-global
  decimal settings are neither read nor mutated.

### 3.3 Rounding policy

- **No rounding occurs during checks.** Threshold comparisons (`<`, `>`),
  absolute-value caps, and reconciliation differences (`|ledger − summary| > τ`)
  are evaluated on exact decimals.
- `ROUND_HALF_UP` is the declared policy for any explicit quantization. The
  helper `regcheck.models.quantize_decimal(value, places)` is the single place
  that applies it; it is not used inside validation.
- Serialization uses plain base-10 formatting (`format(value, "f")`), never
  scientific notation, preserving determinism and audit readability.

### 3.4 Decimal test obligations

- `0.1 + 0.2 == 0.3` exactly; a zero-tolerance reconciliation passes.
- A sum whose digits exceed the default 28-digit Python context (41-digit
  notionals × 3) is still exact under the 50-digit context.
- Reports contain no JSON floating-point numbers (`float`).

---

## 4. Rule engine

Rules are declarative objects in `regcheck/rules.py` implementing structural
protocols:

```
Rule(Protocol):
    rule_ids: tuple[str, ...]
    evaluate(context: DatasetContext | RowContext) -> list[Finding]

ReconciliationRule(Protocol):
    rule_ids: tuple[str, ...]
    evaluate_group(context: GroupReconciliationContext) -> GroupReconciliationResult
```

`RuleDefinition` declares, for each of the 23 rule ids, its check group,
severity, description and scope. `RULE_REGISTRY` maps id → definition;
`RULE_CATALOG` is the dict view used by the report. At import time the module
asserts that the union of `rule_ids` across all active registries equals the
catalog exactly (every declared rule has an implementation, and no
implementation emits an undeclared rule).

Evaluation order per ledger row (each rule receives the same immutable row and
shared uniqueness state):

1. `RequiredFieldsRule` — validates presence, populates non-blank values
2. `TradeIdUniquenessRule`
3. `TradeDateRule` — `TYPE_INVALID_DATE` / `DATE_OUT_OF_RANGE`
4. `CurrencyDomainRule`
5. `InstrumentDomainRule`
6. `StatusDomainRule`
7. `NotionalAmountRule`
8. `NetAmountRule`

Summary row order: `RequiredFieldsRule`, `CurrencyDomainRule`,
`SummaryTradeCountRule`, `SummaryTotalNotionalRule`,
`SummaryTotalNetAmountRule`, `SummaryKeyUniquenessRule`.

Dataset-level rules: `RequiredColumnsRule`, `NonEmptyDatasetRule`.
Reconciliation: `GroupReconciliationRule` (one call per group).

Findings are finally sorted by `(dataset_rank, row or 0, rule_id, field)` with
dataset rank `trades < summary < reconciliation`, giving a total deterministic
order independent of input row order.

---

## 5. Validation pipeline and state transitions

### 5.1 Pipeline

```
load_dataset(trades)  -> LoadedDataset(meta, columns, rows)
load_dataset(summary) -> LoadedDataset(meta, columns, rows)
  │
  ├─ dataset rules (schema)
  ├─ for each ledger row: row rules -> ERROR? -> E_err / eligible
  ├─ for each summary row: row rules -> ERROR? -> excluded / eligible summary
  ├─ aggregate E_elig by G(t) (hash map, exact Decimal sums)
  ├─ for each group in sorted(keys(ledger) ∪ keys(summary)):
  │      GroupReconciliationRule -> status + findings + diffs
  └─ sort findings -> ValidationResult(status, findings, reconciliation, ...)
```

### 5.2 Group reconciliation states

For group `g`:

| Condition | Group status | Rule |
| --- | --- | --- |
| `g` in ledger, `g` not in summary | `MISSING_IN_SUMMARY` | `RECON_MISSING_IN_SUMMARY` |
| `g` in summary, `g` not in ledger | `MISSING_IN_LEDGER` | `RECON_MISSING_IN_LEDGER` |
| both exist | compare below | |
| `Δcount ≠ 0` | `MISMATCH` | `RECON_COUNT_MISMATCH` |
| `|Δnotional| > τ` | `MISMATCH` | `RECON_NOTIONAL_MISMATCH` |
| `|Δnet| > τ` | `MISMATCH` | `RECON_NET_MISMATCH` |
| otherwise | `MATCHED` | — |

Multiple mismatch rules can fire for one group. A difference **equal** to `τ`
passes (`≤ τ` is the acceptance condition).

### 5.3 Overall result state machine

| Overall status | Condition |
| --- | --- |
| `FAIL` | `error_count ≥ 1` |
| `PASS_WITH_WARNINGS` | `error_count = 0` and `warning_count ≥ 1` |
| `PASS` | no findings |

CLI exit codes: `0` for `PASS`, or `PASS_WITH_WARNINGS` without
`--fail-on-warning`; `1` for `FAIL` or `PASS_WITH_WARNINGS` with
`--fail-on-warning`; `2` for usage/input/configuration errors.

### 5.4 Report integrity state

`audit_report.json` is emitted with `report_sha256`; verification is a
separate read-only state transition:

| Verification result | Condition | Exit code |
| --- | --- | --- |
| `VALID` | stored `report_sha256` is a 64-hex digest and equals recomputed digest | `0` |
| `INVALID` | missing/malformed digest, or recomputed digest differs | `1` |
| error | file unreadable / not JSON object | `2` |

---

## 6. Conservation invariants

Let `Σ_g` denote summation over all distinct group keys in
`keys(ledger) ∪ keys(summary)`, and let `L_g` / `S_g` be the ledger and summary
values for group `g` (`L_g = 0` if absent, etc.).

### Invariant I1 — Row partition (conservation of rows)

```
N = |E_err| + |E_excl| + |E_elig|
ledger_trade_count = |E_elig| = Σ_g L_g.count
trade_rows_excluded_error = |E_err|
trade_rows_excluded_status = |E_excl|
```

Every ledger row is counted exactly once across the three disjoint buckets.

### Invariant I2 — Group-to-total conservation

```
Σ_g L_g.count    = ledger_trade_count
Σ_g L_g.notional = ledger_total_notional
Σ_g L_g.net      = ledger_total_net_amount
Σ_g S_g.count    = summary_trade_count
Σ_g S_g.notional = summary_total_notional
Σ_g S_g.net      = summary_total_net_amount
```

These hold exactly in `Decimal` arithmetic because summation is exact under
the 50-digit context and addition is associative/commutative there.

### Invariant I3 — Difference conservation

```
notional_difference = ledger_total_notional − summary_total_notional
                    = Σ_g (L_g.notional − S_g.notional)
net_difference      = ledger_total_net_amount − summary_total_net_amount
count_difference    = ledger_trade_count − summary_trade_count
```

### Invariant I4 — Permutation invariance

For any permutation `π` of ledger rows and `σ` of summary rows, with no
duplicate `trade_id` / `(portfolio, currency)` keys involved:

- the multiset of findings `(rule, check, severity, dataset, field, value, message)`
  is identical (row numbers are the only field that moves);
- overall status, error/warning counts, excluded counts, all group results and
  all totals are identical.

The deterministic sort gives the same serialized finding order once row numbers
are included.

### Invariant I5 — Split / merge conservation

Replace one eligible trade `t` in group `g` by `k` trades `t₁ … t_k` with the
same `g`, same eligible status, distinct ids, and

```
Σ_i t_i.notional = t.notional      Σ_i t_i.net = t.net
```

Then:

- `Σ_g L_g.count` changes by `k − 1`;
- `Σ_g L_g.notional` and `Σ_g L_g.net` are unchanged;
- if no new threshold/type violation is introduced and the summary's
  `trade_count` is adjusted by `k − 1` (totals unchanged), reconciliation
  remains `MATCHED`.

The inverse (merge) satisfies the same conservation law. This is the property
checked by `tests/test_properties.py`.

### Invariant I6 — Tolerance decision

A group metric is accepted iff `|L_g − S_g| ≤ τ`, i.e. the boundary case
`|L_g − S_g| = τ` is a pass and `|L_g − S_g| = τ + ε` is a failure for any
exact decimal `ε > 0`.

---

## 7. Report integrity protocol

### 7.1 Hash construction

```
payload   = report  \  { "report_sha256": * }
canonical = JSON(payload, keys sorted, separators = (",", ":"),
                 UTF-8, ensure_ascii = false, allow_nan = false)
report_sha256 = hex( SHA-256( UTF-8(canonical) ) )
```

- Input file SHA-256 digests (`inputs[].sha256`), parameters, findings,
  checks, error rows, reconciliation details and the generation timestamp are
  all part of the hashed payload.
- Canonicalization makes the digest independent of whitespace, indentation
  and object key order in the serialized file, while any semantic change
  (including adding, removing or altering a field) changes the payload and
  therefore the digest.
- `report_sha256` itself is excluded (it cannot hash itself).

### 7.2 Verification algorithm

1. Read `audit_report.json`; require a JSON object.
2. Require `report_sha256` to be a 64-character lowercase hexadecimal string.
3. Recompute the digest as in §7.1.
4. Compare in constant time (`hmac.compare_digest`).
5. Optionally cross-check each `inputs[]` fingerprint against the file on disk
   (informational: `MATCH` / `MISMATCH` / `MISSING`).

### 7.3 Security property and boundary

`report_sha256` provides **tamper evidence** against accidental corruption and
naive modification of a stored report: without updating the digest, no field
can change undetected. It is an unkeyed hash; an actor who modifies the report
*and* recomputes `report_sha256` can produce a self-consistent report. For
non-repudiation, sign the digest externally (for example with an HMAC key
managed outside the repository, a KMS asymmetric key, or a detached GPG
signature). This boundary is stated explicitly so the integrity field is not
mistaken for a cryptographic signature.

---

## 8. Complexity analysis

Let `N` ledger rows, `M` summary rows, `K` groups, `F` findings, `B` total
input bytes, `R` report size.

| Stage | Time | Space |
| --- | --- | --- |
| `load_dataset` (CSV/JSON) | `O(B)` | `O(N + M)` materialized row dicts (implies `O(B)`) |
| SHA-256 fingerprint (streamed 64 KiB chunks) | `O(B)` | `O(1)` |
| Dataset-level schema rules | `O(C)` (`C` = required columns, constant 9/5) | `O(C)` |
| Row rules per ledger/summary row (8 / 6 rules, constant work, hash lookups) | `O(N + M)` expected | `O(1)` per row + `O(N + M)` worst-case uniqueness sets |
| Reconciliation aggregation (single pass, hash map keyed by `G(t)`) | `O(N)` expected | `O(K)` |
| Summary lookup / group merge | `O(M)` | `O(K)` |
| Deterministic group sort | `O(K log K)` | `O(K)` |
| Finding sort | `O(F log F)` | `O(F)` |
| Report build + canonical JSON + SHA-256 | `O(R)` | `O(R)` |

**Total time:** `O(N + M + B + K log K + F log F)`. With fixed input size in
bytes and bounded findings, the dominant term is `O(N + M)` — linear in the
number of rows. **Total working space:** `O(N + M + F)` for the current
materialized loader; the reconciliation core itself (`ledger` map + `reported`
map) is `O(K)` and the equality/difference joins are hash-based, not nested
loops (no `O(N·M)` cross-product).

**Streaming note.** `reconcile()` only requires one sequential pass over
eligible trades and one over summary rows; a future streaming loader could
process rows incrementally and reduce space to `O(K + F)` without changing the
algorithm. The current loader intentionally materializes rows to expose row
numbers and produce deterministic sorted findings.

---

## 9. Benchmark evidence

Script: `benchmarks/bench.py` (stdlib only, deterministic synthetic data with
seed `20261218`, `--repeats 3`, median reported). Synthetic data is clean
under default configuration (2-decimal amounts, allowed codes, 2026 dates,
matching summary), 12 portfolio/currency/instrument combinations producing 9
distinct `(portfolio, currency)` summary groups, ~3% `CANCELLED`.

Environment: **Python 3.12.16, Linux x86_64**. Timings depend on hardware; run
the script locally to reproduce.

| Trades rows | Summary groups | Repeats | validate median (s) | validate min (s) | report median (s) | Total median (s) | Trades/sec | Scaling vs smallest | Peak traced memory (MB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 9 | 3 | 0.1443 | 0.1403 | 0.0003 | 0.1445 | 69,317 | 1.00x | 11.5 |
| 100,000 | 9 | 3 | 1.6013 | 1.5656 | 0.0003 | 1.6017 | 62,448 | 11.10x | 117.9 |

- **Scaling:** 10× rows produced **11.10×** validate time — ratio-to-linear
  `1.11`, consistent with `O(N)` (the small super-linear factor comes from
  memory/GC pressure at 100k materialized rows).
- **Memory scaling:** 11.5 MB → 117.9 MB for 10× rows (10.25×), consistent
  with linear space for the loader's row materialization.
- **Report overhead:** ~0.3 ms at both sizes — report generation is dominated
  by the finding count and is negligible for clean data.

Machine-readable results are written to `benchmarks/results.json` by
`python3 benchmarks/bench.py --json benchmarks/results.json`.

---

## 10. Determinism and reproducibility

- Findings are sorted by `(dataset_rank, row, rule, field)`; groups by key.
- With `--timestamp` fixed and identical input bytes/parameters, the JSON
  report is byte-for-byte reproducible, and `report_sha256` is identical.
- Rule registries and the catalog are validated at import time.
- No randomness, wall-clock time (except the report timestamp), environment
  variables or locale-sensitive formatting enters validation or reconciliation.

---

## 11. Property-based test obligations

`tests/test_properties.py` implements randomized properties with fixed seeds:

| # | Property | Test class |
| --- | --- | --- |
| 1 | Permutation invariance (trades and summary shuffling) | `PermutationInvarianceTests` |
| 2 | Split/merge conservation and group-to-total conservation | `ConservationInvariantTests` |
| 3 | Tampered report detection (field mutations, random leaf tampering, CLI exit codes) | `TamperedReportDetectionTests` |
| 4 | Random malformed CSV/JSON fuzzing (no crashes, catalogue-consistent findings, deterministic, float-free JSON-serializable report) | `FuzzingTests` |

The complete suite (`python3 -m unittest discover -s tests -v`) runs all
unittest cases across `test_validator.py` and `test_properties.py`.
