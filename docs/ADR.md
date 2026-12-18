# Architecture Decision Records (ADR) — reg-data-quality-checker

This file records the load-bearing design decisions behind `regcheck`, written from
the perspective of a senior Application Manager / Technical Program Manager operating
regulatory reporting controls. Each ADR states the context, the decision, its
consequences and the alternatives that were rejected.

| ID | Decision | Status |
| --- | --- | --- |
| [ADR-001](#adr-001-exact-decimal-arithmetic-decimal-prec50-instead-of-ieee-754-float) | Exact decimal arithmetic (`Decimal`, `prec=50`) instead of IEEE-754 `float` | Accepted |
| [ADR-002](#adr-002-zero-dependency-python-standard-library-architecture) | Zero-dependency Python standard library architecture for segmented bank environments | Accepted |
| [ADR-003](#adr-003-normalized-sha-256-integrity-evidence-and-its-boundary-to-pki-signatures) | Normalized SHA-256 integrity evidence (`report_sha256`) and its boundary to PKI signatures | Accepted |

---

## ADR-001: Exact decimal arithmetic (`Decimal`, `prec=50`) instead of IEEE-754 `float`

- **Status:** Accepted
- **Date:** 2026-12-18
- **Deciders:** Regcheck maintainers (reporting controls, application management)

### Context

`regcheck` performs ledger-to-summary tie-outs on regulatory reporting data:
`notional_amount` and `net_amount` are monetary values with a 2-decimal contract scale,
and a single reporting group can sum thousands of rows into totals in the hundreds of
billions. Decisions depend on exact comparisons:

- group totals must **match exactly** (or within an explicitly declared tolerance,
  including `0.00` for IFRS 9 style reconciliation),
- thresholds (`min_notional`, `max_notional`, `max_abs_net_amount`) are boundary
  conditions where `x <= max` and `x > max` must never be ambiguous,
- the report must be **deterministic and byte-for-byte reproducible** so that the
  same evidence file is produced on every re-run.

IEEE-754 binary64 cannot represent most decimal fractions. `0.1 + 0.2` is
`0.30000000000000004`, and the 53-bit significand offers about 15–17 significant decimal
digits — a notional of `10,000,000,000.00` (13 digits) summed across a book leaves only a
few digits of headroom for cents. In a tie-out, that shows up as phantom 1-cent breaks
(or, worse, a real break masked by rounding). In a regulatory submission, a "rounding
difference nobody explained" is exactly the finding auditors write up.

### Decision

1. **All monetary values, thresholds and sums are `decimal.Decimal`.** No binary `float`
   is used anywhere in the validation or reconciliation path.
2. **Exact parsing from source text.** CSV values are parsed from their text directly;
   JSON numbers are decoded with `json.loads(..., parse_float=Decimal)` so the value in
   the file is preserved exactly. Python `float` is accepted only from programmatic
   callers and is converted through its shortest decimal string form
   (`Decimal(str(value))`).
3. **One working context: `Context(prec=50, rounding=ROUND_HALF_UP)`.** Every
   validation/reconciliation run executes inside a fresh copy of this context
   (`localcontext(decimal_working_context())`). 50 digits is orders of magnitude larger
   than the 2-decimal contract scale and large book sums, so additions are exact and no
   intermediate rounding can leak into a tie-out.
4. **No rounding during checks.** Validation compares exact decimals (`<`, `>`,
   `abs(a - b) > tolerance`); nothing is quantized before comparison. Explicit rounding
   exists only through one documented helper (`regcheck.models.quantize_decimal`,
   `ROUND_HALF_UP`), used when a caller needs a derived figure.
5. **Plain base-10 serialization.** Reports render decimals with `format(value, "f")`
   (never scientific notation) so the audit report stays human-readable and reproducible.

### Consequences

- **Positive.** Tie-outs are exact at any realistic scale; the zero-tolerance profile
  (`configs/ifrs9_ledger_recon.json`) is meaningful; thresholds have no floating-point
  edge cases; identical inputs and `--timestamp` produce byte-identical reports and
  identical `report_sha256`; findings can be explained to an auditor in base-10 arithmetic.
- **Negative.** Decimal arithmetic is slower than binary float. Measured cost is
  acceptable: 10,000 rows validate end-to-end in ~0.144 s and 100,000 rows in ~1.60 s
  (see `benchmarks/results.json`), i.e. the control runs inside any T+0/T+1 batch window.
  Contributors must respect the rule that no `float` enters the money path; this is
  enforced by review and exercised by unit tests (`DecimalPolicyTests`) and property tests.
- **Compatibility.** `ValidationConfig` and the report `parameters` block always carry
  decimals as strings, so a stored profile or report never depends on binary float text.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| IEEE-754 `float` | Silent binary rounding breaks exact tie-outs and boundary thresholds; not defensible to an auditor. |
| Integer minor units (cents) | Currency-dependent scale (JPY has 0, KRW has 0, others 2–3), conflicts with the decimal input contract, and complicates multi-currency books and FX figures that are not cents-denominated. |
| `fractions.Fraction` | Slower, awkward serialization/printing, overkill — decimal values are terminating fractions by contract. |
| Third-party money/decimal library | Adds a dependency, supply-chain surface and licensing review for something the standard library already provides. |

---

## ADR-002: Zero-dependency Python standard library architecture

- **Status:** Accepted
- **Date:** 2026-12-18
- **Deciders:** Regcheck maintainers (reporting controls, application management)

### Context

The control runs where regulatory reporting actually lives: on-premises servers and
batch hosts inside a bank's segregated (망분리 / network-segmented) zones. In that
environment:

- outbound internet access from the runtime host is typically blocked, and package
  indexes (PyPI or an internal mirror) are not reachable without a change request;
- every third-party component adds procurement, licence, vulnerability-scanning (SCA/SBOM)
  and patch-management obligations — a slow review cycle for a reporting control that
  may need to be deployed before the next regulatory deadline;
- the available interpreter is often a pinned, vendor-supported Python (3.9+); new
  packages frequently assume newer versions;
- an auditor will ask *what code and what libraries produced this evidence*, and a
  short, complete dependency list is the cheapest answer.

### Decision

1. **Runtime code uses the Python 3.9+ standard library only.** `argparse`, `csv`, `json`,
   `hashlib`, `hmac`, `decimal`, `dataclasses`, `datetime`, `pathlib`, `re`, `typing` —
   no runtime dependencies (`dependencies = []` in `pyproject.toml`).
2. **No build step for the standard run path.** The tool runs as
   `python3 -m regcheck ...` directly from a checkout or an extracted archive; the
   editable/console-script install (`pip install -e .`, `regcheck`) is optional sugar.
3. **Domain logic lives in small, importable modules** (`models`, `config`, `rules`,
   `validator`, `report`, `cli`) behind typed dataclasses and protocol-style registries,
   so it stays testable with the built-in `unittest` runner — no test framework dependency.
4. **Capabilities that would normally pull a library are implemented deliberately:**
   - schema/threshold/domain/reconciliation rules → declarative registry of 23 rules;
   - rich CLI formatting → plain text to stdout plus Markdown/JSON reports;
   - integrity hashing → `hashlib` SHA-256 with canonical JSON serialization;
   - verifiable quality → `unittest` + randomized property/fuzz tests in `tests/`.
5. **CI covers the supported matrix (Python 3.10–3.12 on `ubuntu-latest`)** with only
   the interpreter available on the runner; nothing is `pip install`ed.

### Consequences

- **Positive.** Runs on locked-down hosts with no install step and no internet access;
  no PyPI supply-chain exposure, no transitive CVEs, no licence review; trivially
  portable into any WORM/evidence archive alongside the report; small, auditable code
  base; deterministic behaviour across environments; fast onboarding for reviewers.
- **Negative.** Some conveniences must be written by hand (CLI flags, flat JSON
  validation, Markdown rendering). If the control later needs a database extractor, Excel
  reader or PDF output, a dependency decision must be made explicitly through a new ADR
  (for example, vendoring an approved internal package into the bank's artifact
  repository) rather than an ad-hoc `pip install`.
- **Operational note.** The standard library contract is a design constraint, not a
  suggestion: pull requests that add third-party runtime imports are rejected unless
  recorded as a superseding ADR.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| `pandas` / `polars` for loading and aggregation | Large dependency footprint, binary wheels per platform/Python version, install blocked in segmented environments, float-first defaults conflict with ADR-001. |
| `click` / `typer` for the CLI | Convenience only; `argparse` covers the full option set (20 flags) and the exit-code contract without a dependency. |
| `jsonschema` / `pydantic` for profile validation | The `ValidationConfig` schema is small and already validated by hand with precise error messages; a dependency is unjustified. |
| Single monolithic script | No layered testability (properties, registry consistency), harder for a reviewer to audit. |

---

## ADR-003: Normalized SHA-256 integrity evidence and its boundary to PKI signatures

- **Status:** Accepted
- **Date:** 2026-12-18
- **Deciders:** Regcheck maintainers (reporting controls, application management)

### Context

Every run produces `audit_report.json` and `audit_report.md`. The JSON report is the
machine-readable evidence that a gate passed or failed, so it must be possible to tell —
later, offline, by anyone — that the stored file is the one the tool produced and has
not drifted since. Auditors also ask a second, harder question: *who produced it, and can
you prove they could not have altered it?*

The options range from cheap tamper-evidence (a plain hash) to heavy non-repudiation
(PKI digital signatures, KMS/HSM-backed signing). The first is wrong if it is sold as
the second; the second cannot be reached by a zero-dependency on-prem tool without
key lifecycle management.

### Decision

1. **Record input fingerprints.** Each entry in `inputs[]` carries the SHA-256 digest,
   byte size, row count and column list of the exact input file evaluated. This binds
   every finding to the exact bytes that were checked. `--verify-report` re-hashes the
   input files at the recorded path as an informational cross-check.
2. **Record a normalized report digest (`report_sha256`).** The field is the SHA-256 of
   the canonical JSON serialization of the whole report payload **excluding
   `report_sha256` itself**: object keys sorted, compact `,`/`:` separators, UTF-8,
   `ensure_ascii=False`. The payload covers `inputs[].sha256`, `parameters`, `checks`,
   `findings`, `error_rows` and `reconciliation`, so any semantic change to the report
   changes the digest while whitespace/key-order reformatting does not.
3. **Verification is a first-class command.**
   `python3 -m regcheck --verify-report <audit_report.json>` recomputes the digest and
   exits `0` (valid), `1` (invalid/tampered) or `2` (unreadable). With a fixed
   `--timestamp` and identical inputs, the report and digest are byte-for-byte
   reproducible.
4. **State the control boundary explicitly — in the README, the report-facing docs and
   this ADR.** `report_sha256` is an **unkeyed hash**. Its control scope is:

   | In scope (tamper-evident) | Out of scope (not authentication) |
   | --- | --- |
   | Accidental corruption or truncation of a stored report | An actor with write access who edits the report **and** recomputes the hash |
   | Silent post-hoc edits to findings, status, parameters or input digests | Proof of *who* generated the report |
   | Version/parameter confusion between runs | Non-repudiation in a dispute or regulatory inquiry |
   | Evidence that the checked inputs match the recorded fingerprints (if the files are unchanged) | Preventing an insider from generating a different report from the start |

5. **Non-repudiation is layered on top, outside the tool.** When the control requires
   it, sign the `report_sha256` digest with an HMAC key held in a KMS/HSM, or produce a
   detached PKI signature (e.g. RSA/ECDSA via the organization's signing service), and
   store the digest in an append-only/WORM evidence store. The report format does not
   need to change: the digest is the signing payload.

### Consequences

- **Positive.** Any reviewer can verify a stored report with one command and no keys;
  evidence travels with the exact input fingerprints; the digest is stable across JSON
  formatting changes, which makes it usable as a signing payload; the limitation is
  documented so it cannot be misrepresented as a signature.
- **Negative / residual risk.** An adversary with write access to the report store can
  forge a self-consistent report. Mitigations are organizational: write-restricted,
  immutable evidence storage; separation of duties between report generation and gate
  approval; KMS/HSM signing of the digest; retention controls. These are listed in the
  audit evidence checklist in [`TPM_RUNBOOK.md`](TPM_RUNBOOK.md).
- **Change trigger.** If the control is asked to *authenticate* the report producer
  inside the tool, a superseding ADR is needed for key management and signing design.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| No digest at all | Stored reports could be edited with no detection; unusable as audit evidence. |
| HMAC inside the tool | Still requires a shared secret distributed to every runner; `hmac` is stdlib, but key distribution/rotation belongs to the platform's KMS, not to this tool. Suitable as the external layer described above. |
| Embedded PKI signature (`cryptography` / `openssl`) | Adds a dependency and key-lifecycle scope (issuance, rotation, revocation, HSM) that is an organizational service, not a CLI utility; the boundary is cleaner when signing is layered externally over the digest. |
| Hash the raw file bytes | Breaks on innocuous reformatting/key reordering and on the self-referential hash field; canonical JSON gives a stable semantic digest. |
| Blockchain / external ledger | Disproportionate operational cost for a reporting gate; an append-only store plus signing satisfies the requirement. |

---

## Related documents

- [`../README.md`](../README.md) — overview, CLI reference, configuration profiles.
- [`SPECIFICATION.md`](SPECIFICATION.md) — data model, invariants, state machine, complexity, integrity protocol.
- [`TPM_RUNBOOK.md`](TPM_RUNBOOK.md) — batch gate flow, ERROR/WARNING handling, vendor feed incidents, audit evidence checklist.
