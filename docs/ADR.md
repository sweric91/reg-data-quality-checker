# Architecture Decision Records (ADR) — reg-data-quality-checker

This file records the load-bearing design decisions behind `regcheck`, written from
the perspective of a senior Application Manager / Technical Program Manager operating
regulatory reporting controls. Each ADR states the context, the decision, its
consequences and the alternatives that were rejected.

| ID | Decision | Status |
| --- | --- | --- |
| [ADR-001](#adr-001-exact-decimal-arithmetic-bigdecimal-mathcontext50-instead-of-ieee-754-float) | Exact decimal arithmetic (`BigDecimal`, `MathContext(50)`) instead of IEEE-754 `float` | Accepted (updated for Java) |
| [ADR-002](#adr-002-zero-dependency-jdk-standard-library-architecture-java-25) | Zero-dependency JDK standard library architecture (Java 25+ LTS) for segmented bank environments | Accepted (updated for Java 25) |
| [ADR-003](#adr-003-normalized-sha-256-integrity-evidence-and-its-boundary-to-pki-signatures) | Normalized SHA-256 integrity evidence (`report_sha256`) and its boundary to PKI signatures | Accepted |
| [ADR-004](#adr-004-python-3-to-java-17-migration-v200) | Python 3 → Java 17 migration (v2.0.0) | Accepted (historical; upgraded by ADR-005) |
| [ADR-005](#adr-005-java-17--java-25-lts-upgrade-v210) | Java 17 → Java 25 (LTS) upgrade (v2.1.0) | Accepted |

---

## ADR-001: Exact decimal arithmetic (`BigDecimal`, `MathContext(50)`) instead of IEEE-754 `float`

- **Status:** Accepted (originally 2026-12-18, updated 2026-12-22 for the Java edition)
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

1. **All monetary values, thresholds and sums are `java.math.BigDecimal`.** No binary
   `float`/`double` is used anywhere in the validation or reconciliation path.
2. **Exact parsing from source text.** CSV values are parsed with
   `new BigDecimal(text)` directly; JSON numbers with a fraction or exponent are decoded
   from their literal text into `BigDecimal` (scale preserved), so the value in the file
   is reproduced exactly. A Java `double` is accepted only from programmatic callers and
   is converted through `BigDecimal.valueOf(value)` (its shortest decimal string form).
3. **One working context: `MathContext(50, RoundingMode.HALF_UP)`.** Every
   validation/reconciliation arithmetic step goes through `Decimals.add/subtract/multiply`
   which apply this context (`Decimals.CONTEXT`, `prec=50`, `ROUND_HALF_UP`). 50 digits is
   orders of magnitude larger than the 2-decimal contract scale and large book sums, so
   additions are exact and no intermediate rounding can leak into a tie-out.
4. **No rounding during checks.** Validation compares exact decimals
   (`compareTo() < 0`, `> 0`, `abs(a - b) > tolerance`); nothing is quantized before
   comparison. Explicit rounding exists only through one documented helper
   (`Decimals.quantizeDecimal(value, places)`, `HALF_UP`), used when a caller needs a
   derived figure.
5. **Plain base-10 serialization.** Reports render decimals with
   `BigDecimal.toPlainString()` (never scientific notation) so the audit report stays
   human-readable and reproducible.
6. **Signed zero.** `BigDecimal` has no signed zero; an input literal `-0.00` is
   normalized to `0.00` (in the Python edition the finding message printed `-0.00`).
   Comparison decisions are identical (`-0.00 == 0.00`).

### Consequences

- **Positive.** Tie-outs are exact at any realistic scale; the zero-tolerance profile
  (`configs/ifrs9_ledger_recon.json`) is meaningful; thresholds have no floating-point
  edge cases; identical inputs and `--timestamp` produce byte-identical reports and
  identical `report_sha256`; findings can be explained to an auditor in base-10 arithmetic.
- **Negative.** Decimal arithmetic is slower than binary floating point, though the Java
  edition measures 10,000 rows end-to-end in ~0.15 s and 100,000 rows in ~0.54 s
  (see `benchmarks/results.json`), i.e. the control runs inside any T+0/T+1 batch window.
  Contributors must respect the rule that no `float` enters the money path; this is
  enforced by review and exercised by `RuleEngineAndDecimalTest` (decimal policy tests)
  and the property/fuzz tests.
- **Compatibility.** `ValidationConfig` and the report `parameters` block always carry
  decimals as strings, so a stored profile or report never depends on binary float text.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| IEEE-754 `float` / `double` | Silent binary rounding breaks exact tie-outs and boundary thresholds; not defensible to an auditor. |
| Integer minor units (cents) | Currency-dependent scale (JPY has 0, KRW has 0, others 2–3), conflicts with the decimal input contract, and complicates multi-currency books and FX figures that are not cents-denominated. |
| Third-party money/decimal library | Adds a dependency, supply-chain surface and licensing review for something `java.math.BigDecimal` already provides. |
| `BigDecimal` without a declared context | Default arithmetic is exact for add/subtract but `divide`/quantize behaviour would be implicit; pinning a single 50-digit `MathContext` keeps the rounding policy in one place. |

---

## ADR-002: Zero-dependency JDK standard library architecture (Java 25+)

- **Status:** Accepted (originally 2026-12-18 for Python, updated 2026-12-22 for Java 25 LTS)
- **Deciders:** Regcheck maintainers (reporting controls, application management)

### Context

The control runs where regulatory reporting actually lives: on-premises servers and
batch hosts inside a bank's segregated (망분리 / network-segmented) zones. In that
environment:

- outbound internet access from the runtime host is typically blocked, and package
  repositories (PyPI, Maven Central or an internal mirror) are not reachable without a
  change request;
- every third-party component adds procurement, licence, vulnerability-scanning (SCA/SBOM)
  and patch-management obligations — a slow review cycle for a reporting control that
  may need to be deployed before the next regulatory deadline;
- the available runtime is a pinned, vendor-supported JDK (Java 25 LTS);
- an auditor will ask *what code and what libraries produced this evidence*, and a
  short, complete dependency list is the cheapest answer.

### Decision

1. **Runtime code uses the JDK 25+ standard library only.** `java.math.BigDecimal`,
   `java.security.MessageDigest`, `java.time`, `java.nio.file`, `java.util` — no runtime
   dependencies (`pom.xml` has only a `test`-scope JUnit 5 dependency). The JSON reader/
   writer (`com.regcheck.json.Json`) and CSV reader (`com.regcheck.validator.CsvReader`)
   are hand-written so the canonical report bytes stay under our control.
2. **Two build paths, both JDK-only.** `./build.sh` compiles with `javac --release 25`,
   packages `out/regcheck.jar` and the benchmark, and can run the tests when
   `JUNIT_JAR` points at the JUnit console launcher; `mvn -B verify` is the standard
   Maven path (tests + jar). Neither requires any runtime library download.
3. **Domain logic lives in small, importable packages** (`model`, `config`, `json`,
   `rules`, `validator`, `report`, `cli`) behind records, interfaces and typed registries,
   so it stays testable with JUnit 5 (test scope only).
4. **Capabilities that would normally pull a library are implemented deliberately:**
   - schema/threshold/domain/reconciliation rules → declarative registry of 23 rules;
   - rich CLI parsing → small hand-written parser with the same flags and exit codes;
   - canonical/pretty JSON → deterministic writer matching the Python `json` layout;
   - integrity hashing → `MessageDigest("SHA-256")` with canonical JSON serialization;
   - verifiable quality → JUnit 5 unit + randomized property/fuzz tests in
     `src/test/java/`.
5. **CI covers the supported runtime (Java 25 Temurin on `ubuntu-latest`)**
   with Maven, plus a `javac`-only job that uses `./build.sh` and never touches Maven.

### Consequences

- **Positive.** Runs on locked-down hosts with only a JDK and no internet access;
  no runtime supply-chain exposure, no transitive CVEs, no licence review; a single
  `regcheck.jar` is portable into any WORM/evidence archive alongside the report; small,
  auditable code base; deterministic behaviour across environments; fast onboarding for
  reviewers.
- **Negative.** Some conveniences must be written by hand (JSON parsing, CSV parsing,
  CLI flags, Markdown rendering). If the control later needs a database extractor, Excel
  reader or PDF output, a dependency decision must be made explicitly through a new ADR
  rather than an ad-hoc dependency.
- **Operational note.** The standard library contract is a design constraint, not a
  suggestion: pull requests that add third-party runtime imports are rejected unless
  recorded as a superseding ADR.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| Jackson / Gson for JSON | Runtime dependency and version/supply-chain surface; the JSON model needed by the report has a strict canonical byte layout we need to control ourselves. |
| Apache Commons CSV | The CSV contract is one small dialect (comma, double quote, `""` escaping); a few dozen lines are sufficient and preserve exact `DictReader` semantics. |
| picocli / Spring Shell | Convenience only; the option set is small and the exit-code contract is easier to guarantee directly. |
| Spring Boot | Heavyweight framework, dependency tree, startup cost; out of scope for a batch CLI control. |
| Single monolithic class | No layered testability (properties, registry consistency), harder for a reviewer to audit. |

---

## ADR-003: Normalized SHA-256 integrity evidence and its boundary to PKI signatures

- **Status:** Accepted
- **Date:** 2026-12-18 (command examples updated 2026-12-22 for Java)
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
   `report_sha256` itself**: object keys sorted, compact `,`/`:` separators, UTF-8, no
   ASCII escaping. The payload covers `inputs[].sha256`, `parameters`, `checks`,
   `findings`, `error_rows` and `reconciliation`, so any semantic change to the report
   changes the digest while whitespace/key-order reformatting does not. The Java writer
   (`com.regcheck.json.Json.canonical`) reproduces the same byte layout as the Python
   edition, so reports from either version verify with either CLI.
3. **Verification is a first-class command.**
   `./regcheck --verify-report <audit_report.json>` recomputes the digest and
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
| HMAC inside the tool | Still requires a shared secret distributed to every runner; key distribution/rotation belongs to the platform's KMS, not to this tool. Suitable as the external layer described above. |
| Embedded PKI signature (`java.security` / Bouncy Castle / external openssl) | Adds key-lifecycle scope (issuance, rotation, revocation, HSM) that is an organizational service, not a CLI utility; the boundary is cleaner when signing is layered externally over the digest. |
| Hash the raw file bytes | Breaks on innocuous reformatting/key reordering and on the self-referential hash field; canonical JSON gives a stable semantic digest. |
| Blockchain / external ledger | Disproportionate operational cost for a reporting gate; an append-only store plus signing satisfies the requirement. |

---

## ADR-004: Python 3 → Java 17 migration (v2.0.0)

- **Status:** Accepted (historical record of the v2.0.0 migration; the runtime target was moved to Java 25 LTS by [ADR-005](#adr-005-java-17--java-25-lts-upgrade-v210))
- **Date:** 2026-12-22
- **Deciders:** Regcheck maintainers (portfolio owner)
- **Trigger:** The repository is featured on the owner's LinkedIn/profile as the flagship
  control-engineering sample; the profile lists Java-based enterprise financial systems,
  and the owner asked for the project to be presented in Java ("the GitHub on my
  LinkedIn is Python — rebuild it in Java").

### Context

The v1.2.0 implementation was a pure Python 3 standard-library toolkit (≈3,200 lines of
source + ≈2,700 lines of `unittest` tests). It is referenced by URL from LinkedIn,
resumes and job applications:
`https://github.com/sweric91/reg-data-quality-checker` and
`https://github.com/sweric91`. Requirements for the migration:

- **The repository URL, name and public contract must not break** — the same repository
  is rewritten in place, the CLI flags and exit codes stay the same, the report schema
  `1.1` and the `report_sha256` protocol stay the same, and the three regulatory profiles
  and sample datasets remain byte-compatible.
- **The GitHub language bar must show Java**: Python sources, tests, benchmarks and
  `pyproject.toml` must be removed rather than kept alongside (a hybrid repo would still
  be coloured mostly Python and would confuse reviewers).
- **Behaviour parity is the acceptance bar** — the 125 Python tests become the Java test
  suite; the Java CLI must reproduce the Python `audit_report.json` / `audit_report.md`
  byte-for-byte for the sample datasets and profiles apart from the tool version string
  and the updated verification command line.
- **The "zero runtime dependency" property from ADR-002 must survive** — no framework,
  no JSON library, no CLI library.

### Decision

1. **Full rewrite in Java 17 (release target 17; CI runs JDK 17 and JDK 21).** Packages:
   `com.regcheck.model`, `.config`, `.json`, `.rules`, `.validator`, `.report`, `.cli`,
   `.util`; entry points `com.regcheck.Main` (`java -jar`) and the `./regcheck` launcher.
2. **Port the architecture 1:1, not a re-design.** One class per Python module
   responsibility: `Decimals` (exact-decimal policy), `ValidationConfig`, `Finding`,
   `DatasetMeta`, `ValidationResult`, `RuleCatalog` + 15 rule classes + `RuleRegistries`,
   `DatasetLoader`/`CsvReader`, `Validator`, `Json`, `ConfigLoader`, `Reports`
   (build/render/write/verify), `Cli`. Messages, ordering, field names and report key
   order are kept identical so evidence comparison across versions works.
3. **Hand-written JSON and CSV layers** to keep runtime dependency-free and byte-exact:
   - `Json.parse` maps integer literals to `Long`/`BigInteger` and fractional/exponent
     literals to `BigDecimal` (equivalent to Python's `parse_float=Decimal`);
   - `Json.canonical` sorts keys, uses compact separators and Python-`json`-compatible
     string escaping, so `report_sha256` values from the Python edition verify unchanged;
   - `Json.pretty` reproduces Python's `json.dumps(indent=2, ensure_ascii=False)` layout;
   - `CsvReader` reproduces Python `csv.DictReader` (excel dialect) semantics including
     blank-line skipping, missing trailing cells (`null`), extra cells ignored, and
     quoted fields spanning lines without inserting a newline (Python's `splitlines()` +
     reader behaviour).
4. **Tests: port all 125 Python test methods to JUnit 5** across 12 test classes
   (`SampleAndSchemaTest`, `TypeAndDomainTest`, `ThresholdAndUniquenessTest`,
   `ReconciliationTest`, `InputFormatTest`, `ReportTest`, `CliTest`, `ConfigProfileTest`,
   `RegulatoryProfileTest`, `RuleEngineAndDecimalTest`, `ReportIntegrityTest`,
   `PropertyBasedTest`). JUnit 5 is a **test-scope-only** dependency; runtime remains JDK
   standard library only. The property/fuzz generators use `java.util.Random` with fixed
   seeds.
5. **Two build paths.** `pom.xml` (Maven: compile `--release 17`, surefire, jar named
   `target/regcheck.jar`) for CI and developers with Maven; `./build.sh` (javac + jar,
   optional JUnit console run, benchmark compile) for locked-down/JDK-only hosts.
   CI matrix runs `mvn verify` on Java 17 and 21 plus a javac-only job.
6. **Version and metadata.** Tool version becomes `2.0.0` (major language rewrite);
   report schema stays `1.1`; `report_sha256`'s `tool.version` field naturally changes
   with the version. Repository description and topics move from `Python` to `Java`, and
   the profile README (`sweric91/sweric91`) is updated in the same change.
7. **Benchmark ported** to `benchmarks/Benchmark.java` (10,000 / 100,000 rows, median of
   3 runs, allocated-bytes memory proxy); `benchmarks/results.json` is refreshed with the
   Java measurement.

### Consequences

- **Positive.** GitHub now reports the repository as Java; the project matches the Java
  financial-IT profile it is showcased against; no runtime dependencies; exact-decimal
  and integrity semantics preserved; all 125 behavioural tests carried over; CI verifies
  Java 17 and 21 plus a no-Maven build; the Java CLI verified Python-generated reports
  during the migration (identical canonical hash).
- **Negative / accepted differences.**
  - `BigDecimal` has no signed zero: `-0.00` renders as `0.00` (validation outcomes are
    identical).
  - `Values.pyStr` for exponent-form JSON numbers uses plain notation
    (`1e30` → `1000…0`) where Python `str(Decimal('1E+30'))` used scientific notation;
    this only affects the human-readable `value` text for malformed numeric inputs.
  - JSON parsing is strict RFC 8259 plus `NaN`/`Infinity` literals; numeric underscores
    (`1_000`) accepted by Python `Decimal` are rejected as invalid decimals.
  - `mvn` tests require Maven Central on first run to fetch JUnit 5 (test scope only);
    `./build.sh` needs no network when `JUNIT_JAR` is supplied locally (CI's javac job
    runs the CLI without tests).
- **Not changed.** LinkedIn profile text was not edited as part of this change; the
  linked repository URL is unchanged. If the LinkedIn summary mentions Python, that
  wording should be updated separately by the owner.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| GraalPy / Jython wrapper | Still a Python codebase; GitHub language detection and the owner's request are not satisfied; adds a heavy runtime. |
| Keep Python alongside a Java facade | Duplicate logic/tests, confusing language bar, two sources of truth — violates "why this is Java". |
| Spring Boot / picocli / Jackson rewrite | Adds runtime dependencies, contradicts ADR-002 and inflates a small control tool. |
| Kotlin / Scala | Also JVM, but the profile and enterprise Java stack are Java 17/21; plain Java stays closest to the owner's day-to-day platform. |
| Port only the rules, keeping Python CLI | Would leave the repository predominantly Python and break the single-command story. |

---

## ADR-005: Java 17 → Java 25 (LTS) upgrade (v2.1.0)

- **Status:** Accepted
- **Date:** 2026-12-22
- **Deciders:** Regcheck maintainers (portfolio owner)
- **Trigger:** The owner asked to move the portfolio project to Java 25 ("자바 25로
  바꿔줘") so the repository, CI, profile README and LinkedIn entry showcase the
  current Java LTS instead of the original Java 17 target.

### Context

- v2.0.0 (ADR-004) was compiled with `--release 17` and CI ran JDK 17 and JDK 21 on
  Temurin (`ubuntu-latest`).
- Java 25 is the current LTS (GA September 2025). `actions/setup-java@v4` with
  `distribution: temurin` and `java-version: '25'` installs it on GitHub-hosted runners.
- The runtime uses only JDK standard-library APIs. A JDK 25 compile surfaced one
  deprecated API in the benchmark harness: `Thread.getId()` (deprecated in Java 19 in
  favour of `Thread.threadId()`). No production source or test needed a code change.
- Build plugins were checked for JDK 25 class-file support: maven-compiler-plugin must
  be ≥ 3.14.x and maven-surefire-plugin ≥ 3.5.x to parse class-file version 69.

### Decision

1. **Release target becomes 25** in `pom.xml` (`<maven.compiler.release>25</...>` and
   maven-compiler-plugin `<release>25</release>`) and in `./build.sh`
   (`javac --release 25` for main, tests and benchmark).
2. **CI runs Java 25 only**: the test matrix is `["25"]` (job name
   `Tests (Java 25)`) and the `javac`-only job sets up JDK 25 — both Temurin on
   `ubuntu-latest`.
3. **Build tooling refreshed for JDK 25**: maven-compiler-plugin 3.16.0,
   maven-surefire-plugin 3.7.0, maven-jar-plugin 3.5.1, JUnit Jupiter 5.14.5
   (test scope only; runtime dependency count stays at zero).
4. **Deprecated API removed**: `benchmarks/Benchmark.java` uses
   `Thread.currentThread().threadId()`.
5. **No behavioural change**: the 125 tests, 23 rules, 3 profiles, report schema
   `1.1` and `report_sha256` semantics are unchanged. Because `tool.version` is part
   of the report payload, the clean-sample hash for a fixed timestamp moves to
   `17fc69c537d128f2ebdab0bfe7194f66f5dd601d3d054f77ba541baf8c2b0fc6` (tool version
   `2.1.0`). Tool version becomes `2.1.0`.
6. **Portfolio surfaces aligned**: the `sweric91/sweric91` profile README and the
   LinkedIn Featured/Projects entry now read Java 25 and
   `GitHub Actions CI (Java 25)`.

### Consequences

- **Positive.** Current LTS target; one CI leg instead of a two-version matrix; simpler
  documentation; measured on Temurin 25.0.5.1 the benchmark improved (10,000 rows
  0.0917 s vs 0.1512 s validate median; 100,000 rows 0.4863 s vs 0.5417 s).
- **Negative.** A jar built from this tree targets class-file version 69 and does not
  run on JDK 17/21 hosts; those hosts must install JDK 25. Restoring older-runtime
  support would mean dropping `--release 25` and adding a multi-release build.

### Alternatives considered

| Option | Why rejected |
| --- | --- |
| Stay on Java 17 / 21 | Keeps the old matrix but contradicts the owner's request and the "current LTS" message of the portfolio. |
| Compile `--release 17` on JDK 25 and keep a 17/21/25 matrix | Not actually a Java 25 artefact and adds a matrix dimension to maintain for a small control tool. |
| Multi-release jar | Disproportionate complexity for a single-jar CLI; `--release 25` keeps build and docs simple. |

---

## Related documents

- [`../README.md`](../README.md) — overview, CLI reference, configuration profiles.
- [`SPECIFICATION.md`](SPECIFICATION.md) — data model, invariants, state machine, complexity, integrity protocol.
- [`TPM_RUNBOOK.md`](TPM_RUNBOOK.md) — batch gate flow, ERROR/WARNING handling, vendor feed incidents, audit evidence checklist.
