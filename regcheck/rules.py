"""Declarative validation rule registry for regcheck.

Every check is expressed as a stateless rule object that implements the
:class:`Rule` (or :class:`ReconciliationRule`) protocol: it declares the
catalog rule ids it can emit and evaluates a typed context object. The
orchestrator in :mod:`regcheck.validator` only loads data, builds contexts,
and iterates the registries below; it contains no per-rule conditionals.

The rule catalog (:data:`RULE_DEFINITIONS` / :data:`RULE_CATALOG`) stays the
single source of truth for rule ids, check groups, severities and
descriptions used by the validator and the audit report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Mapping, Optional, Protocol, Union, runtime_checkable

from .models import (
    SUMMARY_REQUIRED_COLUMNS,
    TRADE_REQUIRED_COLUMNS,
    Finding,
    LoadedDataset,
    NormalizedSummary,
    ValidationConfig,
    _as_text,
    _clean_str,
    _dec_str,
    _decimal_places,
    _is_blank,
    _parse_date,
    _parse_decimal,
    _parse_int,
)

Severity = Literal["ERROR", "WARNING"]
Scope = Literal["dataset", "trades", "summary", "shared", "reconciliation"]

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


@dataclass(frozen=True)
class RuleDefinition:
    """Declarative metadata for one rule id."""

    rule_id: str
    check: str
    severity: Severity
    description: str
    scope: Scope


RULE_DEFINITIONS: tuple[RuleDefinition, ...] = (
    # -- schema -----------------------------------------------------------
    RuleDefinition(
        "SCHEMA_MISSING_COLUMN",
        "schema",
        "ERROR",
        "A required column is missing from the dataset header.",
        "dataset",
    ),
    RuleDefinition(
        "SCHEMA_EMPTY_DATASET",
        "schema",
        "ERROR",
        "The dataset has a header but contains no data rows.",
        "dataset",
    ),
    RuleDefinition(
        "SCHEMA_REQUIRED_FIELD",
        "schema",
        "ERROR",
        "A required field is blank or missing on a row.",
        "shared",
    ),
    # -- type -------------------------------------------------------------
    RuleDefinition(
        "TYPE_INVALID_DATE",
        "type",
        "ERROR",
        "A date value cannot be parsed as strict ISO YYYY-MM-DD.",
        "trades",
    ),
    RuleDefinition(
        "TYPE_INVALID_DECIMAL",
        "type",
        "ERROR",
        "An amount value cannot be parsed as a finite decimal number.",
        "shared",
    ),
    RuleDefinition(
        "TYPE_INVALID_INTEGER",
        "type",
        "ERROR",
        "A count value cannot be parsed as an integer.",
        "summary",
    ),
    # -- domain -----------------------------------------------------------
    RuleDefinition(
        "CURRENCY_INVALID",
        "domain",
        "ERROR",
        "The currency code is not in the configured ISO 4217 allow-list.",
        "shared",
    ),
    RuleDefinition(
        "INSTRUMENT_INVALID",
        "domain",
        "ERROR",
        "The instrument type is not in the configured allow-list.",
        "trades",
    ),
    RuleDefinition(
        "STATUS_INVALID",
        "domain",
        "ERROR",
        "The trade status is not in the configured allow-list.",
        "trades",
    ),
    # -- threshold --------------------------------------------------------
    RuleDefinition(
        "DATE_OUT_OF_RANGE",
        "threshold",
        "ERROR",
        "A trade date falls outside the configured reporting window.",
        "trades",
    ),
    RuleDefinition(
        "AMOUNT_NOT_POSITIVE",
        "threshold",
        "ERROR",
        "A notional amount is below the configured minimum (zero or negative by default).",
        "trades",
    ),
    RuleDefinition(
        "NEGATIVE_TRADE_COUNT",
        "threshold",
        "ERROR",
        "A summary trade_count is negative.",
        "summary",
    ),
    RuleDefinition(
        "AMOUNT_THRESHOLD_EXCEEDED",
        "threshold",
        "ERROR",
        "A notional amount exceeds the configured upper threshold.",
        "trades",
    ),
    RuleDefinition(
        "NET_AMOUNT_THRESHOLD_EXCEEDED",
        "threshold",
        "ERROR",
        "The absolute net amount exceeds the configured upper threshold.",
        "trades",
    ),
    RuleDefinition(
        "SUMMARY_TOTAL_NEGATIVE",
        "threshold",
        "ERROR",
        "A summary total_notional is negative.",
        "summary",
    ),
    RuleDefinition(
        "AMOUNT_PRECISION",
        "threshold",
        "WARNING",
        "An amount carries more decimal places than the configured scale.",
        "shared",
    ),
    # -- uniqueness -------------------------------------------------------
    RuleDefinition(
        "DUPLICATE_TRADE_ID",
        "uniqueness",
        "ERROR",
        "A trade_id appears more than once in the ledger.",
        "trades",
    ),
    RuleDefinition(
        "DUPLICATE_SUMMARY_KEY",
        "uniqueness",
        "ERROR",
        "A (portfolio, currency) group appears more than once in the summary.",
        "summary",
    ),
    # -- reconciliation ---------------------------------------------------
    RuleDefinition(
        "RECON_MISSING_IN_SUMMARY",
        "reconciliation",
        "ERROR",
        "An eligible ledger group has no corresponding summary row.",
        "reconciliation",
    ),
    RuleDefinition(
        "RECON_MISSING_IN_LEDGER",
        "reconciliation",
        "ERROR",
        "A summary row has no eligible ledger trades behind it.",
        "reconciliation",
    ),
    RuleDefinition(
        "RECON_COUNT_MISMATCH",
        "reconciliation",
        "ERROR",
        "The ledger and summary trade counts differ for a group.",
        "reconciliation",
    ),
    RuleDefinition(
        "RECON_NOTIONAL_MISMATCH",
        "reconciliation",
        "ERROR",
        "The ledger and summary total notional differ beyond tolerance.",
        "reconciliation",
    ),
    RuleDefinition(
        "RECON_NET_MISMATCH",
        "reconciliation",
        "ERROR",
        "The ledger and summary total net amount differ beyond tolerance.",
        "reconciliation",
    ),
)

RULE_REGISTRY: dict[str, RuleDefinition] = {
    definition.rule_id: definition for definition in RULE_DEFINITIONS
}

# Backwards-compatible dict view used by the report and documentation.
RULE_CATALOG: dict[str, dict[str, str]] = {
    definition.rule_id: {
        "check": definition.check,
        "severity": definition.severity,
        "description": definition.description,
    }
    for definition in RULE_DEFINITIONS
}


def make_finding(
    rule: str,
    dataset: str,
    message: str,
    *,
    row: Optional[int] = None,
    field: Optional[str] = None,
    value: Optional[str] = None,
) -> Finding:
    """Create a :class:`Finding` populated from the rule catalog."""

    definition = RULE_REGISTRY[rule]
    return Finding(
        rule=rule,
        check=definition.check,
        severity=definition.severity,
        dataset=dataset,
        message=message,
        row=row,
        field=field,
        value=value,
    )


# --------------------------------------------------------------------------
# Rule evaluation contexts
# --------------------------------------------------------------------------


@dataclass
class DatasetContext:
    """Context handed to dataset-level rules (schema checks)."""

    dataset: str
    loaded: LoadedDataset
    config: ValidationConfig


@dataclass
class SharedState:
    """Mutable cross-row state shared by uniqueness rules within one dataset."""

    seen_trade_ids: dict[str, int] = field(default_factory=dict)
    seen_summary_keys: dict[tuple[str, str], int] = field(default_factory=dict)


@dataclass
class RowContext:
    """Context handed to row-level rules for one record."""

    dataset: str
    row_number: int
    raw: Mapping[str, Any]
    columns: frozenset[str]
    config: ValidationConfig
    shared: SharedState
    values: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)

    def emit(
        self,
        rule_id: str,
        field_name: str,
        message: str,
        value: Optional[str] = None,
    ) -> None:
        self.findings.append(
            make_finding(
                rule_id,
                self.dataset,
                message,
                row=self.row_number,
                field=field_name,
                value=value,
            )
        )

    @property
    def has_error(self) -> bool:
        return any(finding.severity == "ERROR" for finding in self.findings)


@dataclass(frozen=True)
class GroupReconciliationContext:
    """Context handed to the reconciliation rule for one (portfolio, currency) group."""

    portfolio: str
    currency: str
    has_ledger: bool
    ledger_count: int
    ledger_notional: Decimal
    ledger_net: Decimal
    summary: Optional[NormalizedSummary]
    summary_row: Optional[int]
    tolerance: Decimal


@dataclass(frozen=True)
class GroupReconciliationResult:
    """Outcome of reconciling one group: status, findings and computed diffs."""

    status: str
    findings: tuple[Finding, ...]
    count_diff: Optional[int] = None
    notional_diff: Optional[Decimal] = None
    net_diff: Optional[Decimal] = None


# --------------------------------------------------------------------------
# Rule protocols
# --------------------------------------------------------------------------


@runtime_checkable
class Rule(Protocol):
    """A declarative dataset- or row-level validation rule."""

    rule_ids: tuple[str, ...]

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        """Return the findings produced for ``context``."""
        ...


@runtime_checkable
class ReconciliationRule(Protocol):
    """A declarative rule that reconciles one group against the summary."""

    rule_ids: tuple[str, ...]

    def evaluate_group(
        self, context: GroupReconciliationContext
    ) -> GroupReconciliationResult:
        """Return the status, findings and diffs for one group."""
        ...


# --------------------------------------------------------------------------
# Dataset-level rules
# --------------------------------------------------------------------------


class RequiredColumnsRule:
    """SCHEMA_MISSING_COLUMN: every contract column exists in the header."""

    rule_ids: tuple[str, ...] = ("SCHEMA_MISSING_COLUMN",)

    def __init__(self, required_columns: tuple[str, ...]) -> None:
        self.required_columns = required_columns

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, DatasetContext):
            raise TypeError("RequiredColumnsRule expects a DatasetContext")
        present = set(context.loaded.columns)
        return [
            make_finding(
                "SCHEMA_MISSING_COLUMN",
                context.dataset,
                f"Required column '{column}' is missing from the "
                f"{context.dataset} dataset header.",
                field=column,
            )
            for column in self.required_columns
            if column not in present
        ]


class NonEmptyDatasetRule:
    """SCHEMA_EMPTY_DATASET: the dataset has at least one data row."""

    rule_ids: tuple[str, ...] = ("SCHEMA_EMPTY_DATASET",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, DatasetContext):
            raise TypeError("NonEmptyDatasetRule expects a DatasetContext")
        if context.loaded.meta.row_count == 0:
            return [
                make_finding(
                    "SCHEMA_EMPTY_DATASET",
                    context.dataset,
                    f"The {context.dataset} dataset contains a header but no data rows.",
                )
            ]
        return []


# --------------------------------------------------------------------------
# Row-level rules (shared and dataset-specific)
# --------------------------------------------------------------------------


class RequiredFieldsRule:
    """SCHEMA_REQUIRED_FIELD: required fields are present and non-blank.

    Runs first for a row and populates ``context.values`` with the non-blank
    required values that downstream rules operate on.
    """

    rule_ids: tuple[str, ...] = ("SCHEMA_REQUIRED_FIELD",)

    def __init__(self, required_columns: tuple[str, ...]) -> None:
        self.required_columns = required_columns

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("RequiredFieldsRule expects a RowContext")
        findings: list[Finding] = []
        for column in self.required_columns:
            if column not in context.columns:
                continue
            raw_value = context.raw.get(column)
            if _is_blank(raw_value):
                findings.append(
                    make_finding(
                        "SCHEMA_REQUIRED_FIELD",
                        context.dataset,
                        f"Required field '{column}' is blank or missing.",
                        row=context.row_number,
                        field=column,
                        value=_as_text(raw_value),
                    )
                )
            else:
                context.values[column] = raw_value
        return findings


class TradeIdUniquenessRule:
    """DUPLICATE_TRADE_ID: trade_id appears at most once in the ledger."""

    rule_ids: tuple[str, ...] = ("DUPLICATE_TRADE_ID",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("TradeIdUniquenessRule expects a RowContext")
        if "trade_id" not in context.values:
            return []
        trade_id = _clean_str(context.values["trade_id"])
        if trade_id is None:
            return []
        seen = context.shared.seen_trade_ids
        if trade_id in seen:
            return [
                make_finding(
                    "DUPLICATE_TRADE_ID",
                    context.dataset,
                    f"Duplicate trade_id '{trade_id}' "
                    f"(first seen at row {seen[trade_id]}).",
                    row=context.row_number,
                    field="trade_id",
                    value=trade_id,
                )
            ]
        seen[trade_id] = context.row_number
        return []


class TradeDateRule:
    """TYPE_INVALID_DATE + DATE_OUT_OF_RANGE for trade_date."""

    rule_ids: tuple[str, ...] = ("TYPE_INVALID_DATE", "DATE_OUT_OF_RANGE")

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("TradeDateRule expects a RowContext")
        if "trade_date" not in context.values:
            return []
        raw_date = context.values["trade_date"]
        trade_date = _parse_date(raw_date)
        if trade_date is None:
            return [
                make_finding(
                    "TYPE_INVALID_DATE",
                    context.dataset,
                    f"Invalid date '{_as_text(raw_date)}'; "
                    "expected ISO format YYYY-MM-DD.",
                    row=context.row_number,
                    field="trade_date",
                    value=_as_text(raw_date),
                )
            ]
        config = context.config
        if trade_date < config.date_from or trade_date > config.date_to:
            return [
                make_finding(
                    "DATE_OUT_OF_RANGE",
                    context.dataset,
                    f"trade_date {trade_date.isoformat()} is outside the allowed "
                    f"window {config.date_from.isoformat()} to {config.date_to.isoformat()}.",
                    row=context.row_number,
                    field="trade_date",
                    value=trade_date.isoformat(),
                )
            ]
        return []


class CurrencyDomainRule:
    """CURRENCY_INVALID for both trades and summary rows."""

    rule_ids: tuple[str, ...] = ("CURRENCY_INVALID",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("CurrencyDomainRule expects a RowContext")
        if "currency" not in context.values:
            return []
        currency = _clean_str(context.values["currency"]) or ""
        if currency in context.config.allowed_currencies:
            return []
        allowed = ", ".join(sorted(context.config.allowed_currencies))
        return [
            make_finding(
                "CURRENCY_INVALID",
                context.dataset,
                f"Currency code '{currency}' is not in the allowed list: {allowed}.",
                row=context.row_number,
                field="currency",
                value=currency,
            )
        ]


class InstrumentDomainRule:
    """INSTRUMENT_INVALID for trade rows."""

    rule_ids: tuple[str, ...] = ("INSTRUMENT_INVALID",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("InstrumentDomainRule expects a RowContext")
        if "instrument_type" not in context.values:
            return []
        instrument_type = _clean_str(context.values["instrument_type"]) or ""
        allowed_instruments = context.config.allowed_instruments
        if instrument_type in allowed_instruments:
            return []
        allowed = ", ".join(sorted(allowed_instruments))
        return [
            make_finding(
                "INSTRUMENT_INVALID",
                context.dataset,
                f"Instrument type '{instrument_type}' is not in the allowed list: "
                f"{allowed}.",
                row=context.row_number,
                field="instrument_type",
                value=instrument_type,
            )
        ]


class StatusDomainRule:
    """STATUS_INVALID for trade rows."""

    rule_ids: tuple[str, ...] = ("STATUS_INVALID",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("StatusDomainRule expects a RowContext")
        if "status" not in context.values:
            return []
        status = _clean_str(context.values["status"]) or ""
        allowed_statuses = context.config.allowed_statuses
        if status in allowed_statuses:
            return []
        allowed = ", ".join(sorted(allowed_statuses))
        return [
            make_finding(
                "STATUS_INVALID",
                context.dataset,
                f"Status '{status}' is not in the allowed list: {allowed}.",
                row=context.row_number,
                field="status",
                value=status,
            )
        ]


class NotionalAmountRule:
    """TYPE_INVALID_DECIMAL, AMOUNT_NOT_POSITIVE, AMOUNT_THRESHOLD_EXCEEDED
    and AMOUNT_PRECISION for trades.notional_amount."""

    rule_ids: tuple[str, ...] = (
        "TYPE_INVALID_DECIMAL",
        "AMOUNT_NOT_POSITIVE",
        "AMOUNT_THRESHOLD_EXCEEDED",
        "AMOUNT_PRECISION",
    )

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("NotionalAmountRule expects a RowContext")
        if "notional_amount" not in context.values:
            return []
        raw_notional = context.values["notional_amount"]
        notional = _parse_decimal(raw_notional)
        if notional is None:
            return [
                make_finding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset,
                    f"Invalid decimal value '{_as_text(raw_notional)}' for notional_amount.",
                    row=context.row_number,
                    field="notional_amount",
                    value=_as_text(raw_notional),
                )
            ]
        findings: list[Finding] = []
        config = context.config
        if notional < config.min_notional:
            findings.append(
                make_finding(
                    "AMOUNT_NOT_POSITIVE",
                    context.dataset,
                    f"notional_amount {_dec_str(notional)} is below the minimum "
                    f"allowed value {_dec_str(config.min_notional)}.",
                    row=context.row_number,
                    field="notional_amount",
                    value=_dec_str(notional),
                )
            )
        elif notional > config.max_notional:
            findings.append(
                make_finding(
                    "AMOUNT_THRESHOLD_EXCEEDED",
                    context.dataset,
                    f"notional_amount {_dec_str(notional)} exceeds the configured "
                    f"threshold {_dec_str(config.max_notional)}.",
                    row=context.row_number,
                    field="notional_amount",
                    value=_dec_str(notional),
                )
            )
        if _decimal_places(notional) > config.max_decimal_places:
            findings.append(
                make_finding(
                    "AMOUNT_PRECISION",
                    context.dataset,
                    f"notional_amount {_dec_str(notional)} has more than "
                    f"{config.max_decimal_places} decimal places.",
                    row=context.row_number,
                    field="notional_amount",
                    value=_dec_str(notional),
                )
            )
        return findings


class NetAmountRule:
    """TYPE_INVALID_DECIMAL, NET_AMOUNT_THRESHOLD_EXCEEDED and
    AMOUNT_PRECISION for trades.net_amount."""

    rule_ids: tuple[str, ...] = (
        "TYPE_INVALID_DECIMAL",
        "NET_AMOUNT_THRESHOLD_EXCEEDED",
        "AMOUNT_PRECISION",
    )

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("NetAmountRule expects a RowContext")
        if "net_amount" not in context.values:
            return []
        raw_net = context.values["net_amount"]
        net_amount = _parse_decimal(raw_net)
        if net_amount is None:
            return [
                make_finding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset,
                    f"Invalid decimal value '{_as_text(raw_net)}' for net_amount.",
                    row=context.row_number,
                    field="net_amount",
                    value=_as_text(raw_net),
                )
            ]
        findings: list[Finding] = []
        config = context.config
        if abs(net_amount) > config.max_abs_net_amount:
            findings.append(
                make_finding(
                    "NET_AMOUNT_THRESHOLD_EXCEEDED",
                    context.dataset,
                    f"Absolute net_amount {_dec_str(abs(net_amount))} exceeds the "
                    f"configured threshold {_dec_str(config.max_abs_net_amount)}.",
                    row=context.row_number,
                    field="net_amount",
                    value=_dec_str(net_amount),
                )
            )
        if _decimal_places(net_amount) > config.max_decimal_places:
            findings.append(
                make_finding(
                    "AMOUNT_PRECISION",
                    context.dataset,
                    f"net_amount {_dec_str(net_amount)} has more than "
                    f"{config.max_decimal_places} decimal places.",
                    row=context.row_number,
                    field="net_amount",
                    value=_dec_str(net_amount),
                )
            )
        return findings


class SummaryTradeCountRule:
    """TYPE_INVALID_INTEGER + NEGATIVE_TRADE_COUNT for summary.trade_count."""

    rule_ids: tuple[str, ...] = ("TYPE_INVALID_INTEGER", "NEGATIVE_TRADE_COUNT")

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("SummaryTradeCountRule expects a RowContext")
        if "trade_count" not in context.values:
            return []
        raw_count = context.values["trade_count"]
        trade_count = _parse_int(raw_count)
        if trade_count is None:
            return [
                make_finding(
                    "TYPE_INVALID_INTEGER",
                    context.dataset,
                    f"Invalid integer value '{_as_text(raw_count)}' for trade_count.",
                    row=context.row_number,
                    field="trade_count",
                    value=_as_text(raw_count),
                )
            ]
        if trade_count < 0:
            return [
                make_finding(
                    "NEGATIVE_TRADE_COUNT",
                    context.dataset,
                    f"trade_count {trade_count} must not be negative.",
                    row=context.row_number,
                    field="trade_count",
                    value=str(trade_count),
                )
            ]
        return []


class SummaryTotalNotionalRule:
    """TYPE_INVALID_DECIMAL, SUMMARY_TOTAL_NEGATIVE and AMOUNT_PRECISION
    for summary.total_notional."""

    rule_ids: tuple[str, ...] = (
        "TYPE_INVALID_DECIMAL",
        "SUMMARY_TOTAL_NEGATIVE",
        "AMOUNT_PRECISION",
    )

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("SummaryTotalNotionalRule expects a RowContext")
        if "total_notional" not in context.values:
            return []
        raw_total = context.values["total_notional"]
        total_notional = _parse_decimal(raw_total)
        if total_notional is None:
            return [
                make_finding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset,
                    f"Invalid decimal value '{_as_text(raw_total)}' for total_notional.",
                    row=context.row_number,
                    field="total_notional",
                    value=_as_text(raw_total),
                )
            ]
        config = context.config
        if total_notional < 0:
            return [
                make_finding(
                    "SUMMARY_TOTAL_NEGATIVE",
                    context.dataset,
                    f"total_notional {_dec_str(total_notional)} must not be negative.",
                    row=context.row_number,
                    field="total_notional",
                    value=_dec_str(total_notional),
                )
            ]
        if _decimal_places(total_notional) > config.max_decimal_places:
            return [
                make_finding(
                    "AMOUNT_PRECISION",
                    context.dataset,
                    f"total_notional {_dec_str(total_notional)} has more than "
                    f"{config.max_decimal_places} decimal places.",
                    row=context.row_number,
                    field="total_notional",
                    value=_dec_str(total_notional),
                )
            ]
        return []


class SummaryTotalNetAmountRule:
    """TYPE_INVALID_DECIMAL + AMOUNT_PRECISION for summary.total_net_amount."""

    rule_ids: tuple[str, ...] = ("TYPE_INVALID_DECIMAL", "AMOUNT_PRECISION")

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("SummaryTotalNetAmountRule expects a RowContext")
        if "total_net_amount" not in context.values:
            return []
        raw_total = context.values["total_net_amount"]
        total_net = _parse_decimal(raw_total)
        if total_net is None:
            return [
                make_finding(
                    "TYPE_INVALID_DECIMAL",
                    context.dataset,
                    f"Invalid decimal value '{_as_text(raw_total)}' for total_net_amount.",
                    row=context.row_number,
                    field="total_net_amount",
                    value=_as_text(raw_total),
                )
            ]
        config = context.config
        if _decimal_places(total_net) > config.max_decimal_places:
            return [
                make_finding(
                    "AMOUNT_PRECISION",
                    context.dataset,
                    f"total_net_amount {_dec_str(total_net)} has more than "
                    f"{config.max_decimal_places} decimal places.",
                    row=context.row_number,
                    field="total_net_amount",
                    value=_dec_str(total_net),
                )
            ]
        return []


class SummaryKeyUniquenessRule:
    """DUPLICATE_SUMMARY_KEY: (portfolio, currency) appears at most once."""

    rule_ids: tuple[str, ...] = ("DUPLICATE_SUMMARY_KEY",)

    def evaluate(self, context: Union[DatasetContext, RowContext]) -> list[Finding]:
        if not isinstance(context, RowContext):
            raise TypeError("SummaryKeyUniquenessRule expects a RowContext")
        if "portfolio" not in context.values or "currency" not in context.values:
            return []
        portfolio = _clean_str(context.values.get("portfolio"))
        currency = _clean_str(context.values.get("currency"))
        if portfolio is None or currency is None:
            return []
        key = (portfolio, currency)
        seen = context.shared.seen_summary_keys
        if key not in seen:
            seen[key] = context.row_number
            return []
        if context.has_error:
            return []
        return [
            make_finding(
                "DUPLICATE_SUMMARY_KEY",
                context.dataset,
                f"Duplicate summary group portfolio='{portfolio}', currency='{currency}' "
                f"(first seen at row {seen[key]}).",
                row=context.row_number,
                field="portfolio,currency",
                value=f"{portfolio}/{currency}",
            )
        ]


# --------------------------------------------------------------------------
# Reconciliation rule
# --------------------------------------------------------------------------


class GroupReconciliationRule:
    """Reconcile one (portfolio, currency) group: ledger vs summary."""

    rule_ids: tuple[str, ...] = (
        "RECON_MISSING_IN_SUMMARY",
        "RECON_MISSING_IN_LEDGER",
        "RECON_COUNT_MISMATCH",
        "RECON_NOTIONAL_MISMATCH",
        "RECON_NET_MISMATCH",
    )

    def evaluate_group(
        self, context: GroupReconciliationContext
    ) -> GroupReconciliationResult:
        portfolio = context.portfolio
        currency = context.currency
        l_count = context.ledger_count
        l_notional = context.ledger_notional
        l_net = context.ledger_net
        summary = context.summary

        if summary is not None:
            count_diff: Optional[int] = l_count - summary.trade_count
            notional_diff: Optional[Decimal] = l_notional - summary.total_notional
            net_diff: Optional[Decimal] = l_net - summary.total_net_amount
        else:
            count_diff = notional_diff = net_diff = None

        if summary is None:
            finding = make_finding(
                "RECON_MISSING_IN_SUMMARY",
                "reconciliation",
                f"Ledger group portfolio='{portfolio}', currency='{currency}' "
                f"({l_count} trade(s), total notional {_dec_str(l_notional)}) "
                f"has no corresponding row in the summary.",
                field="portfolio,currency",
                value=f"{portfolio}/{currency}",
            )
            return GroupReconciliationResult(
                "MISSING_IN_SUMMARY", (finding,), None, None, None
            )

        if not context.has_ledger:
            finding = make_finding(
                "RECON_MISSING_IN_LEDGER",
                "reconciliation",
                f"Summary row portfolio='{portfolio}', currency='{currency}' "
                f"(row {context.summary_row}: {summary.trade_count} trade(s), total notional "
                f"{_dec_str(summary.total_notional)}) has no eligible trades in the ledger.",
                field="portfolio,currency",
                value=f"{portfolio}/{currency}",
            )
            return GroupReconciliationResult(
                "MISSING_IN_LEDGER",
                (finding,),
                count_diff,
                notional_diff,
                net_diff,
            )

        assert count_diff is not None and notional_diff is not None and net_diff is not None
        findings: list[Finding] = []
        tolerance = context.tolerance
        if count_diff != 0:
            findings.append(
                make_finding(
                    "RECON_COUNT_MISMATCH",
                    "reconciliation",
                    f"portfolio='{portfolio}', currency='{currency}': ledger count "
                    f"{l_count} != summary trade_count {summary.trade_count} "
                    f"(difference {count_diff}).",
                    field="trade_count",
                    value=f"{portfolio}/{currency}",
                )
            )
        if abs(notional_diff) > tolerance:
            findings.append(
                make_finding(
                    "RECON_NOTIONAL_MISMATCH",
                    "reconciliation",
                    f"portfolio='{portfolio}', currency='{currency}': ledger total "
                    f"notional {_dec_str(l_notional)} vs summary "
                    f"{_dec_str(summary.total_notional)} "
                    f"(difference {_dec_str(notional_diff)}, tolerance {_dec_str(tolerance)}).",
                    field="total_notional",
                    value=f"{portfolio}/{currency}",
                )
            )
        if abs(net_diff) > tolerance:
            findings.append(
                make_finding(
                    "RECON_NET_MISMATCH",
                    "reconciliation",
                    f"portfolio='{portfolio}', currency='{currency}': ledger total "
                    f"net amount {_dec_str(l_net)} vs summary "
                    f"{_dec_str(summary.total_net_amount)} "
                    f"(difference {_dec_str(net_diff)}, tolerance {_dec_str(tolerance)}).",
                    field="total_net_amount",
                    value=f"{portfolio}/{currency}",
                )
            )
        status = "MISMATCH" if findings else "MATCHED"
        return GroupReconciliationResult(
            status, tuple(findings), count_diff, notional_diff, net_diff
        )


# --------------------------------------------------------------------------
# Rule registries - the ordered, declarative set of rules executed by the
# validator. Adding a new rule is: (1) declare it in RULE_DEFINITIONS,
# (2) implement the Rule protocol, (3) add it to the appropriate registry.
# --------------------------------------------------------------------------

TRADE_DATASET_RULES: tuple[Rule, ...] = (
    RequiredColumnsRule(TRADE_REQUIRED_COLUMNS),
    NonEmptyDatasetRule(),
)

SUMMARY_DATASET_RULES: tuple[Rule, ...] = (
    RequiredColumnsRule(SUMMARY_REQUIRED_COLUMNS),
    NonEmptyDatasetRule(),
)

TRADE_ROW_RULES: tuple[Rule, ...] = (
    RequiredFieldsRule(TRADE_REQUIRED_COLUMNS),
    TradeIdUniquenessRule(),
    TradeDateRule(),
    CurrencyDomainRule(),
    InstrumentDomainRule(),
    StatusDomainRule(),
    NotionalAmountRule(),
    NetAmountRule(),
)

SUMMARY_ROW_RULES: tuple[Rule, ...] = (
    RequiredFieldsRule(SUMMARY_REQUIRED_COLUMNS),
    CurrencyDomainRule(),
    SummaryTradeCountRule(),
    SummaryTotalNotionalRule(),
    SummaryTotalNetAmountRule(),
    SummaryKeyUniquenessRule(),
)

RECONCILIATION_RULES: tuple[ReconciliationRule, ...] = (GroupReconciliationRule(),)


def registered_rule_ids() -> frozenset[str]:
    """Return every rule id covered by the active rule registries."""

    ids: set[str] = set()
    for registry in (
        TRADE_DATASET_RULES,
        SUMMARY_DATASET_RULES,
        TRADE_ROW_RULES,
        SUMMARY_ROW_RULES,
    ):
        for rule in registry:
            ids.update(rule.rule_ids)
    for recon_rule in RECONCILIATION_RULES:
        ids.update(recon_rule.rule_ids)
    return frozenset(ids)


_IMPLEMENTED_RULE_IDS: frozenset[str] = registered_rule_ids()
if _IMPLEMENTED_RULE_IDS != frozenset(RULE_REGISTRY):
    _missing = sorted(frozenset(RULE_REGISTRY) - _IMPLEMENTED_RULE_IDS)
    _extra = sorted(_IMPLEMENTED_RULE_IDS - frozenset(RULE_REGISTRY))
    raise RuntimeError(
        f"rule registry mismatch: missing implementations={_missing}, "
        f"undeclared rules={_extra}"
    )
