"""Audit-trail report generation (Markdown + JSON).

The report is the evidentiary output of regcheck: it records *what* was
checked, *which exact input bytes* were checked (SHA-256 fingerprints),
*when* the check ran, and *which rows* failed. Re-running the tool on
identical inputs with identical parameters reproduces the same findings.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .validator import CHECK_GROUPS, RULE_CATALOG, ValidationResult

REPORT_SCHEMA_VERSION = "1.0"
TOOL_NAME = "regcheck"
JSON_FILENAME = "audit_report.json"
MARKDOWN_FILENAME = "audit_report.md"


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
    return report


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
