"""Validation engine for regulatory reporting datasets.

Three validation layers are applied to a ledger (``trades``) and its
aggregated report (``summary``):

1. Schema validation  - required columns / required fields.
2. Type & domain validation - dates, decimals, integers, currency codes,
   instrument types, statuses, plus threshold / range checks on amounts and
   dates.
3. Reconciliation - the ledger is aggregated per (portfolio, currency) and
   compared against the summary report within a configured tolerance.

All checks are deterministic and side-effect free: the same inputs and
configuration always produce the same findings, in the same order.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

# --------------------------------------------------------------------------
# Dataset contracts
# --------------------------------------------------------------------------

TRADE_REQUIRED_COLUMNS: tuple[str, ...] = (
    "trade_id",
    "trade_date",
    "portfolio",
    "instrument_type",
    "currency",
    "notional_amount",
    "net_amount",
    "counterparty_id",
    "status",
)

SUMMARY_REQUIRED_COLUMNS: tuple[str, ...] = (
    "portfolio",
    "currency",
    "trade_count",
    "total_notional",
    "total_net_amount",
)

DEFAULT_ALLOWED_CURRENCIES: tuple[str, ...] = (
    "AUD",
    "CAD",
    "CHF",
    "CNY",
    "EUR",
    "GBP",
    "HKD",
    "JPY",
    "KRW",
    "SGD",
    "USD",
)

DEFAULT_ALLOWED_INSTRUMENTS: tuple[str, ...] = (
    "BOND",
    "CDS",
    "EQUITY_SWAP",
    "FX_FORWARD",
    "FX_SWAP",
    "IRS",
)

DEFAULT_ALLOWED_STATUSES: tuple[str, ...] = ("ACTIVE", "MATURED", "CANCELLED")
DEFAULT_EXCLUDED_STATUSES: tuple[str, ...] = ("CANCELLED",)

# --------------------------------------------------------------------------
# Rule catalog - single source of truth for rule ids, check groups and
# default severities. The report and README tables are derived from this.
# --------------------------------------------------------------------------

CHECK_GROUPS: tuple[tuple[str, str], ...] = (
    ("schema", "Schema validation"),
    ("type", "Type & format validation"),
    ("domain", "Domain-code validation"),
    ("threshold", "Threshold & range validation"),
    ("uniqueness", "Uniqueness validation"),
    ("reconciliation", "Ledger-to-summary reconciliation"),
)

RULE_CATALOG: dict[str, dict[str, str]] = {
    # -- schema -----------------------------------------------------------
    "SCHEMA_MISSING_COLUMN": {
        "check": "schema",
        "severity": "ERROR",
        "description": "A required column is missing from the dataset header.",
    },
    "SCHEMA_EMPTY_DATASET": {
        "check": "schema",
        "severity": "ERROR",
        "description": "The dataset has a header but contains no data rows.",
    },
    "SCHEMA_REQUIRED_FIELD": {
        "check": "schema",
        "severity": "ERROR",
        "description": "A required field is blank or missing on a row.",
    },
    # -- type -------------------------------------------------------------
    "TYPE_INVALID_DATE": {
        "check": "type",
        "severity": "ERROR",
        "description": "A date value cannot be parsed as strict ISO YYYY-MM-DD.",
    },
    "TYPE_INVALID_DECIMAL": {
        "check": "type",
        "severity": "ERROR",
        "description": "An amount value cannot be parsed as a finite decimal number.",
    },
    "TYPE_INVALID_INTEGER": {
        "check": "type",
        "severity": "ERROR",
        "description": "A count value cannot be parsed as an integer.",
    },
    # -- domain -----------------------------------------------------------
    "CURRENCY_INVALID": {
        "check": "domain",
        "severity": "ERROR",
        "description": "The currency code is not in the configured ISO 4217 allow-list.",
    },
    "INSTRUMENT_INVALID": {
        "check": "domain",
        "severity": "ERROR",
        "description": "The instrument type is not in the configured allow-list.",
    },
    "STATUS_INVALID": {
        "check": "domain",
        "severity": "ERROR",
        "description": "The trade status is not in the configured allow-list.",
    },
    # -- threshold --------------------------------------------------------
    "DATE_OUT_OF_RANGE": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "A trade date falls outside the configured reporting window.",
    },
    "AMOUNT_NOT_POSITIVE": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "A notional amount is below the configured minimum (zero or negative by default).",
    },
    "NEGATIVE_TRADE_COUNT": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "A summary trade_count is negative.",
    },
    "AMOUNT_THRESHOLD_EXCEEDED": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "A notional amount exceeds the configured upper threshold.",
    },
    "NET_AMOUNT_THRESHOLD_EXCEEDED": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "The absolute net amount exceeds the configured upper threshold.",
    },
    "SUMMARY_TOTAL_NEGATIVE": {
        "check": "threshold",
        "severity": "ERROR",
        "description": "A summary total_notional is negative.",
    },
    "AMOUNT_PRECISION": {
        "check": "threshold",
        "severity": "WARNING",
        "description": "An amount carries more decimal places than the configured scale.",
    },
    # -- uniqueness -------------------------------------------------------
    "DUPLICATE_TRADE_ID": {
        "check": "uniqueness",
        "severity": "ERROR",
        "description": "A trade_id appears more than once in the ledger.",
    },
    "DUPLICATE_SUMMARY_KEY": {
        "check": "uniqueness",
        "severity": "ERROR",
        "description": "A (portfolio, currency) group appears more than once in the summary.",
    },
    # -- reconciliation ---------------------------------------------------
    "RECON_MISSING_IN_SUMMARY": {
        "check": "reconciliation",
        "severity": "ERROR",
        "description": "An eligible ledger group has no corresponding summary row.",
    },
    "RECON_MISSING_IN_LEDGER": {
        "check": "reconciliation",
        "severity": "ERROR",
        "description": "A summary row has no eligible ledger trades behind it.",
    },
    "RECON_COUNT_MISMATCH": {
        "check": "reconciliation",
        "severity": "ERROR",
        "description": "The ledger and summary trade counts differ for a group.",
    },
    "RECON_NOTIONAL_MISMATCH": {
        "check": "reconciliation",
        "severity": "ERROR",
        "description": "The ledger and summary total notional differ beyond tolerance.",
    },
    "RECON_NET_MISMATCH": {
        "check": "reconciliation",
        "severity": "ERROR",
        "description": "The ledger and summary total net amount differ beyond tolerance.",
    },
}


class InputError(Exception):
    """Raised when an input dataset cannot be read at all."""


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidationConfig:
    """Thresholds and allow-lists that drive validation."""

    date_from: date = date(2020, 1, 1)
    date_to: date = date(2030, 12, 31)
    min_notional: Decimal = Decimal("0.01")
    max_notional: Decimal = Decimal("10000000000")  # 10,000,000,000
    max_abs_net_amount: Decimal = Decimal("1000000000")  # 1,000,000,000
    allowed_currencies: frozenset[str] = frozenset(DEFAULT_ALLOWED_CURRENCIES)
    allowed_instruments: frozenset[str] = frozenset(DEFAULT_ALLOWED_INSTRUMENTS)
    allowed_statuses: frozenset[str] = frozenset(DEFAULT_ALLOWED_STATUSES)
    excluded_statuses: frozenset[str] = frozenset(DEFAULT_EXCLUDED_STATUSES)
    reconciliation_tolerance: Decimal = Decimal("0.01")
    max_decimal_places: int = 2

    def __post_init__(self) -> None:
        if self.date_from > self.date_to:
            raise ValueError("date_from must be on or before date_to")
        if self.min_notional > self.max_notional:
            raise ValueError("min_notional must not exceed max_notional")
        if self.max_abs_net_amount < 0:
            raise ValueError("max_abs_net_amount must not be negative")
        if self.reconciliation_tolerance < 0:
            raise ValueError("reconciliation_tolerance must not be negative")
        if self.max_decimal_places < 0:
            raise ValueError("max_decimal_places must not be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "date_from": self.date_from.isoformat(),
            "date_to": self.date_to.isoformat(),
            "min_notional": _dec_str(self.min_notional),
            "max_notional": _dec_str(self.max_notional),
            "max_abs_net_amount": _dec_str(self.max_abs_net_amount),
            "allowed_currencies": sorted(self.allowed_currencies),
            "allowed_instruments": sorted(self.allowed_instruments),
            "allowed_statuses": sorted(self.allowed_statuses),
            "excluded_statuses": sorted(self.excluded_statuses),
            "reconciliation_tolerance": _dec_str(self.reconciliation_tolerance),
            "max_decimal_places": self.max_decimal_places,
        }


# --------------------------------------------------------------------------
# Findings & results
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    """A single rule violation (or warning) detected in a dataset."""

    rule: str
    check: str
    severity: str
    dataset: str
    message: str
    row: Optional[int] = None
    field: Optional[str] = None
    value: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "rule": self.rule,
            "check": self.check,
            "dataset": self.dataset,
            "row": self.row,
            "field": self.field,
            "value": self.value,
            "message": self.message,
        }


def _finding(
    rule: str,
    dataset: str,
    message: str,
    *,
    row: Optional[int] = None,
    field: Optional[str] = None,
    value: Optional[str] = None,
) -> Finding:
    meta = RULE_CATALOG[rule]
    return Finding(
        rule=rule,
        check=meta["check"],
        severity=meta["severity"],
        dataset=dataset,
        message=message,
        row=row,
        field=field,
        value=value,
    )


@dataclass
class DatasetMeta:
    """Fingerprint and shape of one loaded input dataset."""

    dataset: str
    path: str
    format: str
    sha256: str
    size_bytes: int
    row_count: int
    columns: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.dataset,
            "path": self.path,
            "format": self.format,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "row_count": self.row_count,
            "columns": list(self.columns),
        }


@dataclass
class LoadedDataset:
    meta: DatasetMeta
    columns: list[str]
    rows: list[dict[str, Any]]


@dataclass
class NormalizedTrade:
    trade_id: str
    trade_date: date
    portfolio: str
    instrument_type: str
    currency: str
    notional_amount: Decimal
    net_amount: Decimal
    counterparty_id: str
    status: str


@dataclass
class NormalizedSummary:
    portfolio: str
    currency: str
    trade_count: int
    total_notional: Decimal
    total_net_amount: Decimal


@dataclass
class ReconciliationOutcome:
    status: str
    tolerance: str
    totals: dict[str, Any]
    groups: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "tolerance": self.tolerance,
            "totals": dict(self.totals),
            "groups": [dict(g) for g in self.groups],
        }


@dataclass
class ValidationResult:
    config: ValidationConfig
    datasets: list[DatasetMeta]
    findings: list[Finding]
    reconciliation: ReconciliationOutcome
    rows_evaluated: int

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARNING")

    @property
    def error_rows(self) -> dict[str, list[int]]:
        rows: dict[str, set[int]] = {"trades": set(), "summary": set()}
        for f in self.findings:
            if f.severity == "ERROR" and f.row is not None and f.dataset in rows:
                rows[f.dataset].add(f.row)
        return {k: sorted(v) for k, v in rows.items()}

    @property
    def status(self) -> str:
        if self.error_count:
            return "FAIL"
        if self.warning_count:
            return "PASS_WITH_WARNINGS"
        return "PASS"


# --------------------------------------------------------------------------
# Low-level helpers
# --------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _dec_str(value: Decimal) -> str:
    """Plain decimal string (never scientific notation)."""
    text = format(value, "f")
    return text


def _decimal_places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < 0:
        return -exponent
    return 0


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _clean_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip()
    return str(value)


def _as_text(value: Any) -> str:
    if value is None:
        return "<missing>"
    if isinstance(value, str):
        return value.strip()
    return str(value)


def _parse_date(value: Any) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_decimal(value: Any) -> Optional[Decimal]:
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        candidate = value
    elif isinstance(value, int):
        candidate = Decimal(value)
    elif isinstance(value, float):
        candidate = Decimal(str(value))
    elif isinstance(value, str):
        try:
            candidate = Decimal(value.strip())
        except InvalidOperation:
            return None
    else:
        return None
    if not candidate.is_finite():
        return None
    return candidate


def _parse_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        if value == value.to_integral_value() and value.is_finite():
            return int(value)
        return None
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return None
    if isinstance(value, str):
        text = value.strip()
        if re.match(r"^[+-]?\d+$", text):
            return int(text)
        return None
    return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    present = set(loaded.columns)

    for column in TRADE_REQUIRED_COLUMNS:
        if column not in present:
            findings.append(
                _finding(
                    "SCHEMA_MISSING_COLUMN",
                    "trades",
                    f"Required column '{column}' is missing from the trades dataset header.",
                    field=column,
                )
            )
    if loaded.meta.row_count == 0:
        findings.append(
            _finding(
                "SCHEMA_EMPTY_DATASET",
                "trades",
                "The trades dataset contains a header but no data rows.",
            )
        )

    eligible: list[tuple[int, NormalizedTrade]] = []
    error_rows: set[int] = set()
    seen_ids: dict[str, int] = {}

    allowed_currencies = ", ".join(sorted(config.allowed_currencies))
    allowed_instruments = ", ".join(sorted(config.allowed_instruments))
    allowed_statuses = ", ".join(sorted(config.allowed_statuses))

    for idx, row in enumerate(loaded.rows, start=1):
        row_error = False

        def err(
            rule: str,
            field_name: str,
            message: str,
            value: Optional[str] = None,
        ) -> None:
            nonlocal row_error
            row_error = True
            findings.append(
                _finding(rule, "trades", message, row=idx, field=field_name, value=value)
            )

        values: dict[str, Any] = {}

        # 1) required fields
        for column in TRADE_REQUIRED_COLUMNS:
            if column not in present:
                continue
            raw_value = row.get(column)
            if _is_blank(raw_value):
                err(
                    "SCHEMA_REQUIRED_FIELD",
                    column,
                    f"Required field '{column}' is blank or missing.",
                    value=_as_text(raw_value),
                )
            else:
                values[column] = row.get(column)

        # 2) trade_id + uniqueness
        trade_id: Optional[str] = None
        if "trade_id" in values:
            trade_id = _clean_str(values["trade_id"])
            if trade_id is not None:
                if trade_id in seen_ids:
                    err(
                        "DUPLICATE_TRADE_ID",
                        "trade_id",
                        f"Duplicate trade_id '{trade_id}' "
                        f"(first seen at row {seen_ids[trade_id]}).",
                        value=trade_id,
                    )
                else:
                    seen_ids[trade_id] = idx

        # 3) trade_date
        trade_date: Optional[date] = None
        if "trade_date" in values:
            raw_date = values["trade_date"]
            trade_date = _parse_date(raw_date)
            if trade_date is None:
                err(
                    "TYPE_INVALID_DATE",
                    "trade_date",
                    f"Invalid date '{_as_text(raw_date)}'; expected ISO format YYYY-MM-DD.",
                    value=_as_text(raw_date),
                )
            elif trade_date < config.date_from or trade_date > config.date_to:
                err(
                    "DATE_OUT_OF_RANGE",
                    "trade_date",
                    f"trade_date {trade_date.isoformat()} is outside the allowed "
                    f"window {config.date_from.isoformat()} to {config.date_to.isoformat()}.",
                    value=trade_date.isoformat(),
                )

        # 4) currency / instrument / status domain codes
        currency: Optional[str] = None
        if "currency" in values:
            currency = _clean_str(values["currency"]) or ""
            if currency not in config.allowed_currencies:
                err(
                    "CURRENCY_INVALID",
                    "currency",
                    f"Currency code '{currency}' is not in the allowed list: {allowed_currencies}.",
                    value=currency,
                )

        instrument_type: Optional[str] = None
        if "instrument_type" in values:
            instrument_type = _clean_str(values["instrument_type"]) or ""
            if instrument_type not in config.allowed_instruments:
                err(
                    "INSTRUMENT_INVALID",
                    "instrument_type",
                    f"Instrument type '{instrument_type}' is not in the allowed list: "
                    f"{allowed_instruments}.",
                    value=instrument_type,
                )

        status: Optional[str] = None
        if "status" in values:
            status = _clean_str(values["status"]) or ""
            if status not in config.allowed_statuses:
                err(
                    "STATUS_INVALID",
                    "status",
                    f"Status '{status}' is not in the allowed list: {allowed_statuses}.",
                    value=status,
                )

        # 5) notional_amount thresholds
        notional: Optional[Decimal] = None
        if "notional_amount" in values:
            raw_notional = values["notional_amount"]
            notional = _parse_decimal(raw_notional)
            if notional is None:
                err(
                    "TYPE_INVALID_DECIMAL",
                    "notional_amount",
                    f"Invalid decimal value '{_as_text(raw_notional)}' for notional_amount.",
                    value=_as_text(raw_notional),
                )
            else:
                if notional < config.min_notional:
                    err(
                        "AMOUNT_NOT_POSITIVE",
                        "notional_amount",
                        f"notional_amount {_dec_str(notional)} is below the minimum "
                        f"allowed value {_dec_str(config.min_notional)}.",
                        value=_dec_str(notional),
                    )
                elif notional > config.max_notional:
                    err(
                        "AMOUNT_THRESHOLD_EXCEEDED",
                        "notional_amount",
                        f"notional_amount {_dec_str(notional)} exceeds the configured "
                        f"threshold {_dec_str(config.max_notional)}.",
                        value=_dec_str(notional),
                    )
                if _decimal_places(notional) > config.max_decimal_places:
                    findings.append(
                        _finding(
                            "AMOUNT_PRECISION",
                            "trades",
                            f"notional_amount {_dec_str(notional)} has more than "
                            f"{config.max_decimal_places} decimal places.",
                            row=idx,
                            field="notional_amount",
                            value=_dec_str(notional),
                        )
                    )

        # 6) net_amount thresholds
        net_amount: Optional[Decimal] = None
        if "net_amount" in values:
            raw_net = values["net_amount"]
            net_amount = _parse_decimal(raw_net)
            if net_amount is None:
                err(
                    "TYPE_INVALID_DECIMAL",
                    "net_amount",
                    f"Invalid decimal value '{_as_text(raw_net)}' for net_amount.",
                    value=_as_text(raw_net),
                )
            else:
                if abs(net_amount) > config.max_abs_net_amount:
                    err(
                        "NET_AMOUNT_THRESHOLD_EXCEEDED",
                        "net_amount",
                        f"Absolute net_amount {_dec_str(abs(net_amount))} exceeds the "
                        f"configured threshold {_dec_str(config.max_abs_net_amount)}.",
                        value=_dec_str(net_amount),
                    )
                if _decimal_places(net_amount) > config.max_decimal_places:
                    findings.append(
                        _finding(
                            "AMOUNT_PRECISION",
                            "trades",
                            f"net_amount {_dec_str(net_amount)} has more than "
                            f"{config.max_decimal_places} decimal places.",
                            row=idx,
                            field="net_amount",
                            value=_dec_str(net_amount),
                        )
                    )

        if row_error:
            error_rows.add(idx)
            continue

        portfolio = _clean_str(values.get("portfolio")) or ""
        counterparty_id = _clean_str(values.get("counterparty_id")) or ""
        record = NormalizedTrade(
            trade_id=trade_id or "",
            trade_date=trade_date or config.date_from,
            portfolio=portfolio,
            instrument_type=instrument_type or "",
            currency=currency or "",
            notional_amount=notional if notional is not None else Decimal("0"),
            net_amount=net_amount if net_amount is not None else Decimal("0"),
            counterparty_id=counterparty_id,
            status=status or "",
        )
        eligible.append((idx, record))

    return findings, eligible, error_rows


# --------------------------------------------------------------------------
# Summary validation
# --------------------------------------------------------------------------


def validate_summary(
    loaded: LoadedDataset, config: ValidationConfig
) -> tuple[list[Finding], list[tuple[int, NormalizedSummary]], set[int]]:
    """Validate the aggregated summary dataset."""

    findings: list[Finding] = []
    present = set(loaded.columns)

    for column in SUMMARY_REQUIRED_COLUMNS:
        if column not in present:
            findings.append(
                _finding(
                    "SCHEMA_MISSING_COLUMN",
                    "summary",
                    f"Required column '{column}' is missing from the summary dataset header.",
                    field=column,
                )
            )
    if loaded.meta.row_count == 0:
        findings.append(
            _finding(
                "SCHEMA_EMPTY_DATASET",
                "summary",
                "The summary dataset contains a header but no data rows.",
            )
        )

    eligible: list[tuple[int, NormalizedSummary]] = []
    error_rows: set[int] = set()
    seen_keys: dict[tuple[str, str], int] = {}

    allowed_currencies = ", ".join(sorted(config.allowed_currencies))

    for idx, row in enumerate(loaded.rows, start=1):
        row_error = False

        def err(
            rule: str,
            field_name: str,
            message: str,
            value: Optional[str] = None,
        ) -> None:
            nonlocal row_error
            row_error = True
            findings.append(
                _finding(rule, "summary", message, row=idx, field=field_name, value=value)
            )

        values: dict[str, Any] = {}
        for column in SUMMARY_REQUIRED_COLUMNS:
            if column not in present:
                continue
            raw_value = row.get(column)
            if _is_blank(raw_value):
                err(
                    "SCHEMA_REQUIRED_FIELD",
                    column,
                    f"Required field '{column}' is blank or missing.",
                    value=_as_text(raw_value),
                )
            else:
                values[column] = raw_value

        portfolio = _clean_str(values.get("portfolio")) if "portfolio" in values else None
        currency = _clean_str(values.get("currency")) if "currency" in values else None

        if currency is not None and currency not in config.allowed_currencies:
            err(
                "CURRENCY_INVALID",
                "currency",
                f"Currency code '{currency}' is not in the allowed list: {allowed_currencies}.",
                value=currency,
            )

        trade_count: Optional[int] = None
        if "trade_count" in values:
            trade_count = _parse_int(values["trade_count"])
            if trade_count is None:
                err(
                    "TYPE_INVALID_INTEGER",
                    "trade_count",
                    f"Invalid integer value '{_as_text(values['trade_count'])}' for trade_count.",
                    value=_as_text(values["trade_count"]),
                )
            elif trade_count < 0:
                err(
                    "NEGATIVE_TRADE_COUNT",
                    "trade_count",
                    f"trade_count {trade_count} must not be negative.",
                    value=str(trade_count),
                )

        total_notional: Optional[Decimal] = None
        if "total_notional" in values:
            total_notional = _parse_decimal(values["total_notional"])
            if total_notional is None:
                err(
                    "TYPE_INVALID_DECIMAL",
                    "total_notional",
                    f"Invalid decimal value '{_as_text(values['total_notional'])}' for total_notional.",
                    value=_as_text(values["total_notional"]),
                )
            elif total_notional < 0:
                err(
                    "SUMMARY_TOTAL_NEGATIVE",
                    "total_notional",
                    f"total_notional {_dec_str(total_notional)} must not be negative.",
                    value=_dec_str(total_notional),
                )
            elif _decimal_places(total_notional) > config.max_decimal_places:
                findings.append(
                    _finding(
                        "AMOUNT_PRECISION",
                        "summary",
                        f"total_notional {_dec_str(total_notional)} has more than "
                        f"{config.max_decimal_places} decimal places.",
                        row=idx,
                        field="total_notional",
                        value=_dec_str(total_notional),
                    )
                )

        total_net: Optional[Decimal] = None
        if "total_net_amount" in values:
            total_net = _parse_decimal(values["total_net_amount"])
            if total_net is None:
                err(
                    "TYPE_INVALID_DECIMAL",
                    "total_net_amount",
                    f"Invalid decimal value '{_as_text(values['total_net_amount'])}' for total_net_amount.",
                    value=_as_text(values["total_net_amount"]),
                )
            elif _decimal_places(total_net) > config.max_decimal_places:
                findings.append(
                    _finding(
                        "AMOUNT_PRECISION",
                        "summary",
                        f"total_net_amount {_dec_str(total_net)} has more than "
                        f"{config.max_decimal_places} decimal places.",
                        row=idx,
                        field="total_net_amount",
                        value=_dec_str(total_net),
                    )
                )

        # duplicate (portfolio, currency) key - only check complete keys
        if portfolio is not None and currency is not None and not row_error:
            key = (portfolio, currency)
            if key in seen_keys:
                err(
                    "DUPLICATE_SUMMARY_KEY",
                    "portfolio,currency",
                    f"Duplicate summary group portfolio='{portfolio}', currency='{currency}' "
                    f"(first seen at row {seen_keys[key]}).",
                    value=f"{portfolio}/{currency}",
                )
            else:
                seen_keys[key] = idx
        elif portfolio is not None and currency is not None and row_error:
            # still record first appearance for a stable duplicate message
            seen_keys.setdefault((portfolio, currency), idx)

        if row_error:
            error_rows.add(idx)
            continue

        record = NormalizedSummary(
            portfolio=portfolio or "",
            currency=currency or "",
            trade_count=trade_count if trade_count is not None else 0,
            total_notional=total_notional if total_notional is not None else Decimal("0"),
            total_net_amount=total_net if total_net is not None else Decimal("0"),
        )
        eligible.append((idx, record))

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
    """Aggregate eligible ledger trades and reconcile against the summary."""

    findings: list[Finding] = []
    tolerance = config.reconciliation_tolerance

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

    for key in sorted(set(ledger) | set(reported)):
        portfolio, currency = key
        has_ledger = key in ledger
        has_summary = key in reported

        l_count = ledger[key]["count"] if has_ledger else 0
        l_notional = ledger[key]["notional"] if has_ledger else Decimal("0")
        l_net = ledger[key]["net"] if has_ledger else Decimal("0")

        if has_summary:
            s = reported[key]
            s_count: Optional[int] = s.trade_count
            s_notional: Optional[Decimal] = s.total_notional
            s_net: Optional[Decimal] = s.total_net_amount
            count_diff: Optional[int] = l_count - s.trade_count
            notional_diff: Optional[Decimal] = l_notional - s.total_notional
            net_diff: Optional[Decimal] = l_net - s.total_net_amount
        else:
            s_count = s_notional = s_net = None
            count_diff = notional_diff = net_diff = None

        line_status = "MATCHED"
        if not has_summary:
            line_status = "MISSING_IN_SUMMARY"
            findings.append(
                _finding(
                    "RECON_MISSING_IN_SUMMARY",
                    "reconciliation",
                    f"Ledger group portfolio='{portfolio}', currency='{currency}' "
                    f"({l_count} trade(s), total notional {_dec_str(l_notional)}) "
                    f"has no corresponding row in the summary.",
                    field="portfolio,currency",
                    value=f"{portfolio}/{currency}",
                )
            )
        elif not has_ledger:
            line_status = "MISSING_IN_LEDGER"
            findings.append(
                _finding(
                    "RECON_MISSING_IN_LEDGER",
                    "reconciliation",
                    f"Summary row portfolio='{portfolio}', currency='{currency}' "
                    f"(row {summary_row_by_key[key]}: {s_count} trade(s), total notional "
                    f"{_dec_str(s_notional)}) has no eligible trades in the ledger.",
                    field="portfolio,currency",
                    value=f"{portfolio}/{currency}",
                )
            )
        else:
            assert count_diff is not None and notional_diff is not None and net_diff is not None
            group_failed = False
            if count_diff != 0:
                group_failed = True
                findings.append(
                    _finding(
                        "RECON_COUNT_MISMATCH",
                        "reconciliation",
                        f"portfolio='{portfolio}', currency='{currency}': ledger count "
                        f"{l_count} != summary trade_count {s_count} (difference {count_diff}).",
                        field="trade_count",
                        value=f"{portfolio}/{currency}",
                    )
                )
            if abs(notional_diff) > tolerance:
                group_failed = True
                findings.append(
                    _finding(
                        "RECON_NOTIONAL_MISMATCH",
                        "reconciliation",
                        f"portfolio='{portfolio}', currency='{currency}': ledger total "
                        f"notional {_dec_str(l_notional)} vs summary {_dec_str(s_notional)} "
                        f"(difference {_dec_str(notional_diff)}, tolerance {_dec_str(tolerance)}).",
                        field="total_notional",
                        value=f"{portfolio}/{currency}",
                    )
                )
            if abs(net_diff) > tolerance:
                group_failed = True
                findings.append(
                    _finding(
                        "RECON_NET_MISMATCH",
                        "reconciliation",
                        f"portfolio='{portfolio}', currency='{currency}': ledger total "
                        f"net amount {_dec_str(l_net)} vs summary {_dec_str(s_net)} "
                        f"(difference {_dec_str(net_diff)}, tolerance {_dec_str(tolerance)}).",
                        field="total_net_amount",
                        value=f"{portfolio}/{currency}",
                    )
                )
            if group_failed:
                line_status = "MISMATCH"
            else:
                matched += 1

        groups.append(
            {
                "portfolio": portfolio,
                "currency": currency,
                "ledger_trade_count": l_count,
                "summary_trade_count": s_count,
                "count_diff": count_diff,
                "ledger_total_notional": _dec_str(l_notional),
                "summary_total_notional": _dec_str(s_notional) if s_notional is not None else None,
                "notional_diff": _dec_str(notional_diff) if notional_diff is not None else None,
                "ledger_total_net_amount": _dec_str(l_net),
                "summary_total_net_amount": _dec_str(s_net) if s_net is not None else None,
                "net_diff": _dec_str(net_diff) if net_diff is not None else None,
                "status": line_status,
            }
        )

    ledger_count = sum(b["count"] for b in ledger.values())
    ledger_notional = sum((b["notional"] for b in ledger.values()), Decimal("0"))
    ledger_net = sum((b["net"] for b in ledger.values()), Decimal("0"))
    summary_count = sum(s.trade_count for s in reported.values())
    summary_notional = sum((s.total_notional for s in reported.values()), Decimal("0"))
    summary_net = sum((s.total_net_amount for s in reported.values()), Decimal("0"))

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

    trade_findings, trade_rows, trade_error_rows = validate_trades(trades_loaded, config)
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
