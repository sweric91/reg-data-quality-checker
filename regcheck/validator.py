"""Validation engine for regulatory reporting datasets.

Three validation layers are applied to a ledger (``trades``) and its
aggregated report (``summary``):

1. Schema validation  - required columns / required fields.
2. Type, domain & threshold validation - dates, decimals, integers, currency
   codes, instrument types, statuses, plus threshold / range checks on
   amounts and dates.
3. Reconciliation - the ledger is aggregated per (portfolio, currency) and
   compared against the summary report within a configured tolerance.

The individual checks are declared as rule objects in :mod:`regcheck.rules`;
this module orchestrates loading, rule evaluation, aggregation and result
assembly.

All checks are deterministic and side-effect free: the same inputs and
configuration always produce the same findings, in the same order. All
monetary arithmetic runs inside the exact-decimal working context
(:data:`regcheck.models.DECIMAL_CONTEXT`).
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

# Re-exported public surface (models + rules) so existing imports such as
# ``from regcheck.validator import ValidationConfig, RULE_CATALOG`` keep working.
from .models import (  # noqa: F401
    DEFAULT_ALLOWED_CURRENCIES,
    DEFAULT_ALLOWED_INSTRUMENTS,
    DEFAULT_ALLOWED_STATUSES,
    DEFAULT_EXCLUDED_STATUSES,
    DECIMAL_CONTEXT,
    DECIMAL_PRECISION,
    DECIMAL_ROUNDING,
    SUMMARY_REQUIRED_COLUMNS,
    TRADE_REQUIRED_COLUMNS,
    ConfigError,
    DatasetMeta,
    Finding,
    InputError,
    LoadedDataset,
    NormalizedSummary,
    NormalizedTrade,
    ReconciliationOutcome,
    ValidationConfig,
    ValidationResult,
    _clean_str,
    _dec_str,
    _parse_date,
    _parse_decimal,
    _parse_int,
    decimal_working_context,
    quantize_decimal,
)
from .rules import (  # noqa: F401
    CHECK_GROUPS,
    RECONCILIATION_RULES,
    RULE_CATALOG,
    RULE_DEFINITIONS,
    RULE_REGISTRY,
    SUMMARY_DATASET_RULES,
    SUMMARY_ROW_RULES,
    TRADE_DATASET_RULES,
    TRADE_ROW_RULES,
    DatasetContext,
    GroupReconciliationContext,
    Rule,
    RowContext,
    SharedState,
    make_finding,
    registered_rule_ids,
)

# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def load_dataset(path: str | Path, dataset: str) -> LoadedDataset:
    """Load a CSV or JSON dataset and fingerprint the raw file.

    CSV: first row is the header, subsequent rows are records.
    JSON: an array of objects; object keys form the column set.

    ``row`` numbers used in findings are 1-based record numbers within the
    dataset (CSV: first data row after the header is row 1).
    """

    file_path = Path(path)
    if not file_path.is_file():
        raise InputError(f"{dataset} dataset not found: {file_path}")

    suffix = file_path.suffix.lower()
    raw = file_path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"{dataset} dataset is not valid UTF-8: {file_path}") from exc

    if suffix == ".csv":
        fmt = "csv"
        reader = csv.DictReader(text.splitlines())
        if reader.fieldnames is None:
            raise InputError(f"{dataset} dataset has no header row: {file_path}")
        columns = [str(name).strip() for name in reader.fieldnames]
        rows: list[dict[str, Any]] = []
        for raw_row in reader:
            row: dict[str, Any] = {}
            for key, value in raw_row.items():
                if key is None:
                    continue  # extra cells beyond the header are not addressable
                row[str(key).strip()] = value.strip() if isinstance(value, str) else value
            rows.append(row)
    elif suffix == ".json":
        fmt = "json"
        try:
            payload = json.loads(text, parse_float=Decimal)
        except json.JSONDecodeError as exc:
            raise InputError(f"{dataset} dataset is not valid JSON: {exc}") from exc
        if not isinstance(payload, list):
            raise InputError(
                f"{dataset} dataset JSON must be an array of objects: {file_path}"
            )
        columns = []
        seen: set[str] = set()
        for item in payload:
            if not isinstance(item, dict):
                raise InputError(
                    f"{dataset} dataset JSON array must contain only objects: {file_path}"
                )
            for key in item:
                if key not in seen:
                    seen.add(key)
                    columns.append(str(key))
        rows = [dict(item) for item in payload]
    else:
        raise InputError(
            f"unsupported format for {dataset} dataset: '{suffix}' "
            f"(expected .csv or .json): {file_path}"
        )

    meta = DatasetMeta(
        dataset=dataset,
        path=file_path.as_posix(),
        format=fmt,
        sha256=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
        row_count=len(rows),
        columns=columns,
    )
    return LoadedDataset(meta=meta, columns=columns, rows=rows)


# --------------------------------------------------------------------------
# Row normalization helpers
# --------------------------------------------------------------------------


def _build_normalized_trade(
    values: Mapping[str, Any], config: ValidationConfig
) -> NormalizedTrade:
    trade_date = _parse_date(values.get("trade_date"))
    notional = _parse_decimal(values.get("notional_amount"))
    net_amount = _parse_decimal(values.get("net_amount"))
    return NormalizedTrade(
        trade_id=_clean_str(values.get("trade_id")) or "",
        trade_date=trade_date if trade_date is not None else config.date_from,
        portfolio=_clean_str(values.get("portfolio")) or "",
        instrument_type=_clean_str(values.get("instrument_type")) or "",
        currency=_clean_str(values.get("currency")) or "",
        notional_amount=notional if notional is not None else Decimal("0"),
        net_amount=net_amount if net_amount is not None else Decimal("0"),
        counterparty_id=_clean_str(values.get("counterparty_id")) or "",
        status=_clean_str(values.get("status")) or "",
    )


def _build_normalized_summary(values: Mapping[str, Any]) -> NormalizedSummary:
    trade_count = _parse_int(values.get("trade_count"))
    total_notional = _parse_decimal(values.get("total_notional"))
    total_net = _parse_decimal(values.get("total_net_amount"))
    return NormalizedSummary(
        portfolio=_clean_str(values.get("portfolio")) or "",
        currency=_clean_str(values.get("currency")) or "",
        trade_count=trade_count if trade_count is not None else 0,
        total_notional=total_notional if total_notional is not None else Decimal("0"),
        total_net_amount=total_net if total_net is not None else Decimal("0"),
    )


# --------------------------------------------------------------------------
# Trades validation
# --------------------------------------------------------------------------


def validate_trades(
    loaded: LoadedDataset, config: ValidationConfig
) -> tuple[list[Finding], list[tuple[int, NormalizedTrade]], set[int]]:
    """Validate the trade-level ledger dataset.

    Returns ``(findings, eligible_rows, error_row_numbers)``. Eligible rows
    are those with no ERROR-level finding; they are the only rows used for
    reconciliation so a malformed row cannot silently distort totals.
    """

    findings: list[Finding] = []
    for rule in TRADE_DATASET_RULES:
        findings.extend(rule.evaluate(DatasetContext("trades", loaded, config)))

    eligible: list[tuple[int, NormalizedTrade]] = []
    error_rows: set[int] = set()
    shared = SharedState()
    columns = frozenset(loaded.columns)

    with localcontext(decimal_working_context()):
        for idx, row in enumerate(loaded.rows, start=1):
            context = RowContext(
                dataset="trades",
                row_number=idx,
                raw=row,
                columns=columns,
                config=config,
                shared=shared,
            )
            for rule in TRADE_ROW_RULES:
                context.findings.extend(rule.evaluate(context))
            findings.extend(context.findings)
            if context.has_error:
                error_rows.add(idx)
                continue
            eligible.append((idx, _build_normalized_trade(context.values, config)))

    return findings, eligible, error_rows


# --------------------------------------------------------------------------
# Summary validation
# --------------------------------------------------------------------------


def validate_summary(
    loaded: LoadedDataset, config: ValidationConfig
) -> tuple[list[Finding], list[tuple[int, NormalizedSummary]], set[int]]:
    """Validate the aggregated summary dataset."""

    findings: list[Finding] = []
    for rule in SUMMARY_DATASET_RULES:
        findings.extend(rule.evaluate(DatasetContext("summary", loaded, config)))

    eligible: list[tuple[int, NormalizedSummary]] = []
    error_rows: set[int] = set()
    shared = SharedState()
    columns = frozenset(loaded.columns)

    with localcontext(decimal_working_context()):
        for idx, row in enumerate(loaded.rows, start=1):
            context = RowContext(
                dataset="summary",
                row_number=idx,
                raw=row,
                columns=columns,
                config=config,
                shared=shared,
            )
            for rule in SUMMARY_ROW_RULES:
                context.findings.extend(rule.evaluate(context))
            findings.extend(context.findings)
            if context.has_error:
                error_rows.add(idx)
                continue
            eligible.append((idx, _build_normalized_summary(context.values)))

    return findings, eligible, error_rows


# --------------------------------------------------------------------------
# Reconciliation
# --------------------------------------------------------------------------


def reconcile(
    trades: Sequence[tuple[int, NormalizedTrade]],
    summary: Sequence[tuple[int, NormalizedSummary]],
    config: ValidationConfig,
    *,
    total_trade_rows: int = 0,
    excluded_error_rows: Iterable[int] = (),
) -> tuple[list[Finding], ReconciliationOutcome]:
    """Aggregate eligible ledger trades and reconcile against the summary.

    Aggregation is a single pass over the ledger (hash-map keyed by
    ``(portfolio, currency)``) plus a single pass over the summary: O(N + M)
    time for aggregation and O(K) working memory for K groups. Sorting the
    group keys for deterministic output adds O(K log K).
    """

    findings: list[Finding] = []
    tolerance = config.reconciliation_tolerance

    with localcontext(decimal_working_context()):
        ledger: dict[tuple[str, str], dict[str, Any]] = defaultdict(
            lambda: {"count": 0, "notional": Decimal("0"), "net": Decimal("0")}
        )
        excluded_status_count = 0
        for _row, trade in trades:
            if trade.status in config.excluded_statuses:
                excluded_status_count += 1
                continue
            bucket = ledger[(trade.portfolio, trade.currency)]
            bucket["count"] += 1
            bucket["notional"] += trade.notional_amount
            bucket["net"] += trade.net_amount

        reported: dict[tuple[str, str], NormalizedSummary] = {}
        summary_row_by_key: dict[tuple[str, str], int] = {}
        for row, item in summary:
            key = (item.portfolio, item.currency)
            reported[key] = item
            summary_row_by_key[key] = row

        groups: list[dict[str, Any]] = []
        matched = 0
        rule = RECONCILIATION_RULES[0]

        for key in sorted(set(ledger) | set(reported)):
            portfolio, currency = key
            has_ledger = key in ledger
            has_summary = key in reported

            l_count = ledger[key]["count"] if has_ledger else 0
            l_notional = ledger[key]["notional"] if has_ledger else Decimal("0")
            l_net = ledger[key]["net"] if has_ledger else Decimal("0")

            summary_item = reported.get(key)
            group_outcome = rule.evaluate_group(
                GroupReconciliationContext(
                    portfolio=portfolio,
                    currency=currency,
                    has_ledger=has_ledger,
                    ledger_count=l_count,
                    ledger_notional=l_notional,
                    ledger_net=l_net,
                    summary=summary_item,
                    summary_row=summary_row_by_key.get(key),
                    tolerance=tolerance,
                )
            )
            findings.extend(group_outcome.findings)
            if group_outcome.status == "MATCHED":
                matched += 1

            if summary_item is not None:
                s_count: Optional[int] = summary_item.trade_count
                s_notional: Optional[Decimal] = summary_item.total_notional
                s_net: Optional[Decimal] = summary_item.total_net_amount
            else:
                s_count = s_notional = s_net = None

            groups.append(
                {
                    "portfolio": portfolio,
                    "currency": currency,
                    "ledger_trade_count": l_count,
                    "summary_trade_count": s_count,
                    "count_diff": group_outcome.count_diff,
                    "ledger_total_notional": _dec_str(l_notional),
                    "summary_total_notional": _dec_str(s_notional)
                    if s_notional is not None
                    else None,
                    "notional_diff": _dec_str(group_outcome.notional_diff)
                    if group_outcome.notional_diff is not None
                    else None,
                    "ledger_total_net_amount": _dec_str(l_net),
                    "summary_total_net_amount": _dec_str(s_net)
                    if s_net is not None
                    else None,
                    "net_diff": _dec_str(group_outcome.net_diff)
                    if group_outcome.net_diff is not None
                    else None,
                    "status": group_outcome.status,
                }
            )

        ledger_count = sum(b["count"] for b in ledger.values())
        ledger_notional = sum((b["notional"] for b in ledger.values()), Decimal("0"))
        ledger_net = sum((b["net"] for b in ledger.values()), Decimal("0"))
        summary_count = sum(s.trade_count for s in reported.values())
        summary_notional = sum(
            (s.total_notional for s in reported.values()), Decimal("0")
        )
        summary_net = sum(
            (s.total_net_amount for s in reported.values()), Decimal("0")
        )

        totals = {
            "trade_rows_total": total_trade_rows,
            "trade_rows_excluded_error": len(set(excluded_error_rows)),
            "trade_rows_excluded_status": excluded_status_count,
            "ledger_trade_count": ledger_count,
            "summary_trade_count": summary_count,
            "count_difference": ledger_count - summary_count,
            "ledger_total_notional": _dec_str(ledger_notional),
            "summary_total_notional": _dec_str(summary_notional),
            "notional_difference": _dec_str(ledger_notional - summary_notional),
            "ledger_total_net_amount": _dec_str(ledger_net),
            "summary_total_net_amount": _dec_str(summary_net),
            "net_difference": _dec_str(ledger_net - summary_net),
            "ledger_groups": len(ledger),
            "summary_groups": len(reported),
            "matched_groups": matched,
            "mismatched_groups": len(groups) - matched,
        }

    status = "FAIL" if any(f.severity == "ERROR" for f in findings) else "PASS"
    outcome = ReconciliationOutcome(
        status=status,
        tolerance=_dec_str(tolerance),
        totals=totals,
        groups=groups,
    )
    return findings, outcome


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

_DATASET_RANK = {"trades": 0, "summary": 1, "reconciliation": 2}


def _sort_findings(findings: Iterable[Finding]) -> list[Finding]:
    return sorted(
        findings,
        key=lambda f: (
            _DATASET_RANK.get(f.dataset, 9),
            0 if f.row is None else f.row,
            f.rule,
            f.field or "",
        ),
    )


def validate(
    trades_path: str | Path,
    summary_path: str | Path,
    config: Optional[ValidationConfig] = None,
) -> ValidationResult:
    """Run all validation layers and return the combined result."""

    config = config or ValidationConfig()
    trades_loaded = load_dataset(trades_path, "trades")
    summary_loaded = load_dataset(summary_path, "summary")

    with localcontext(decimal_working_context()):
        trade_findings, trade_rows, trade_error_rows = validate_trades(
            trades_loaded, config
        )
        summary_findings, summary_rows, _summary_error_rows = validate_summary(
            summary_loaded, config
        )
        recon_findings, outcome = reconcile(
            trade_rows,
            summary_rows,
            config,
            total_trade_rows=trades_loaded.meta.row_count,
            excluded_error_rows=trade_error_rows,
        )

    findings = _sort_findings(trade_findings + summary_findings + recon_findings)
    return ValidationResult(
        config=config,
        datasets=[trades_loaded.meta, summary_loaded.meta],
        findings=findings,
        reconciliation=outcome,
        rows_evaluated=trades_loaded.meta.row_count + summary_loaded.meta.row_count,
    )
