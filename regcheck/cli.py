"""Command-line interface for regcheck.

Usage:
    python3 -m regcheck --trades sample_data/trades.csv \\
        --summary sample_data/summary.csv --out-dir out/ [--config profile.json]

    python3 -m regcheck --verify-report out/audit_report.json

Exit codes:
    0  validation passed (PASS, or PASS_WITH_WARNINGS unless --fail-on-warning);
       or --verify-report confirmed the report integrity hash
    1  validation failed (ERROR-level findings, or warnings with
       --fail-on-warning); or --verify-report detected a tampered/invalid report
    2  usage or input error (file missing, unreadable, invalid configuration)
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from . import __version__
from .config import load_config_file
from .models import ConfigError, InputError, ValidationConfig
from .report import (
    ReportVerification,
    build_report,
    verify_report_file,
    write_reports,
)
from .validator import validate

EXIT_OK = 0
EXIT_VALIDATION_FAILED = 1
EXIT_USAGE_ERROR = 2


def _decimal_arg(name: str) -> Callable[[str], Decimal]:
    def _convert(text: str) -> Decimal:
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise argparse.ArgumentTypeError(
                f"{name} must be a decimal number, got '{text}'"
            ) from None
        if not value.is_finite():
            raise argparse.ArgumentTypeError(f"{name} must be a finite number")
        return value

    return _convert


def _date_arg(name: str) -> Callable[[str], date]:
    def _convert(text: str) -> date:
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"{name} must be an ISO date (YYYY-MM-DD), got '{text}'"
            ) from None

    return _convert


def _non_negative_int_arg(name: str) -> Callable[[str], int]:
    def _convert(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"{name} must be an integer, got '{text}'"
            ) from None
        if value < 0:
            raise argparse.ArgumentTypeError(f"{name} must not be negative")
        return value

    return _convert


def _timestamp_arg(text: str) -> datetime:
    candidate = text.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--timestamp must be ISO-8601, got '{text}'"
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _code_list_arg(
    name: str, *, uppercase: bool = False, allow_empty: bool = False
) -> Callable[[str], frozenset[str]]:
    def _convert(text: str) -> frozenset[str]:
        items: set[str] = set()
        for part in text.split(","):
            token = part.strip()
            if token:
                items.add(token.upper() if uppercase else token)
        if not items and not allow_empty:
            raise argparse.ArgumentTypeError(f"{name} must not be empty")
        return frozenset(items)

    return _convert


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="regcheck",
        description=(
            "Validate regulatory reporting datasets (trades ledger and summary "
            "report), write an audit-trail report, and verify report integrity."
        ),
    )
    parser.add_argument(
        "--trades",
        default=None,
        metavar="PATH",
        help="Trade-level ledger dataset (CSV or JSON). Required unless --verify-report is used.",
    )
    parser.add_argument(
        "--summary",
        default=None,
        metavar="PATH",
        help="Aggregated summary dataset (CSV or JSON). Required unless --verify-report is used.",
    )
    parser.add_argument(
        "--out-dir",
        default="out",
        metavar="DIR",
        help="Directory for audit_report.md and audit_report.json (default: out).",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help=(
            "JSON configuration profile with thresholds, allow-lists and tolerance. "
            "Omitted keys keep defaults; explicit CLI flags override the profile."
        ),
    )
    parser.add_argument(
        "--verify-report",
        default=None,
        metavar="PATH",
        help=(
            "Verify the report_sha256 integrity hash of an existing audit_report.json "
            "and exit (0 valid, 1 invalid/tampered, 2 unreadable)."
        ),
    )

    thresholds = parser.add_argument_group("thresholds")
    thresholds.add_argument(
        "--date-from",
        type=_date_arg("--date-from"),
        default=None,
        metavar="YYYY-MM-DD",
        help="Earliest allowed trade_date (default: 2020-01-01).",
    )
    thresholds.add_argument(
        "--date-to",
        type=_date_arg("--date-to"),
        default=None,
        metavar="YYYY-MM-DD",
        help="Latest allowed trade_date (default: 2030-12-31).",
    )
    thresholds.add_argument(
        "--min-notional",
        type=_decimal_arg("--min-notional"),
        default=None,
        metavar="DECIMAL",
        help="Minimum allowed notional_amount (default: 0.01).",
    )
    thresholds.add_argument(
        "--max-notional",
        type=_decimal_arg("--max-notional"),
        default=None,
        metavar="DECIMAL",
        help="Maximum allowed notional_amount (default: 10000000000).",
    )
    thresholds.add_argument(
        "--max-abs-net",
        type=_decimal_arg("--max-abs-net"),
        default=None,
        metavar="DECIMAL",
        help="Maximum allowed absolute net_amount (default: 1000000000).",
    )
    thresholds.add_argument(
        "--tolerance",
        type=_decimal_arg("--tolerance"),
        default=None,
        metavar="DECIMAL",
        help="Reconciliation tolerance per group and metric (default: 0.01).",
    )
    thresholds.add_argument(
        "--max-decimal-places",
        type=_non_negative_int_arg("--max-decimal-places"),
        default=None,
        metavar="INT",
        help="Maximum decimal places before AMOUNT_PRECISION warns (default: 2).",
    )

    domain = parser.add_argument_group("domain codes")
    domain.add_argument(
        "--allowed-currencies",
        type=_code_list_arg("--allowed-currencies", uppercase=True),
        default=None,
        metavar="CSV",
        help=(
            "Comma-separated allowed currency codes "
            "(default: AUD,CAD,CHF,CNY,EUR,GBP,HKD,JPY,KRW,SGD,USD)."
        ),
    )
    domain.add_argument(
        "--allowed-instruments",
        type=_code_list_arg("--allowed-instruments"),
        default=None,
        metavar="CSV",
        help=(
            "Comma-separated allowed instrument types "
            "(default: BOND,CDS,EQUITY_SWAP,FX_FORWARD,FX_SWAP,IRS)."
        ),
    )
    domain.add_argument(
        "--allowed-statuses",
        type=_code_list_arg("--allowed-statuses"),
        default=None,
        metavar="CSV",
        help="Comma-separated allowed trade statuses (default: ACTIVE,MATURED,CANCELLED).",
    )
    domain.add_argument(
        "--excluded-statuses",
        type=_code_list_arg("--excluded-statuses", allow_empty=True),
        default=None,
        metavar="CSV",
        help=(
            "Comma-separated statuses excluded from reconciliation aggregation "
            "(default: CANCELLED; pass an empty string for none)."
        ),
    )

    parser.add_argument(
        "--fail-on-warning",
        action="store_true",
        help="Exit with code 1 when only WARNING-level findings are present.",
    )
    parser.add_argument(
        "--timestamp",
        type=_timestamp_arg,
        default=None,
        metavar="ISO-8601",
        help=(
            "Override the report timestamp (UTC) for reproducible reports. "
            "Defaults to the current time."
        ),
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress the console summary (reports are still written).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def _resolve_config(args: argparse.Namespace) -> ValidationConfig:
    """Resolve effective configuration: defaults < --config profile < CLI flags."""

    base = load_config_file(args.config) if args.config else ValidationConfig()
    overrides: dict[str, Any] = {}
    if args.date_from is not None:
        overrides["date_from"] = args.date_from
    if args.date_to is not None:
        overrides["date_to"] = args.date_to
    if args.min_notional is not None:
        overrides["min_notional"] = args.min_notional
    if args.max_notional is not None:
        overrides["max_notional"] = args.max_notional
    if args.max_abs_net is not None:
        overrides["max_abs_net_amount"] = args.max_abs_net
    if args.allowed_currencies is not None:
        overrides["allowed_currencies"] = args.allowed_currencies
    if args.allowed_instruments is not None:
        overrides["allowed_instruments"] = args.allowed_instruments
    if args.allowed_statuses is not None:
        overrides["allowed_statuses"] = args.allowed_statuses
    if args.excluded_statuses is not None:
        overrides["excluded_statuses"] = args.excluded_statuses
    if args.tolerance is not None:
        overrides["reconciliation_tolerance"] = args.tolerance
    if args.max_decimal_places is not None:
        overrides["max_decimal_places"] = args.max_decimal_places
    if not overrides:
        return base
    return replace(base, **overrides)


def _print_summary(
    report: dict[str, Any], paths: dict[str, Path], printed_limit: int = 10
) -> None:
    counts = report["counts"]
    print(
        f"{report['tool']['name']} {report['tool']['version']} - "
        "regulatory reporting data quality check"
    )
    print(
        f"Overall status: {report['overall_status']} "
        f"(errors: {counts['errors']}, warnings: {counts['warnings']})"
    )

    print("\nInputs")
    by_dataset = {item["dataset"]: item for item in report["inputs"]}
    for dataset in ("trades", "summary"):
        item = by_dataset.get(dataset)
        if item is None:
            continue
        ds_errors = sum(
            1
            for f in report["findings"]
            if f["dataset"] == dataset and f["severity"] == "ERROR"
        )
        ds_warnings = sum(
            1
            for f in report["findings"]
            if f["dataset"] == dataset and f["severity"] == "WARNING"
        )
        print(
            f"  {dataset:<8} rows={item['row_count']:<5} "
            f"errors={ds_errors:<3} warnings={ds_warnings:<3} "
            f"sha256={item['sha256'][:16]}..."
        )

    recon = report["reconciliation"]
    totals = recon["totals"]
    total_groups = len(recon["groups"])
    print(
        f"  reconciliation: {totals['matched_groups']}/{total_groups} groups matched "
        f"(status: {recon['status']}, tolerance: {recon['tolerance']})"
    )

    findings = report["findings"]
    if findings:
        print("\nFindings")
        for finding in findings[:printed_limit]:
            location = finding["dataset"]
            if finding["row"] is not None:
                location += f" row {finding['row']}"
            if finding["field"]:
                location += f" [{finding['field']}]"
            print(
                f"  [{finding['severity']}] {finding['rule']} ({location}): "
                f"{finding['message']}"
            )
        if len(findings) > printed_limit:
            print(f"  ... and {len(findings) - printed_limit} more (see audit report)")

    print("\nReports")
    print(f"  {paths['markdown'].as_posix()}")
    print(f"  {paths['json'].as_posix()}")
    print(f"  report_sha256: {report['report_sha256']}")


def _print_verification(verification: ReportVerification) -> None:
    print(f"regcheck {__version__} - report integrity verification")
    print(f"Report: {verification.path}")
    if verification.tool:
        print(
            f"Tool: {verification.tool} "
            f"(report schema v{verification.schema_version or '?'})"
        )
    if verification.overall_status:
        print(f"Reported overall status: {verification.overall_status}")
    print(
        f"Stored report_sha256:   "
        f"{verification.stored_sha256 or '<missing>'}"
    )
    print(
        f"Computed report_sha256: "
        f"{verification.computed_sha256 or '<unavailable>'}"
    )
    if verification.valid:
        print(
            "Integrity: VALID - report payload matches its SHA-256 integrity hash"
        )
    else:
        print(f"Integrity: INVALID - {verification.reason}")

    if verification.inputs:
        print(
            "\nInput fingerprint cross-check "
            "(informational; does not change report_sha256 validity):"
        )
        for check in verification.inputs:
            print(
                f"  {check.dataset:<8} {check.status:<8} "
                f"sha256={check.expected_sha256[:16]}... path={check.path}"
            )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.verify_report is not None:
        try:
            verification = verify_report_file(args.verify_report, check_inputs=True)
        except InputError as exc:
            print(f"regcheck: error: {exc}", file=sys.stderr)
            return EXIT_USAGE_ERROR
        if not args.quiet:
            _print_verification(verification)
        return EXIT_OK if verification.valid else EXIT_VALIDATION_FAILED

    if args.trades is None or args.summary is None:
        print(
            "regcheck: error: --trades and --summary are required "
            "unless --verify-report is used",
            file=sys.stderr,
        )
        return EXIT_USAGE_ERROR

    try:
        config = _resolve_config(args)
    except (ConfigError, ValueError) as exc:
        print(f"regcheck: error: invalid configuration: {exc}", file=sys.stderr)
        return EXIT_USAGE_ERROR

    try:
        result = validate(args.trades, args.summary, config)
    except InputError as exc:
        print(f"regcheck: error: {exc}", file=sys.stderr)
        return EXIT_USAGE_ERROR

    report = build_report(result, generated_at=args.timestamp)
    try:
        paths = write_reports(report, args.out_dir)
    except OSError as exc:
        print(f"regcheck: error: cannot write reports: {exc}", file=sys.stderr)
        return EXIT_USAGE_ERROR

    if not args.quiet:
        _print_summary(report, paths)

    status = report["overall_status"]
    if status == "FAIL":
        return EXIT_VALIDATION_FAILED
    if status == "PASS_WITH_WARNINGS" and args.fail_on_warning:
        return EXIT_VALIDATION_FAILED
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
