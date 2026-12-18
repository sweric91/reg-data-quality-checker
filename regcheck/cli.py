"""Command-line interface for regcheck.

Usage:
    python3 -m regcheck --trades sample_data/trades.csv \
        --summary sample_data/summary.csv --out-dir out/

Exit codes:
    0  validation passed (PASS, or PASS_WITH_WARNINGS unless --fail-on-warning)
    1  validation failed (ERROR-level findings, or warnings with --fail-on-warning)
    2  usage or input error (file missing, unreadable, invalid configuration)
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional, Sequence

from . import __version__
from .report import build_report, write_reports
from .validator import (
    DEFAULT_ALLOWED_CURRENCIES,
    InputError,
    ValidationConfig,
    validate,
)

EXIT_OK = 0
EXIT_VALIDATION_FAILED = 1
EXIT_USAGE_ERROR = 2


def _decimal_arg(name: str):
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


def _date_arg(name: str):
    def _convert(text: str) -> date:
        try:
            return date.fromisoformat(text)
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"{name} must be an ISO date (YYYY-MM-DD), got '{text}'"
            ) from None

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


def _currencies_arg(text: str) -> frozenset[str]:
    items = frozenset(part.strip().upper() for part in text.split(",") if part.strip())
    if not items:
        raise argparse.ArgumentTypeError("--allowed-currencies must not be empty")
    return items


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="regcheck",
        description=(
            "Validate regulatory reporting datasets (trades ledger and summary "
            "report) and write an audit-trail report."
        ),
    )
    parser.add_argument(
        "--trades",
        required=True,
        metavar="PATH",
        help="Trade-level ledger dataset (CSV or JSON).",
    )
    parser.add_argument(
        "--summary",
        required=True,
        metavar="PATH",
        help="Aggregated summary dataset (CSV or JSON).",
    )
    parser.add_argument(
        "--out-dir",
        default="out",
        metavar="DIR",
        help="Directory for audit_report.md and audit_report.json (default: out).",
    )

    thresholds = parser.add_argument_group("thresholds")
    thresholds.add_argument(
        "--date-from",
        type=_date_arg("--date-from"),
        default=date(2020, 1, 1),
        metavar="YYYY-MM-DD",
        help="Earliest allowed trade_date (default: 2020-01-01).",
    )
    thresholds.add_argument(
        "--date-to",
        type=_date_arg("--date-to"),
        default=date(2030, 12, 31),
        metavar="YYYY-MM-DD",
        help="Latest allowed trade_date (default: 2030-12-31).",
    )
    thresholds.add_argument(
        "--min-notional",
        type=_decimal_arg("--min-notional"),
        default=Decimal("0.01"),
        metavar="DECIMAL",
        help="Minimum allowed notional_amount (default: 0.01).",
    )
    thresholds.add_argument(
        "--max-notional",
        type=_decimal_arg("--max-notional"),
        default=Decimal("10000000000"),
        metavar="DECIMAL",
        help="Maximum allowed notional_amount (default: 10000000000).",
    )
    thresholds.add_argument(
        "--max-abs-net",
        type=_decimal_arg("--max-abs-net"),
        default=Decimal("1000000000"),
        metavar="DECIMAL",
        help="Maximum allowed absolute net_amount (default: 1000000000).",
    )
    thresholds.add_argument(
        "--tolerance",
        type=_decimal_arg("--tolerance"),
        default=Decimal("0.01"),
        metavar="DECIMAL",
        help="Reconciliation tolerance per group and metric (default: 0.01).",
    )

    domain = parser.add_argument_group("domain codes")
    domain.add_argument(
        "--allowed-currencies",
        type=_currencies_arg,
        default=frozenset(DEFAULT_ALLOWED_CURRENCIES),
        metavar="CSV",
        help=(
            "Comma-separated allowed currency codes "
            "(default: AUD,CAD,CHF,CNY,EUR,GBP,HKD,JPY,KRW,SGD,USD)."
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


def _print_summary(
    report: dict, paths: dict[str, Path], printed_limit: int = 10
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


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = ValidationConfig(
            date_from=args.date_from,
            date_to=args.date_to,
            min_notional=args.min_notional,
            max_notional=args.max_notional,
            max_abs_net_amount=args.max_abs_net,
            allowed_currencies=args.allowed_currencies,
            reconciliation_tolerance=args.tolerance,
        )
    except ValueError as exc:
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
