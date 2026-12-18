"""Core data models, configuration and exact-decimal policy for regcheck.

Decimal precision policy
------------------------
All monetary values (``notional_amount``, ``net_amount``, ``total_notional``,
``total_net_amount``), thresholds (``min_notional``, ``max_notional``,
``max_abs_net_amount``, ``reconciliation_tolerance``) and reconciliation sums
are represented as :class:`decimal.Decimal`; binary floating point (``float``)
is never used for monetary arithmetic.

* **Parsing.** CSV/JSON text is parsed directly with ``Decimal`` (the JSON
  loader uses ``parse_float=Decimal``), so the decimal value in the file is
  reproduced exactly. A Python ``float`` is accepted only for programmatic
  callers and is converted through its shortest decimal string form
  (``Decimal(str(value))``).
* **Arithmetic context.** Every validation/reconciliation run executes inside
  :data:`DECIMAL_CONTEXT` (``prec=50``, ``rounding=ROUND_HALF_UP``). The
  context precision is orders of magnitude larger than the 2-decimal scale of
  the input contracts, so additions of realistic notional amounts are exact;
  no intermediate rounding can leak into a tie-out.
* **No rounding during checks.** Validation compares exact decimals
  (``<``, ``>``, ``abs(a - b) > tolerance``); nothing is quantized or rounded
  before comparison. ``ROUND_HALF_UP`` is declared as the policy for any
  future explicit quantization (see :func:`quantize_decimal`).
* **Output.** Decimal values are serialized as plain base-10 strings via
  ``format(value, "f")`` (never scientific notation) so reports remain
  byte-for-byte reproducible.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import (
    ROUND_HALF_UP,
    Context,
    Decimal,
    InvalidOperation,
    localcontext,
)
from typing import Any, Mapping, Optional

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
# Exact decimal policy
# --------------------------------------------------------------------------

DECIMAL_PRECISION: int = 50
DECIMAL_ROUNDING: str = ROUND_HALF_UP
DECIMAL_CONTEXT: Context = Context(prec=DECIMAL_PRECISION, rounding=DECIMAL_ROUNDING)


def decimal_working_context() -> Context:
    """Return a fresh copy of the working decimal context.

    Used as ``with localcontext(decimal_working_context()):`` so that a
    validation run never mutates (or depends on) the caller's global context.
    """

    return DECIMAL_CONTEXT.copy()


def quantize_decimal(value: Decimal, places: int) -> Decimal:
    """Explicitly round ``value`` to ``places`` decimal places (ROUND_HALF_UP).

    Validation and reconciliation never round; this helper exists for
    callers that need a defined, documented rounding step (for example to
    print a derived figure) and keeps the rounding mode in one place.
    """

    if places < 0:
        raise ValueError("places must not be negative")
    quantum = Decimal(1).scaleb(-places)
    with localcontext(decimal_working_context()) as ctx:
        ctx.rounding = ROUND_HALF_UP
        return value.quantize(quantum, rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class InputError(Exception):
    """Raised when an input dataset or report cannot be read at all."""


class ConfigError(ValueError):
    """Raised when a configuration profile is malformed or inconsistent."""


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

_CONFIG_FIELDS: tuple[str, ...] = (
    "date_from",
    "date_to",
    "min_notional",
    "max_notional",
    "max_abs_net_amount",
    "allowed_currencies",
    "allowed_instruments",
    "allowed_statuses",
    "excluded_statuses",
    "reconciliation_tolerance",
    "max_decimal_places",
)


def _config_date(data: Mapping[str, Any], key: str) -> date:
    raw = data[key]
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        parsed = _parse_date(raw)
        if parsed is not None:
            return parsed
    raise ConfigError(f"{key} must be an ISO date (YYYY-MM-DD), got {raw!r}")


def _config_decimal(data: Mapping[str, Any], key: str) -> Decimal:
    raw = data[key]
    if isinstance(raw, bool):
        raise ConfigError(f"{key} must be a decimal string or number")
    if isinstance(raw, Decimal):
        value = raw
    elif isinstance(raw, int):
        value = Decimal(raw)
    elif isinstance(raw, float):
        value = Decimal(str(raw))
    elif isinstance(raw, str):
        try:
            value = Decimal(raw.strip())
        except InvalidOperation:
            raise ConfigError(f"{key} must be a decimal number, got {raw!r}") from None
    else:
        raise ConfigError(f"{key} must be a decimal string or number")
    if not value.is_finite():
        raise ConfigError(f"{key} must be a finite decimal number")
    return value


def _config_codes(
    data: Mapping[str, Any], key: str, *, allow_empty: bool
) -> frozenset[str]:
    raw = data[key]
    if isinstance(raw, (str, bytes)) or not isinstance(
        raw, (list, tuple, set, frozenset)
    ):
        raise ConfigError(f"{key} must be a list of strings")
    items: set[str] = set()
    for item in raw:
        if not isinstance(item, str) or item.strip() == "":
            raise ConfigError(f"{key} entries must be non-empty strings")
        items.add(item.strip())
    if not items and not allow_empty:
        raise ConfigError(f"{key} must not be empty")
    return frozenset(items)


def _config_positive_int(data: Mapping[str, Any], key: str) -> int:
    raw = data[key]
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ConfigError(f"{key} must be a non-negative integer, got {raw!r}")
    return raw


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

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ValidationConfig":
        """Build a configuration from a partial JSON-style mapping.

        Keys are the same flat names reported in ``parameters``. Missing keys
        fall back to the default values, so an empty object ``{}`` yields the
        exact default configuration.
        """

        if not isinstance(data, Mapping):
            raise ConfigError("configuration must be a JSON object")
        unknown = sorted(set(data) - set(_CONFIG_FIELDS))
        if unknown:
            raise ConfigError(
                "unknown configuration key(s): " + ", ".join(str(k) for k in unknown)
            )
        kwargs: dict[str, Any] = {}
        if "date_from" in data:
            kwargs["date_from"] = _config_date(data, "date_from")
        if "date_to" in data:
            kwargs["date_to"] = _config_date(data, "date_to")
        if "min_notional" in data:
            kwargs["min_notional"] = _config_decimal(data, "min_notional")
        if "max_notional" in data:
            kwargs["max_notional"] = _config_decimal(data, "max_notional")
        if "max_abs_net_amount" in data:
            kwargs["max_abs_net_amount"] = _config_decimal(data, "max_abs_net_amount")
        if "reconciliation_tolerance" in data:
            kwargs["reconciliation_tolerance"] = _config_decimal(
                data, "reconciliation_tolerance"
            )
        if "allowed_currencies" in data:
            kwargs["allowed_currencies"] = _config_codes(
                data, "allowed_currencies", allow_empty=False
            )
        if "allowed_instruments" in data:
            kwargs["allowed_instruments"] = _config_codes(
                data, "allowed_instruments", allow_empty=False
            )
        if "allowed_statuses" in data:
            kwargs["allowed_statuses"] = _config_codes(
                data, "allowed_statuses", allow_empty=False
            )
        if "excluded_statuses" in data:
            kwargs["excluded_statuses"] = _config_codes(
                data, "excluded_statuses", allow_empty=True
            )
        if "max_decimal_places" in data:
            kwargs["max_decimal_places"] = _config_positive_int(
                data, "max_decimal_places"
            )
        try:
            return cls(**kwargs)
        except ValueError as exc:
            if isinstance(exc, ConfigError):
                raise
            raise ConfigError(str(exc)) from exc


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
# Low-level parsing helpers
# --------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _dec_str(value: Decimal) -> str:
    """Plain decimal string (never scientific notation)."""

    return format(value, "f")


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
