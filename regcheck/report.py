"""Audit-trail report generation (Markdown + JSON) and integrity verification.

The report is the evidentiary output of regcheck: it records *what* was
checked, *which exact input bytes* were checked (SHA-256 fingerprints),
*when* the check ran, and *which rows* failed. Re-running the tool on
identical inputs with identical parameters reproduces the same findings.

Integrity hash
--------------
``audit_report.json`` carries a top-level ``report_sha256`` field: the
SHA-256 digest of the canonical JSON serialization of the whole report
payload *excluding* ``report_sha256`` itself (keys sorted, compact
``\",\"``/``\":\"`` separators, UTF-8, no ASCII escaping). The payload
includes the input file SHA-256 fingerprints in ``inputs[]``, so any
modification to a finding, status, parameter, input fingerprint or the
stored digest is detected by :func:`verify_report_dict` /
:func:`verify_report_file` (CLI: ``python3 -m regcheck --verify-report``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from . import __version__
from .models import InputError
from .validator import CHECK_GROUPS, RULE_CATALOG, ValidationResult

REPORT_SCHEMA_VERSION = "1.1"
TOOL_NAME = "regcheck"
JSON_FILENAME = "audit_report.json"
MARKDOWN_FILENAME = "audit_report.md"
REPORT_HASH_FIELD = "report_sha256"
INTEGRITY_ALGORITHM = "SHA-256"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _iso_utc(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc).replace(microsecond=0)
    return moment.isoformat().replace("+00:00", "Z")


def _build_checks(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for check_id, title in CHECK_GROUPS:
        rules = [rule for rule, meta in RULE_CATALOG.items() if meta["check"] == check_id]
        errors = sum(
            1 for f in findings if f["check"] == check_id and f["severity"] == "ERROR"
        )
        warnings = sum(
            1 for f in findings if f["check"] == check_id and f["severity"] == "WARNING"
        )
        if errors:
            status = "FAIL"
        elif warnings:
            status = "WARN"
        else:
            status = "PASS"
        checks.append(
            {
                "id": check_id,
                "title": title,
                "rules_evaluated": len(rules),
                "rules": rules,
                "errors": errors,
                "warnings": warnings,
                "status": status,
            }
        )
    return checks


def build_report(
    result: ValidationResult, generated_at: Optional[datetime] = None
) -> dict[str, Any]:
    """Convert a :class:`ValidationResult` into the JSON report structure."""

    moment = generated_at or datetime.now(timezone.utc)
    findings = [f.to_dict() for f in result.findings]
    checks = _build_checks(findings)

    error_rows: dict[str, list[int]] = {"trades": [], "summary": []}
    for f in findings:
        if (
            f["severity"] == "ERROR"
            and f["row"] is not None
            and f["dataset"] in error_rows
        ):
            if f["row"] not in error_rows[f["dataset"]]:
                error_rows[f["dataset"]].append(f["row"])
    for key in error_rows:
        error_rows[key].sort()

    reconciliation = result.reconciliation.to_dict()

    report: dict[str, Any] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": __version__},
        "generated_at_utc": _iso_utc(moment),
        "overall_status": result.status,
        "counts": {
            "errors": result.error_count,
            "warnings": result.warning_count,
            "datasets": len(result.datasets),
            "rows_evaluated": result.rows_evaluated,
            "rules_evaluated": len(RULE_CATALOG),
            "findings_total": len(findings),
        },
        "parameters": result.config.to_dict(),
        "inputs": [meta.to_dict() for meta in result.datasets],
        "checks": checks,
        "findings": findings,
        "error_rows": error_rows,
        "reconciliation": reconciliation,
    }
    report[REPORT_HASH_FIELD] = compute_report_sha256(report)
    return report


# --------------------------------------------------------------------------
# Integrity hash & verification
# --------------------------------------------------------------------------


def canonical_payload(report: Mapping[str, Any]) -> dict[str, Any]:
    """Return the report payload that is covered by ``report_sha256``."""

    return {key: value for key, value in report.items() if key != REPORT_HASH_FIELD}


def canonical_json(payload: Any) -> str:
    """Deterministic canonical JSON: sorted keys, compact separators, UTF-8."""

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def compute_report_sha256(report: Mapping[str, Any]) -> str:
    """Compute the deterministic SHA-256 integrity hash of a report payload."""

    canonical = canonical_json(canonical_payload(report))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InputFingerprintCheck:
    """Informational cross-check of an input file recorded in a report."""

    dataset: str
    path: str
    status: str  # MATCH | MISMATCH | MISSING | UNREADABLE
    expected_sha256: str
    actual_sha256: Optional[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "path": self.path,
            "status": self.status,
            "expected_sha256": self.expected_sha256,
            "actual_sha256": self.actual_sha256,
        }


@dataclass(frozen=True)
class ReportVerification:
    """Result of verifying an audit report's integrity hash."""

    path: str
    valid: bool
    stored_sha256: Optional[str]
    computed_sha256: str
    reason: str
    schema_version: Optional[str] = None
    tool: Optional[str] = None
    overall_status: Optional[str] = None
    inputs: tuple[InputFingerprintCheck, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "valid": self.valid,
            "stored_sha256": self.stored_sha256,
            "computed_sha256": self.computed_sha256,
            "reason": self.reason,
            "schema_version": self.schema_version,
            "tool": self.tool,
            "overall_status": self.overall_status,
            "inputs": [check.to_dict() for check in self.inputs],
        }


def _hash_file_bytes(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_input_fingerprint(
    item: Mapping[str, Any], base_dir: Optional[Path]
) -> Optional[InputFingerprintCheck]:
    dataset = item.get("dataset")
    recorded_path = item.get("path")
    expected = item.get("sha256")
    if (
        not isinstance(dataset, str)
        or not isinstance(recorded_path, str)
        or not isinstance(expected, str)
    ):
        return None
    candidate = Path(recorded_path)
    if not candidate.is_absolute() and base_dir is not None:
        candidate = base_dir / candidate
    if not candidate.is_file():
        return InputFingerprintCheck(dataset, recorded_path, "MISSING", expected, None)
    try:
        actual = _hash_file_bytes(candidate)
    except OSError:
        return InputFingerprintCheck(
            dataset, recorded_path, "UNREADABLE", expected, None
        )
    status = "MATCH" if hmac.compare_digest(actual, expected) else "MISMATCH"
    return InputFingerprintCheck(dataset, recorded_path, status, expected, actual)


def verify_report_dict(
    report: Mapping[str, Any],
    *,
    path: str = "<memory>",
    check_inputs: bool = False,
    base_dir: Optional[Path] = None,
) -> ReportVerification:
    """Verify the ``report_sha256`` integrity hash of an in-memory report."""

    stored_raw = report.get(REPORT_HASH_FIELD)
    stored = stored_raw if isinstance(stored_raw, str) else None

    schema_version = report.get("report_schema_version")
    schema_version = schema_version if isinstance(schema_version, str) else None
    tool: Optional[str] = None
    tool_block = report.get("tool")
    if isinstance(tool_block, Mapping):
        name = tool_block.get("name")
        version = tool_block.get("version")
        if isinstance(name, str) and isinstance(version, str):
            tool = f"{name} {version}"
    overall_status = report.get("overall_status")
    overall_status = overall_status if isinstance(overall_status, str) else None

    input_checks: list[InputFingerprintCheck] = []
    if check_inputs:
        raw_inputs = report.get("inputs")
        if isinstance(raw_inputs, list):
            for item in raw_inputs:
                if not isinstance(item, Mapping):
                    continue
                checked = _check_input_fingerprint(item, base_dir)
                if checked is not None:
                    input_checks.append(checked)

    try:
        computed = compute_report_sha256(report)
    except (TypeError, ValueError) as exc:
        return ReportVerification(
            path=path,
            valid=False,
            stored_sha256=stored,
            computed_sha256="",
            reason=f"report payload is not canonically serializable: {exc}",
            schema_version=schema_version,
            tool=tool,
            overall_status=overall_status,
            inputs=tuple(input_checks),
        )

    if stored is None:
        valid = False
        reason = f"'{REPORT_HASH_FIELD}' is missing from the report"
    elif not _SHA256_RE.match(stored):
        valid = False
        reason = f"'{REPORT_HASH_FIELD}' is not a 64-character lowercase hex digest"
    elif not hmac.compare_digest(stored, computed):
        valid = False
        reason = (
            "report payload digest does not match report_sha256 "
            "(report was modified or corrupted)"
        )
    else:
        valid = True
        reason = "report payload matches report_sha256"

    return ReportVerification(
        path=path,
        valid=valid,
        stored_sha256=stored,
        computed_sha256=computed,
        reason=reason,
        schema_version=schema_version,
        tool=tool,
        overall_status=overall_status,
        inputs=tuple(input_checks),
    )


def verify_report_file(
    path: str | Path, *, check_inputs: bool = False
) -> ReportVerification:
    """Load ``audit_report.json`` from disk and verify its integrity hash."""

    file_path = Path(path)
    if not file_path.is_file():
        raise InputError(f"report file not found: {file_path}")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read report file {file_path}: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"report file is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise InputError("report JSON must be an object")
    return verify_report_dict(
        payload,
        path=file_path.as_posix(),
        check_inputs=check_inputs,
        base_dir=Path.cwd(),
    )


# --------------------------------------------------------------------------
# Markdown rendering
# --------------------------------------------------------------------------


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    text = str(value)
    if text == "":
        return "-"
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |"]
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
    for row in rows:
        lines.append("| " + " | ".join(_cell(c) for c in row) + " |")
    return lines


def render_markdown(report: dict[str, Any]) -> str:
    """Render the JSON report structure as a human-readable audit report."""

    lines: list[str] = []
    add = lines.append

    add("# Regulatory Data Quality Audit Report")
    add("")
    add(f"- **Overall status:** `{report['overall_status']}`")
    add(f"- **Generated (UTC):** `{report['generated_at_utc']}`")
    add(
        f"- **Tool:** `{report['tool']['name']} {report['tool']['version']}` "
        f"(report schema v{report['report_schema_version']})"
    )
    counts = report["counts"]
    add(
        f"- **Summary:** {counts['errors']} error(s), {counts['warnings']} warning(s) "
        f"across {counts['rows_evaluated']} data row(s), "
        f"{counts['rules_evaluated']} rules evaluated"
    )
    add("")

    # 1. Inputs -----------------------------------------------------------
    add("## 1. Inputs and Integrity Fingerprints")
    add("")
    add(
        "SHA-256 digests are computed over the raw bytes of each input file. "
        "They bind this report to the exact data that was validated."
    )
    add("")
    input_rows = [
        [
            item["dataset"],
            f"`{item['path']}`",
            item["format"],
            item["row_count"],
            item["size_bytes"],
            f"`{item['sha256']}`",
        ]
        for item in report["inputs"]
    ]
    lines.extend(
        _table(
            ["Dataset", "Path", "Format", "Rows", "Size (bytes)", "SHA-256"],
            input_rows,
        )
    )
    add("")

    # 2. Parameters -------------------------------------------------------
    add("## 2. Validation Parameters")
    add("")
    param_rows: list[list[Any]] = []
    for key, value in report["parameters"].items():
        if isinstance(value, list):
            rendered = ", ".join(str(v) for v in value)
        else:
            rendered = value
        param_rows.append([key, rendered])
    lines.extend(_table(["Parameter", "Value"], param_rows))
    add("")

    # 3. Checks -----------------------------------------------------------
    add("## 3. Check Results")
    add("")
    check_rows = [
        [c["title"], c["rules_evaluated"], c["errors"], c["warnings"], c["status"]]
        for c in report["checks"]
    ]
    lines.extend(
        _table(["Check", "Rules evaluated", "Errors", "Warnings", "Status"], check_rows)
    )
    add("")

    # 4. Reconciliation ----------------------------------------------------
    recon = report["reconciliation"]
    totals = recon["totals"]
    add("## 4. Reconciliation Detail")
    add("")
    add(f"- **Reconciliation status:** `{recon['status']}`")
    add(f"- **Tolerance (per group and metric):** {recon['tolerance']}")
    add(
        f"- **Ledger rows:** {totals['trade_rows_total']} total, "
        f"{totals['trade_rows_excluded_error']} excluded for validation errors, "
        f"{totals['trade_rows_excluded_status']} excluded by status "
        f"(statuses excluded from aggregation: see parameters)"
    )
    add(
        f"- **Aggregated ledger:** {totals['ledger_trade_count']} trades, "
        f"notional {totals['ledger_total_notional']}, net {totals['ledger_total_net_amount']}"
    )
    add(
        f"- **Aggregated summary:** {totals['summary_trade_count']} trades, "
        f"notional {totals['summary_total_notional']}, net {totals['summary_total_net_amount']}"
    )
    add(
        f"- **Difference (ledger - summary):** count {totals['count_difference']}, "
        f"notional {totals['notional_difference']}, net {totals['net_difference']}"
    )
    add(
        f"- **Groups:** {totals['matched_groups']} matched, "
        f"{totals['mismatched_groups']} unmatched out of "
        f"{len(recon['groups'])} group(s) evaluated"
    )
    add("")
    if recon["groups"]:
        group_rows = [
            [
                g["portfolio"],
                g["currency"],
                g["ledger_trade_count"],
                g["summary_trade_count"],
                g["count_diff"],
                g["ledger_total_notional"],
                g["summary_total_notional"],
                g["notional_diff"],
                g["ledger_total_net_amount"],
                g["summary_total_net_amount"],
                g["net_diff"],
                g["status"],
            ]
            for g in recon["groups"]
        ]
        lines.extend(
            _table(
                [
                    "Portfolio",
                    "Currency",
                    "Ledger count",
                    "Summary count",
                    "Count diff",
                    "Ledger notional",
                    "Summary notional",
                    "Notional diff",
                    "Ledger net",
                    "Summary net",
                    "Net diff",
                    "Status",
                ],
                group_rows,
            )
        )
    else:
        add("_No reconciliation groups were available._")
    add("")

    # 5. Findings ----------------------------------------------------------
    add("## 5. Findings")
    add("")
    findings = report["findings"]
    if not findings:
        add(
            f"No findings. All {counts['rules_evaluated']} configured rules passed "
            "for both datasets."
        )
    else:
        add(
            "`Row` is the 1-based record number inside the dataset "
            "(CSV: first data row after the header is row 1)."
        )
        add("")
        finding_rows = [
            [
                index,
                f["severity"],
                f["rule"],
                f["dataset"],
                f["row"],
                f["field"],
                f["value"],
                f["message"],
            ]
            for index, f in enumerate(findings, start=1)
        ]
        lines.extend(
            _table(
                ["#", "Severity", "Rule", "Dataset", "Row", "Field", "Value", "Message"],
                finding_rows,
            )
        )
    add("")

    # 6. Error rows --------------------------------------------------------
    add("## 6. Error Rows")
    add("")
    for dataset in ("trades", "summary"):
        rows = report["error_rows"].get(dataset, [])
        if rows:
            add(f"- **{dataset}:** rows {', '.join(str(r) for r in rows)}")
        else:
            add(f"- **{dataset}:** none")
    add("")

    # 7. Attestation -------------------------------------------------------
    add("## 7. Attestation")
    add("")
    add(
        "This report was generated automatically by "
        f"`{report['tool']['name']} {report['tool']['version']}`. "
        "Re-running the tool with the recorded parameters against inputs that have "
        "identical SHA-256 fingerprints reproduces the same findings; only the "
        "generation timestamp differs."
    )
    add("")
    add(f"- **Integrity hash (`report_sha256`):** `{report[REPORT_HASH_FIELD]}`")
    add(
        "- **Integrity algorithm:** SHA-256 over the canonical JSON representation "
        "of this report (object keys sorted, compact separators, UTF-8, no ASCII "
        "escaping), excluding the `report_sha256` field itself. The input file "
        "fingerprints in Section 1 are part of the hashed payload."
    )
    add("")
    add("Verify integrity with:")
    add("")
    add("```bash")
    add("python3 -m regcheck --verify-report <path/to/audit_report.json>")
    add("```")
    add("")

    return "\n".join(lines)


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def write_reports(report: dict[str, Any], out_dir: str | Path) -> dict[str, Path]:
    """Write ``audit_report.json`` and ``audit_report.md`` into ``out_dir``."""

    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)

    json_path = directory / JSON_FILENAME
    markdown_path = directory / MARKDOWN_FILENAME

    json_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    markdown_path.write_text(render_markdown(report), encoding="utf-8")

    return {"json": json_path, "markdown": markdown_path}
