# TPM Operational Runbook — Regulatory Reporting Batch Gate

**Audience:** Technical Program Managers, Application Managers, reporting operations and
support engineers who own the pre-submission data quality gate for regulatory reporting
batches (OTC derivatives trade reporting, IFRS 9 ledger tie-outs, SOX/ICOFR control
evidence).

**Scope:** How `regcheck` is used as a **batch gate** before a regulatory submission,
how findings are triaged (`ERROR` vs `WARNING`), how upstream/vendor feed failures are
handled, and what evidence is retained for audit.

> The command syntax, exit codes and rule ids in this runbook match regcheck 2.1.0 (Java edition, Java 25 LTS).
> `./regcheck` is a thin launcher for `java -jar out/regcheck.jar` (or `target/regcheck.jar`
> after `mvn package`); `java -jar <jar>` is an equivalent invocation on hosts without the launcher.
> Time-of-day cutoffs below are **illustrative** — the exact deadline and the regulator's
> correction window for each regime (T+0 same-day vs T+1 next business day) must be
> confirmed against the current regulatory obligation and the firm's reporting calendar.

---

## 1. Gate at a glance

```text
 upstream feed                pre-gate              regcheck gate            decision
 -------------                --------              -------------            --------
 extract lands  ──▶  file sanity check  ──▶  ./regcheck    ──▶  exit 0  PASS / PASS_WITH_WARNINGS ──▶ submit, file evidence
 (ledger +            (exists, size,          --trades ...                 │
  summary)             row count, SHA-256      --summary ...                ├─ exit 1  FAIL (ERROR findings) ──▶ BLOCK submission, raise incident
                       against manifest)       --config configs/<profile>   │
                                               --out-dir <evidence dir>     └─ exit 2  input/config error   ──▶ gate failure (not a data result)
                                               │
                                               ▼
                                    audit_report.md / audit_report.json
                                    ./regcheck --verify-report <json>
                                               │
                                               ▼
                                    evidence archive (WORM / immutable) + gate decision record
```

The gate has one job: **prevent a defective dataset from reaching the regulator** while
leaving a complete, verifiable evidence trail — for blocked runs as well as accepted
ones.

---

## 2. Roles and responsibilities

| Role | Owns | Gate responsibility |
| --- | --- | --- |
| Reporting Operations | Run the batch, execute the gate command | Execute pre-gate + regcheck, record the decision, file evidence |
| Application Manager / Control Owner | Rule catalog, profiles, tool version | Approve profile changes via change control; own control design; sign off gate exceptions |
| TPM | Timeline, dependencies, escalations, incident bridge | Drive the T+0/T+1 timeline, escalation, vendor engagement, post-incident actions |
| Upstream / Vendor Service Desk | Extract delivery and corrections | Acknowledge feed incident, deliver corrected feed with new SHA-256, RCA |
| Compliance / Reporting Owner | Regulatory obligation and submission decision | Decide whether to submit late, amend, or notify the regulator |

**Separation of duties:** the person who runs the gate does not approve an override or
edit a profile. A profile change is a versioned code change (review + merge), not an
in-line edit on the batch host.

---

## 3. Reporting calendar and gate windows (T+0 vs T+1)

Two reporting rhythms are in scope. The team's calendar must record the exact cutoff for
each reporting regime; the template below is the operating pattern.

| | **T+0 (same-day)** | **T+1 (next business day)** |
| --- | --- | --- |
| Typical obligation | Trade capture and same-day reportable events (e.g. OTC derivative trade reporting) | Summaries, ledger tie-outs, periodic regulatory packs |
| Trade / event date | T | T |
| Feed landing deadline (target) | T + 2h (illustrative) | T + 6h (illustrative) |
| Gate run (first attempt) | T + 3h | T + 8h |
| **Submission cutoff** | T + 5h | T + 1d 12:00 (illustrative) |
| Minimum remediation window before cutoff | 2h | 4h (plus overnight rerun option) |
| If FAIL is unresolved at cutoff − 1h | Escalate P1 to TPM + Control Owner + Compliance | Escalate P2; Compliance decides late submission / amendment |
| Gate evidence retention | Per §7 | Per §7 |

**Timeline rules**

1. The gate is re-run after **every** remediation; the last report before submission is
   the evidence of record (not the first).
2. Never submit on an unverified file. The gate compares the files it was given; the
   submission job must reference the **same SHA-256** recorded in `inputs[]`.
3. The effective cutoff for each regime and the regulator's late/amended-filing rules
   live in the reporting calendar maintained by Reporting Operations and Compliance — this
   runbook does not override them.

---

## 4. Standard gate procedure

### Step 0 — Pre-gate checks (2 minutes)

- [ ] Expected files landed: trade ledger and summary extract for the reporting date.
- [ ] File exists, is non-empty, and its SHA-256 matches the manifest/vendor notification.
- [ ] Row count is within the expected range versus the prior period (flag > ±20% drift).
- [ ] Effective-dated profile selected (one of `configs/*.json`, see §6).
- [ ] Tool version recorded (`./regcheck --version`). Version changes are logged
      as a release event; the gate never runs an unpinned or ad-hoc modified copy.

### Step 1 — Run the gate

```bash
./regcheck \
  --trades   <ledger file> \
  --summary  <summary file> \
  --config   configs/otc_trade_reporting.json \
  --out-dir  evidence/<report-date>/<run-id>/ \
  --timestamp <cutoff-run-time UTC, optional>
# equivalent without the launcher:
# java -jar out/regcheck.jar --trades ... --summary ... --config ... --out-dir ...
```

`audit_report.json`, `audit_report.md` and the console summary are produced. The exit code
is the gate signal.

### Step 2 — Map the exit code to a gate decision

| Exit code | Status | Gate decision | Action |
| --- | --- | --- | --- |
| `0` | `PASS` | **PASS** | Submit. Verify report with `--verify-report` (§5) and archive evidence (§7). |
| `0` | `PASS_WITH_WARNINGS` | **CONDITIONAL PASS** | Submit unless the warning is unexpected (see §4.1). Open a T+1 correction ticket for each warning. Record the accepted rationale in the gate log. |
| `1` | `FAIL` (one or more `ERROR` findings) | **BLOCKED** | Do **not** submit. Raise an incident (§4.2), remediate the data, re-run from Step 0. |
| `2` | Usage / input / configuration error | **GATE FAILURE** | The run did not evaluate the data. Fix the file path, format or configuration and re-run. Do not treat as a data pass. |

> `--fail-on-warning` exists for pipelines that want a stricter exit code. If the team
> enables it, `PASS_WITH_WARNINGS` exits `1` and is handled as blocked until the warning
> is triaged and either remediated or explicitly waived by the Control Owner.

### Step 3 — Read the report (triage inputs)

- `overall_status`, `counts` — headline result.
- `findings[]` — each finding has `severity`, `rule`, `dataset`, `row` (1-based data row),
  `field`, `value`, `message`.
- `error_rows` — the exact ledger/summary rows excluded from reconciliation. Every row
  with an `ERROR` is excluded from aggregation so a bad row cannot silently inflate a
  group total; the resulting `RECON_*` findings explain the downstream effect.
- `reconciliation.groups[]` — per `(portfolio, currency)` ledger vs summary values,
  difference, and status (`MATCHED`, `MISMATCH`, `MISSING_IN_SUMMARY`, `MISSING_IN_LEDGER`).
- `parameters` — the exact thresholds and allow-lists the run used (effective profile).
- `inputs[]` — SHA-256, byte size, rows, columns of the files evaluated.

### Step 4 — Post-decision actions

- **PASS / CONDITIONAL PASS:** hand off to submission with the SHA-256 of the inputs and
  the report path; confirm the regulator acknowledgement / receipt is stored with the
  evidence; close the gate with the decision record.
- **BLOCKED:** follow §4.2 (incident) and §5 (vendor feed) if applicable. Re-run after
  remediation with a fresh `--out-dir` per attempt (never overwrite evidence from a
  previous run).

### 4.1 `WARNING` handling — the only non-blocking class

At v2.1.0 the rule catalog emits exactly one `WARNING` rule:

| Rule | Meaning | Default handling | Escalation trigger |
| --- | --- | --- | --- |
| `AMOUNT_PRECISION` | An amount carries more decimal places than the configured scale (default: 2) | Non-blocking. Submit; open a **T+1 correction ticket** to fix the upstream rounding/formatting source; record acceptance rationale in the gate log | Same rule fires on ≥ 2 consecutive cycles, or on a material notional → promote to problem record under the upstream team |

Rules that would change gate behaviour (a new threshold, allow-list or tolerance) are
changed through a **profile** (versioned JSON, change control), not by ignoring a
finding. An `ERROR` is never downgraded to a warning by an operator.

### 4.2 `ERROR` handling — block and escalate

| Step | Owner | Action |
| --- | --- | --- |
| 1. Detect | Reporting Ops (gate) | Exit `1`. Stop submission. Capture `audit_report.json`/`.md` in the run's evidence directory. |
| 2. Classify | Reporting Ops + app support | Classify the first/parent cause: data defect in extract (`SCHEMA_*`, `TYPE_*`, `CURRENCY_INVALID`, `INSTRUMENT_INVALID`, `STATUS_INVALID`, `DATE_OUT_OF_RANGE`, `AMOUNT_*`, `NET_AMOUNT_*`, `DUPLICATE_TRADE_ID`, `DUPLICATE_SUMMARY_KEY`) vs tie-out break (`RECON_*`) vs upstream feed outage (§5). |
| 3. Escalate | TPM | Open an incident with severity by deadline proximity: **P1** if T+0 or < 2h to cutoff; **P2** if T+1 with ≥ 2h to cutoff. Notify Control Owner, reporting owner, vendor contact (if upstream). |
| 4. Remediate | Upstream owner / vendor | Fix at source; produce a corrected file with a new SHA-256 and a change note; never hand-edit the ledger in place without dual-control evidence. |
| 5. Re-run | Reporting Ops | New evidence directory; all pre-gate checks repeated; attach the new report to the incident. |
| 6. Cutoff decision | Compliance / Reporting Owner | If not GREEN before cutoff − 1h: decide between late submission, amended filing, or regulatory notification per the regime's rules. The gate does not make this call. |
| 7. Close | TPM | RCA, preventive action, control enhancement; link the incident to the evidence record. |

---

## 5. Upstream / vendor feed failure playbook

### 5.1 Symptoms and immediate checks

| Symptom | Check first | Likely owner |
| --- | --- | --- |
| File missing / zero bytes / arrives after landing deadline | Vendor delivery log, SFTP/mailbox, manifest | Vendor / upstream |
| SHA-256 differs from vendor manifest | Re-download; compare byte size and row count | Vendor / transport |
| Row count drift (> ±20% vs expected) | Partial delivery or duplicate drop; check vendor batch id | Vendor / upstream |
| `SCHEMA_MISSING_COLUMN` / column rename | Vendor release note or format change; schema contract | Vendor + app support |
| `TYPE_INVALID_*`, `SCHEMA_REQUIRED_FIELD` in blocks | Extract truncation, encoding change, delimiter change | Vendor / upstream |
| `RECON_*` mismatch with unchanged ledger | Summary built from a different ledger cut (cut-off mismatch) | Upstream / batch orchestration |
| `RECON_MISSING_IN_SUMMARY` / `MISSING_IN_LEDGER` | Late trades after summary cut; cancelled-trade filter difference | Upstream process |
| Gate exit `2` | Path, file format, or profile invalid | Reporting Ops (local) |

### 5.2 Response flow

1. **Freeze.** Do not submit. Do not hand-edit files to make the gate pass.
2. **Collect evidence.** The failed `audit_report.json`/`.md`, the input file name, size
   and SHA-256, the vendor manifest / batch id, and the timestamp the file landed.
3. **Contact the vendor service desk** with that evidence and a clear ask: corrected feed
   ETA and root cause. Ask for the corrected file's new SHA-256 and row count in writing.
4. **Notify the bridge.** TPM opens the incident and notifies Control Owner, reporting
   owner and (if approaching cutoff) Compliance. Log every status update with timestamps.
5. **Evaluate options against the deadline:**
   - **Wait for corrected feed** — preferred when ETA ≤ cutoff − 1h.
   - **Fall back to last known-good file** — only if the regulator's rules permit an
     amendment/correction cycle and the reporting owner approves; record the decision.
   - **Manual workaround / partial submission** — requires dual control, documented
     approval, and Compliance sign-off; never a single-operator call.
6. **Re-run the full gate** on the corrected feed (new evidence directory). Confirm the
   submission job uses the corrected file's SHA-256.
7. **Close the incident** with vendor RCA, SLA/penalty review, preventive control (for
   example an added pre-gate assertion on row count or an earlier landing alert), and a
   link from the incident to the evidence record.

### 5.3 Do-not list

- Do **not** edit input files, config profiles or `audit_report.json` by hand to clear a gate.
- Do **not** downgrade/ignore an `ERROR`, or re-run with a loosened profile to force a pass
  without change control approval.
- Do **not** overwrite evidence from a prior run; each attempt gets its own directory.
- Do **not** submit a file whose SHA-256 differs from the one in the gate report.

---

## 6. Regulatory profile catalog (`configs/`)

Profiles are flat JSON objects with the `ValidationConfig` schema; unresolved keys keep
defaults, and explicit CLI flags override the profile. Every profile is version-controlled
and reviewed like code.

| Profile | Control purpose | Key parameters |
| --- | --- | --- |
| `configs/otc_trade_reporting.json` | OTC derivatives trade reporting (CFTC/EMIR-style): strict currency and instrument allow-lists, notional range, 2-decimal scale | Currencies: `AUD CAD CHF EUR GBP JPY KRW SGD USD`; instruments: `CDS FX_FORWARD FX_SWAP IRS`; notional `100,000.00 – 10,000,000,000.00`; `max_abs_net 50,000,000.00`; tolerance `0.01`; scale `2` |
| `configs/ifrs9_ledger_recon.json` | IFRS 9 ledger-to-subledger reconciliation: **zero-tolerance** exact tie-out | `reconciliation_tolerance: "0.00"`; full default instrument/currency allow-lists; notional `0.01 – 10,000,000,000.00`; scale `2` |
| `configs/internal_control_sox.json` | SOX/ICOFR internal-control audit evidence: tightened thresholds and exact tie-out | Notional `10,000.00 – 8,000,000,000.00`; `max_abs_net 25,000,000.00`; tolerance `0.00`; scale `2`; full allow-lists |

**Profile governance:** thresholds are applied to the amount as reported (no FX
conversion), so calibrate per reporting currency/portfolio. Changing a profile requires a
pull request, a Control Owner approval and a change ticket; record the profile's commit
SHA in the evidence record for the run.

---

## 7. Audit evidence retention checklist

For **every** gate run (accepted, conditional and blocked):

- [ ] `audit_report.json` — machine-readable evidence, includes `parameters`, `inputs[]`
      fingerprints, `findings[]`, `error_rows`, `reconciliation`, `report_sha256`.
- [ ] `audit_report.md` — human-readable twin for reviewers.
- [ ] `./regcheck --verify-report <audit_report.json>` output showing
      `Integrity: VALID` (exit `0`); record the command date/operator.
- [ ] **Exact input files** (or an immutable archived copy) with the SHA-256 and byte size
      that appear in `inputs[]`. Fingerprints without the retained file cannot be re-performed.
- [ ] Effective **configuration profile**: file path, `parameters` block from the report,
      and the profile's version-control commit SHA.
- [ ] **Tool version** (`regcheck --version`) and the source commit/release tag.
- [ ] Run metadata: run id, UTC `generated_at_utc`, operator identity, gate decision
      (`PASS` / `CONDITIONAL PASS` / `BLOCKED`), approver, incident / ticket reference.
- [ ] For conditional passes: accepted rationale for each `WARNING` and the linked T+1
      correction ticket.
- [ ] For blocks: incident record, remediation change note, corrected file fingerprint,
      re-run report, and Compliance decision on late/amended submission (if any).
- [ ] Submission confirmation / regulator acknowledgement stored alongside the evidence.

**Retention controls**

1. Store evidence in a **write-restricted, append-only/WORM** location; generate into a
   new directory per attempt and never edit after the fact.
2. Retention period follows the firm's records-retention policy and the regulator's
   requirement for the regime (confirm with Compliance; commonly measured in years, not
   months).
3. `report_sha256` is an unkeyed hash — tamper-evident, not a signature (see
   [`ADR-003`](ADR.md#adr-003-normalized-sha-256-integrity-evidence-and-its-boundary-to-pki-signatures)).
   Where non-repudiation is required, sign the digest via the organization's KMS/HSM or
   PKI signing service and store the signature with the report.
4. Separation of duties: the operator running the gate cannot alter the evidence store or
   the profile repository.
5. Periodic control test: sample archived reports, re-run `--verify-report`, confirm
   inputs still match their fingerprints (or that the archived copies do), and evidence
   the result as part of SOX/ICOFR testing.

---

## 8. Quick reference

```bash
# tool version (build first with ./build.sh or mvn -q package)
./regcheck --version

# gate run with a regulatory profile
./regcheck --trades ledger.csv --summary summary.csv \
  --config configs/ifrs9_ledger_recon.json \
  --out-dir evidence/2026-12-18/run-01/

# verify a stored report (exit 0 valid, 1 tampered, 2 unreadable)
./regcheck --verify-report evidence/2026-12-18/run-01/audit_report.json

# unit + property tests (125 JUnit 5 tests)
mvn verify                          # or: JUNIT_JAR=/path/to/junit-console.jar ./build.sh test
```

| Exit code | Meaning | Gate action |
| --- | --- | --- |
| `0` | `PASS` or `PASS_WITH_WARNINGS` (without `--fail-on-warning`) | Submit (warnings → T+1 ticket) |
| `1` | `FAIL` — at least one `ERROR`; or tampered report on verify | Block, incident, remediate, re-run |
| `2` | Usage/input/config error; unreadable report | Fix files/profile, re-run |

**Finding classes:** severity is fixed by the rule catalog (`com.regcheck.rules.RuleCatalog`) — 22
`ERROR` rules + 1 `WARNING` rule (`AMOUNT_PRECISION`) as of v2.1.0. To see what a run
evaluated, read `checks[]` and `parameters` in `audit_report.json`.

---

## Related documents

- [`../README.md`](../README.md) — CLI reference, profiles, report structure, rule reference.
- [`ADR.md`](ADR.md) — design rationale (decimal arithmetic, stdlib-only architecture, integrity hash boundary, Python → Java migration).
- [`SPECIFICATION.md`](SPECIFICATION.md) — formal invariants and integrity protocol.
