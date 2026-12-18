"""Unit and integration tests for regcheck (stdlib unittest only).

Run from the repository root:
    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from regcheck.cli import main as cli_main  # noqa: E402
from regcheck.config import load_config_file, parse_config_text  # noqa: E402
from regcheck.models import (  # noqa: E402
    DECIMAL_CONTEXT,
    DECIMAL_PRECISION,
    ConfigError,
    _parse_decimal,
    quantize_decimal,
)
from regcheck.report import (  # noqa: E402
    REPORT_HASH_FIELD,
    build_report,
    compute_report_sha256,
    render_markdown,
    verify_report_dict,
    verify_report_file,
    write_reports,
)
from regcheck.rules import (  # noqa: E402
    RECONCILIATION_RULES,
    SUMMARY_DATASET_RULES,
    SUMMARY_ROW_RULES,
    TRADE_DATASET_RULES,
    TRADE_ROW_RULES,
    ReconciliationRule,
    Rule,
    registered_rule_ids,
)
from regcheck.validator import (  # noqa: E402
    InputError,
    RULE_CATALOG,
    RULE_DEFINITIONS,
    RULE_REGISTRY,
    ValidationConfig,
    validate,
)

TRADE_HEADER = [
    "trade_id",
    "trade_date",
    "portfolio",
    "instrument_type",
    "currency",
    "notional_amount",
    "net_amount",
    "counterparty_id",
    "status",
]

SUMMARY_HEADER = [
    "portfolio",
    "currency",
    "trade_count",
    "total_notional",
    "total_net_amount",
]

CLEAN_TRADES = PROJECT_ROOT / "sample_data" / "trades.csv"
CLEAN_SUMMARY = PROJECT_ROOT / "sample_data" / "summary.csv"
FAILING_TRADES = PROJECT_ROOT / "sample_data" / "failing" / "trades.csv"
FAILING_SUMMARY = PROJECT_ROOT / "sample_data" / "failing" / "summary.csv"


def trade_row(**overrides):
    """Return a valid single synthetic trade row."""
    row = {
        "trade_id": "TR-2026-0001",
        "trade_date": "2026-01-05",
        "portfolio": "RATES-KRW",
        "instrument_type": "IRS",
        "currency": "KRW",
        "notional_amount": "1000000.00",
        "net_amount": "100.00",
        "counterparty_id": "CP-001",
        "status": "ACTIVE",
    }
    row.update(overrides)
    return row


def summary_row(**overrides):
    """Return a valid single synthetic summary row matching ``trade_row``."""
    row = {
        "portfolio": "RATES-KRW",
        "currency": "KRW",
        "trade_count": "1",
        "total_notional": "1000000.00",
        "total_net_amount": "100.00",
    }
    row.update(overrides)
    return row


class RegcheckTestCase(unittest.TestCase):
    """Shared fixture helpers: temp directory and CSV/JSON writers."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    # -- writers ---------------------------------------------------------
    def write_csv(self, name, header, rows):
        path = self.tmp / name
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=header)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        return path

    def write_raw(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def write_json(self, name, payload):
        path = self.tmp / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    # -- runners ---------------------------------------------------------
    def run_pair(self, trades_rows, summary_rows, config=None):
        trades = self.write_csv("trades.csv", TRADE_HEADER, trades_rows)
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, summary_rows)
        return validate(trades, summary, config)

    def rules(self, result, severity=None):
        return [
            f.rule
            for f in result.findings
            if severity is None or f.severity == severity
        ]

    def findings_for(self, result, rule):
        return [f for f in result.findings if f.rule == rule]

    def baseline_pair(self):
        """Three active/matured trades across two groups plus one cancelled trade."""
        trades = [
            trade_row(
                trade_id="TR-1",
                trade_date="2026-01-05",
                portfolio="RATES-KRW",
                currency="KRW",
                notional_amount="1000000.00",
                net_amount="100.00",
                status="ACTIVE",
            ),
            trade_row(
                trade_id="TR-2",
                trade_date="2026-02-05",
                portfolio="RATES-KRW",
                currency="KRW",
                notional_amount="500000.00",
                net_amount="-40.00",
                status="MATURED",
            ),
            trade_row(
                trade_id="TR-3",
                trade_date="2026-03-05",
                portfolio="FX-G10",
                instrument_type="FX_FORWARD",
                currency="USD",
                notional_amount="200000.00",
                net_amount="25.50",
                status="ACTIVE",
            ),
            trade_row(
                trade_id="TR-4",
                trade_date="2026-04-05",
                portfolio="RATES-KRW",
                currency="KRW",
                notional_amount="999999.00",
                net_amount="999.00",
                status="CANCELLED",
            ),
        ]
        summary = [
            summary_row(
                portfolio="RATES-KRW",
                currency="KRW",
                trade_count="2",
                total_notional="1500000.00",
                total_net_amount="60.00",
            ),
            summary_row(
                portfolio="FX-G10",
                currency="USD",
                trade_count="1",
                total_notional="200000.00",
                total_net_amount="25.50",
            ),
        ]
        return trades, summary


# ==========================================================================
# 1. Sample datasets shipped with the repository
# ==========================================================================


class SampleDatasetTests(RegcheckTestCase):
    def test_clean_sample_passes(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.findings, [])
        self.assertEqual(result.error_count, 0)
        self.assertEqual(result.warning_count, 0)
        self.assertEqual(result.rows_evaluated, 31)
        self.assertEqual(result.reconciliation.status, "PASS")
        totals = result.reconciliation.totals
        self.assertEqual(totals["ledger_groups"], 7)
        self.assertEqual(totals["summary_groups"], 7)
        self.assertEqual(totals["matched_groups"], 7)
        self.assertEqual(totals["mismatched_groups"], 0)
        self.assertEqual(totals["ledger_trade_count"], 22)
        self.assertEqual(totals["summary_trade_count"], 22)
        self.assertEqual(totals["trade_rows_excluded_status"], 2)
        self.assertEqual(totals["trade_rows_excluded_error"], 0)
        self.assertEqual(totals["notional_difference"], "0.00")
        self.assertEqual(totals["net_difference"], "0.00")

    def test_clean_sample_cancelled_trades_excluded_from_totals(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        krw = [g for g in result.reconciliation.groups if g["portfolio"] == "RATES-KRW"][0]
        # 6 of the 8 RATES-KRW rows are active/matured; 2 are CANCELLED.
        self.assertEqual(krw["ledger_trade_count"], 6)
        self.assertEqual(krw["summary_trade_count"], 6)
        self.assertEqual(krw["status"], "MATCHED")

    def test_failing_sample_reports_every_expected_rule(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(result.error_count, 16)
        self.assertEqual(result.warning_count, 1)
        self.assertEqual(
            set(self.rules(result, "ERROR")),
            {
                "AMOUNT_THRESHOLD_EXCEEDED",
                "CURRENCY_INVALID",
                "DATE_OUT_OF_RANGE",
                "AMOUNT_NOT_POSITIVE",
                "STATUS_INVALID",
                "DUPLICATE_TRADE_ID",
                "TYPE_INVALID_DATE",
                "TYPE_INVALID_DECIMAL",
                "INSTRUMENT_INVALID",
                "NET_AMOUNT_THRESHOLD_EXCEEDED",
                "SCHEMA_REQUIRED_FIELD",
                "RECON_COUNT_MISMATCH",
                "RECON_MISSING_IN_LEDGER",
                "RECON_MISSING_IN_SUMMARY",
                "RECON_NET_MISMATCH",
                "RECON_NOTIONAL_MISMATCH",
            },
        )
        self.assertEqual(set(self.rules(result, "WARNING")), {"AMOUNT_PRECISION"})
        self.assertEqual(
            result.error_rows,
            {"trades": [4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18], "summary": []},
        )

    def test_failing_sample_reconciliation_groups(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        by_key = {
            (g["portfolio"], g["currency"]): g
            for g in result.reconciliation.groups
        }
        self.assertEqual(by_key[("CREDIT-APAC", "USD")]["status"], "MATCHED")
        self.assertEqual(by_key[("FX-G10", "EUR")]["status"], "MATCHED")
        self.assertEqual(by_key[("FX-G10", "USD")]["status"], "MISMATCH")
        self.assertEqual(by_key[("FX-G10", "USD")]["net_diff"], "-18500.00")
        self.assertEqual(by_key[("RATES-KRW", "KRW")]["status"], "MISMATCH")
        self.assertEqual(by_key[("RATES-KRW", "KRW")]["count_diff"], -1)
        self.assertEqual(by_key[("RATES-USD", "USD")]["status"], "MISMATCH")
        self.assertEqual(by_key[("RATES-USD", "USD")]["notional_diff"], "-1000000.00")
        # Net difference of -0.002 is within the 0.01 tolerance: no finding.
        self.assertEqual(by_key[("RATES-USD", "USD")]["net_diff"], "-0.002")
        self.assertEqual(by_key[("FX-G10", "GBP")]["status"], "MISSING_IN_SUMMARY")
        self.assertEqual(by_key[("CREDIT-APAC", "JPY")]["status"], "MISSING_IN_LEDGER")
        net_rules = [f.value for f in self.findings_for(result, "RECON_NET_MISMATCH")]
        self.assertEqual(net_rules, ["FX-G10/USD"])

    def test_repeated_validation_is_deterministic(self):
        first = validate(FAILING_TRADES, FAILING_SUMMARY)
        second = validate(FAILING_TRADES, FAILING_SUMMARY)
        self.assertEqual(
            [f.to_dict() for f in first.findings],
            [f.to_dict() for f in second.findings],
        )


# ==========================================================================
# 2. Schema validation
# ==========================================================================


class SchemaValidationTests(RegcheckTestCase):
    def test_missing_column_is_reported(self):
        header = [c for c in TRADE_HEADER if c != "counterparty_id"]
        row = trade_row()
        del row["counterparty_id"]
        text = ",".join(header) + "\n" + ",".join(row[c] for c in header) + "\n"
        trades = self.write_raw("trades.csv", text)
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, [summary_row()])
        result = validate(trades, summary)
        missing = self.findings_for(result, "SCHEMA_MISSING_COLUMN")
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0].dataset, "trades")
        self.assertEqual(missing[0].field, "counterparty_id")
        self.assertIsNone(missing[0].row)
        self.assertEqual(result.status, "FAIL")

    def test_missing_summary_column_is_reported(self):
        header = [c for c in SUMMARY_HEADER if c != "total_net_amount"]
        text = ",".join(header) + "\n" + "RATES-KRW,KRW,1,1000000.00\n"
        trades = self.write_csv("trades.csv", TRADE_HEADER, [trade_row()])
        summary = self.write_raw("summary.csv", text)
        result = validate(trades, summary)
        missing = self.findings_for(result, "SCHEMA_MISSING_COLUMN")
        self.assertEqual([(f.dataset, f.field) for f in missing], [("summary", "total_net_amount")])

    def test_empty_dataset_is_reported(self):
        trades = self.write_csv("trades.csv", TRADE_HEADER, [])
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, [])
        result = validate(trades, summary)
        empty = self.findings_for(result, "SCHEMA_EMPTY_DATASET")
        self.assertEqual(sorted(f.dataset for f in empty), ["summary", "trades"])

    def test_blank_required_field_is_reported_with_row_number(self):
        trades = [
            trade_row(trade_id="TR-1"),
            trade_row(trade_id="TR-2", counterparty_id=""),
        ]
        summary = [summary_row()]
        result = self.run_pair(trades, summary)
        required = self.findings_for(result, "SCHEMA_REQUIRED_FIELD")
        self.assertEqual(len(required), 1)
        self.assertEqual(required[0].row, 2)
        self.assertEqual(required[0].field, "counterparty_id")
        self.assertEqual(result.error_rows["trades"], [2])

    def test_missing_json_key_is_treated_as_blank_required_field(self):
        trades = [
            {
                "trade_id": "TR-1",
                "trade_date": "2026-01-05",
                "portfolio": "RATES-KRW",
                "instrument_type": "IRS",
                "currency": "KRW",
                "notional_amount": "1000000.00",
                "net_amount": "100.00",
                "status": "ACTIVE",
            },
            {
                "trade_id": "TR-2",
                "trade_date": "2026-01-06",
                "portfolio": "RATES-KRW",
                "instrument_type": "IRS",
                "currency": "KRW",
                "notional_amount": "1000000.00",
                "net_amount": "100.00",
                "counterparty_id": "CP-002",
                "status": "ACTIVE",
            },
        ]
        trades_path = self.write_json("trades.json", trades)
        summary_path = self.write_json("summary.json", [summary_row()])
        result = validate(trades_path, summary_path)
        required = self.findings_for(result, "SCHEMA_REQUIRED_FIELD")
        self.assertEqual([(f.row, f.field) for f in required], [(1, "counterparty_id")])


# ==========================================================================
# 3. Type validation
# ==========================================================================


class TypeValidationTests(RegcheckTestCase):
    def test_invalid_date_formats(self):
        for bad_value in ("2026/01/05", "05-01-2026", "2026-02-30", "not-a-date", "20260105"):
            with self.subTest(value=bad_value):
                result = self.run_pair(
                    [trade_row(trade_date=bad_value)], [summary_row()]
                )
                findings = self.findings_for(result, "TYPE_INVALID_DATE")
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].row, 1)
                self.assertEqual(findings[0].field, "trade_date")
                self.assertEqual(findings[0].value, bad_value)

    def test_invalid_decimal_values(self):
        for bad_value in ("N/A", "12,000.00", "NaN", "Infinity", "abc"):
            with self.subTest(value=bad_value):
                result = self.run_pair(
                    [trade_row(notional_amount=bad_value)], [summary_row()]
                )
                findings = self.findings_for(result, "TYPE_INVALID_DECIMAL")
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].field, "notional_amount")
                self.assertEqual(findings[0].value, bad_value)

    def test_invalid_net_amount_decimal(self):
        result = self.run_pair([trade_row(net_amount="1.2.3")], [summary_row()])
        findings = self.findings_for(result, "TYPE_INVALID_DECIMAL")
        self.assertEqual([(f.field, f.value) for f in findings], [("net_amount", "1.2.3")])

    def test_summary_integer_errors(self):
        result = self.run_pair(
            [trade_row()], [summary_row(trade_count="1.5")]
        )
        findings = self.findings_for(result, "TYPE_INVALID_INTEGER")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].dataset, "summary")
        self.assertEqual(findings[0].field, "trade_count")

    def test_negative_trade_count_uses_dedicated_rule(self):
        result = self.run_pair([trade_row()], [summary_row(trade_count="-1")])
        findings = self.findings_for(result, "NEGATIVE_TRADE_COUNT")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].row, 1)

    def test_summary_negative_total_notional(self):
        result = self.run_pair(
            [trade_row()], [summary_row(total_notional="-10.00")]
        )
        findings = self.findings_for(result, "SUMMARY_TOTAL_NEGATIVE")
        self.assertEqual(len(findings), 1)


# ==========================================================================
# 4. Domain-code validation
# ==========================================================================


class DomainValidationTests(RegcheckTestCase):
    def test_invalid_currency(self):
        result = self.run_pair([trade_row(currency="ZZZ")], [summary_row()])
        findings = self.findings_for(result, "CURRENCY_INVALID")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "ZZZ")
        self.assertEqual(findings[0].field, "currency")

    def test_currency_match_is_case_sensitive(self):
        result = self.run_pair([trade_row(currency="krw")], [summary_row()])
        self.assertEqual(len(self.findings_for(result, "CURRENCY_INVALID")), 1)

    def test_custom_allowed_currencies(self):
        config = ValidationConfig(allowed_currencies=frozenset({"USD"}))
        result = self.run_pair([trade_row(currency="KRW")], [summary_row()], config)
        findings = self.findings_for(result, "CURRENCY_INVALID")
        self.assertEqual([f.dataset for f in findings], ["trades", "summary"])
        self.assertEqual(findings[0].value, "KRW")

    def test_invalid_instrument(self):
        result = self.run_pair(
            [trade_row(instrument_type="SWAP")], [summary_row()]
        )
        findings = self.findings_for(result, "INSTRUMENT_INVALID")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "SWAP")

    def test_invalid_status(self):
        result = self.run_pair([trade_row(status="SETTLED")], [summary_row()])
        findings = self.findings_for(result, "STATUS_INVALID")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "SETTLED")

    def test_invalid_currency_in_summary(self):
        result = self.run_pair([trade_row()], [summary_row(currency="ZZZ")])
        findings = self.findings_for(result, "CURRENCY_INVALID")
        self.assertEqual([f.dataset for f in findings], ["summary"])


# ==========================================================================
# 5. Threshold and precision validation
# ==========================================================================


class ThresholdValidationTests(RegcheckTestCase):
    def test_date_outside_default_window(self):
        for bad_date in ("2019-12-31", "2031-01-01"):
            with self.subTest(date=bad_date):
                result = self.run_pair([trade_row(trade_date=bad_date)], [summary_row()])
                findings = self.findings_for(result, "DATE_OUT_OF_RANGE")
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].value, bad_date)

    def test_date_window_boundaries_are_inclusive(self):
        result = self.run_pair([trade_row(trade_date="2020-01-01")], [summary_row()])
        self.assertEqual(result.status, "PASS")
        result = self.run_pair([trade_row(trade_date="2030-12-31")], [summary_row()])
        self.assertEqual(result.status, "PASS")

    def test_custom_date_window(self):
        config = ValidationConfig(date_from=date(2026, 1, 1), date_to=date(2026, 12, 31))
        result = self.run_pair(
            [trade_row(trade_date="2025-12-31")], [summary_row()], config
        )
        self.assertEqual(len(self.findings_for(result, "DATE_OUT_OF_RANGE")), 1)

    def test_notional_must_be_positive(self):
        for bad_value in ("0", "0.00", "-15000000.00", "0.001"):
            with self.subTest(notional=bad_value):
                result = self.run_pair(
                    [trade_row(notional_amount=bad_value)], [summary_row()]
                )
                findings = self.findings_for(result, "AMOUNT_NOT_POSITIVE")
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].field, "notional_amount")

    def test_notional_at_minimum_boundary_passes(self):
        result = self.run_pair(
            [trade_row(notional_amount="0.01")],
            [summary_row(total_notional="0.01")],
        )
        self.assertEqual(result.status, "PASS")

    def test_notional_threshold_exceeded(self):
        result = self.run_pair(
            [trade_row(notional_amount="10000000000.01")], [summary_row()]
        )
        findings = self.findings_for(result, "AMOUNT_THRESHOLD_EXCEEDED")
        self.assertEqual(len(findings), 1)

    def test_notional_at_maximum_boundary_passes(self):
        result = self.run_pair(
            [trade_row(notional_amount="10000000000.00")],
            [summary_row(total_notional="10000000000.00")],
        )
        self.assertEqual(result.status, "PASS")

    def test_custom_notional_threshold(self):
        config = ValidationConfig(max_notional=Decimal("500000"))
        result = self.run_pair(
            [trade_row(notional_amount="500000.01")], [summary_row()], config
        )
        self.assertEqual(len(self.findings_for(result, "AMOUNT_THRESHOLD_EXCEEDED")), 1)

    def test_net_amount_threshold_exceeded_for_negative_value(self):
        result = self.run_pair(
            [trade_row(net_amount="-1000000000.01")], [summary_row()]
        )
        findings = self.findings_for(result, "NET_AMOUNT_THRESHOLD_EXCEEDED")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].field, "net_amount")

    def test_net_amount_at_boundary_passes(self):
        result = self.run_pair(
            [trade_row(net_amount="-1000000000.00")],
            [summary_row(total_net_amount="-1000000000.00")],
        )
        self.assertEqual(result.status, "PASS")

    def test_precision_warning_does_not_fail_validation(self):
        result = self.run_pair(
            [trade_row(net_amount="100.123")],
            [summary_row(total_net_amount="100.12")],
        )
        self.assertEqual(result.status, "PASS_WITH_WARNINGS")
        self.assertEqual(result.error_count, 0)
        self.assertEqual(result.warning_count, 1)
        warning = self.findings_for(result, "AMOUNT_PRECISION")[0]
        self.assertEqual(warning.severity, "WARNING")
        self.assertEqual(warning.field, "net_amount")
        self.assertEqual(warning.row, 1)
        # Difference of 0.003 stays within the 0.01 reconciliation tolerance.
        self.assertEqual(result.reconciliation.groups[0]["status"], "MATCHED")

    def test_summary_precision_warning(self):
        result = self.run_pair(
            [trade_row(net_amount="100.12")],
            [summary_row(total_net_amount="100.120")],
        )
        warnings = self.findings_for(result, "AMOUNT_PRECISION")
        self.assertEqual([(f.dataset, f.field) for f in warnings], [("summary", "total_net_amount")])

    def test_three_decimal_place_notional_warning(self):
        result = self.run_pair(
            [trade_row(notional_amount="1000.500")],
            [summary_row(total_notional="1000.50")],
        )
        self.assertEqual(result.status, "PASS_WITH_WARNINGS")
        self.assertEqual(len(self.findings_for(result, "AMOUNT_PRECISION")), 1)

    def test_invalid_config_raises_value_error(self):
        with self.assertRaises(ValueError):
            ValidationConfig(date_from=date(2030, 1, 1), date_to=date(2020, 1, 1))
        with self.assertRaises(ValueError):
            ValidationConfig(min_notional=Decimal("100"), max_notional=Decimal("10"))
        with self.assertRaises(ValueError):
            ValidationConfig(reconciliation_tolerance=Decimal("-1"))


# ==========================================================================
# 6. Uniqueness validation
# ==========================================================================


class UniquenessValidationTests(RegcheckTestCase):
    def test_duplicate_trade_id_reported_on_later_row(self):
        trades = [
            trade_row(trade_id="TR-DUP", notional_amount="1000000.00"),
            trade_row(trade_id="TR-DUP", notional_amount="1000000.00"),
        ]
        summary = [summary_row(trade_count="2", total_notional="2000000.00", total_net_amount="200.00")]
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "DUPLICATE_TRADE_ID")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].row, 2)
        self.assertEqual(findings[0].value, "TR-DUP")
        self.assertIn("row 1", findings[0].message)
        # The duplicate row is excluded from reconciliation; only row 1 remains.
        self.assertEqual(result.error_rows["trades"], [2])
        self.assertIn("RECON_COUNT_MISMATCH", self.rules(result))

    def test_distinct_trade_ids_pass(self):
        trades = [
            trade_row(trade_id="TR-1", notional_amount="500000.00", net_amount="60.00"),
            trade_row(trade_id="TR-2", notional_amount="500000.00", net_amount="40.00"),
        ]
        result = self.run_pair(trades, [summary_row(trade_count="2", total_notional="1000000.00", total_net_amount="100.00")])
        self.assertEqual(result.status, "PASS")

    def test_duplicate_summary_key_reported(self):
        summary = [
            summary_row(),
            summary_row(),
        ]
        result = self.run_pair([trade_row()], summary)
        findings = self.findings_for(result, "DUPLICATE_SUMMARY_KEY")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].row, 2)
        self.assertEqual(findings[0].dataset, "summary")
        self.assertIn("row 1", findings[0].message)

    def test_same_summary_key_different_currency_is_allowed(self):
        trades = [
            trade_row(trade_id="TR-1", currency="KRW", notional_amount="1000000.00", net_amount="100.00"),
            trade_row(trade_id="TR-2", currency="USD", notional_amount="2000.00", net_amount="2.00"),
        ]
        summary = [
            summary_row(currency="KRW", trade_count="1", total_notional="1000000.00", total_net_amount="100.00"),
            summary_row(currency="USD", trade_count="1", total_notional="2000.00", total_net_amount="2.00"),
        ]
        result = self.run_pair(trades, summary)
        self.assertEqual(result.status, "PASS")


# ==========================================================================
# 7. Reconciliation
# ==========================================================================


class ReconciliationTests(RegcheckTestCase):
    def test_baseline_pair_reconciles(self):
        trades, summary = self.baseline_pair()
        result = self.run_pair(trades, summary)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.reconciliation.status, "PASS")
        totals = result.reconciliation.totals
        self.assertEqual(totals["trade_rows_total"], 4)
        self.assertEqual(totals["trade_rows_excluded_status"], 1)
        self.assertEqual(totals["trade_rows_excluded_error"], 0)
        self.assertEqual(totals["ledger_trade_count"], 3)
        self.assertEqual(totals["summary_trade_count"], 3)
        self.assertEqual(totals["ledger_total_notional"], "1700000.00")
        self.assertEqual(totals["summary_total_notional"], "1700000.00")
        self.assertEqual(totals["ledger_total_net_amount"], "85.50")
        self.assertEqual(totals["matched_groups"], 2)

    def test_count_mismatch(self):
        trades, summary = self.baseline_pair()
        summary[0]["trade_count"] = "3"
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "RECON_COUNT_MISMATCH")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "RATES-KRW/KRW")
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(result.reconciliation.status, "FAIL")
        self.assertEqual(result.error_rows, {"trades": [], "summary": []})

    def test_notional_mismatch_beyond_tolerance(self):
        trades, summary = self.baseline_pair()
        summary[0]["total_notional"] = "1500000.02"
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "RECON_NOTIONAL_MISMATCH")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].field, "total_notional")
        self.assertIn("tolerance 0.01", findings[0].message)

    def test_difference_equal_to_tolerance_passes(self):
        trades, summary = self.baseline_pair()
        summary[0]["total_notional"] = "1500000.01"  # difference -0.01 == tolerance
        result = self.run_pair(trades, summary)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.reconciliation.groups[0]["status"], "MATCHED")

    def test_net_mismatch_beyond_tolerance(self):
        trades, summary = self.baseline_pair()
        summary[1]["total_net_amount"] = "25.49"  # difference 0.01 == tolerance -> pass
        result = self.run_pair(trades, summary)
        self.assertEqual(result.status, "PASS")

        summary[1]["total_net_amount"] = "25.48"  # difference 0.02 > tolerance
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "RECON_NET_MISMATCH")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "FX-G10/USD")

    def test_custom_tolerance(self):
        trades, summary = self.baseline_pair()
        summary[0]["total_notional"] = "1500400.00"  # difference -400
        config = ValidationConfig(reconciliation_tolerance=Decimal("400"))
        result = self.run_pair(trades, summary, config)
        self.assertEqual(result.status, "PASS")

        config = ValidationConfig(reconciliation_tolerance=Decimal("399.99"))
        result = self.run_pair(trades, summary, config)
        self.assertEqual(len(self.findings_for(result, "RECON_NOTIONAL_MISMATCH")), 1)

    def test_missing_in_summary(self):
        trades, summary = self.baseline_pair()
        summary = summary[1:]  # drop RATES-KRW/KRW row
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "RECON_MISSING_IN_SUMMARY")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "RATES-KRW/KRW")
        group = [g for g in result.reconciliation.groups if g["portfolio"] == "RATES-KRW"][0]
        self.assertEqual(group["status"], "MISSING_IN_SUMMARY")
        self.assertIsNone(group["summary_trade_count"])
        self.assertEqual(group["ledger_trade_count"], 2)

    def test_missing_in_ledger(self):
        trades, summary = self.baseline_pair()
        summary.append(
            summary_row(
                portfolio="CREDIT-APAC",
                currency="USD",
                trade_count="1",
                total_notional="100.00",
                total_net_amount="1.00",
            )
        )
        result = self.run_pair(trades, summary)
        findings = self.findings_for(result, "RECON_MISSING_IN_LEDGER")
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].value, "CREDIT-APAC/USD")
        self.assertIn("row 3", findings[0].message)

    def test_cancelled_trades_are_excluded_from_aggregation(self):
        trades, summary = self.baseline_pair()
        # If the cancelled trade were included, the KRW totals would not match.
        result = self.run_pair(trades, summary)
        self.assertEqual(result.status, "PASS")
        krw = [g for g in result.reconciliation.groups if g["portfolio"] == "RATES-KRW"][0]
        self.assertEqual(krw["ledger_trade_count"], 2)
        self.assertEqual(krw["ledger_total_notional"], "1500000.00")

    def test_including_cancelled_trade_in_summary_is_a_mismatch(self):
        trades, summary = self.baseline_pair()
        summary[0]["trade_count"] = "3"
        summary[0]["total_notional"] = "2499999.00"
        summary[0]["total_net_amount"] = "1059.00"
        result = self.run_pair(trades, summary)
        self.assertIn("RECON_COUNT_MISMATCH", self.rules(result))

    def test_rows_with_errors_are_excluded_from_reconciliation(self):
        trades, summary = self.baseline_pair()
        trades[2]["notional_amount"] = "bad"  # FX-G10/USD row becomes invalid
        result = self.run_pair(trades, summary)
        self.assertEqual(result.error_rows["trades"], [3])
        self.assertIn("TYPE_INVALID_DECIMAL", self.rules(result))
        self.assertIn("RECON_MISSING_IN_LEDGER", self.rules(result))
        self.assertEqual(result.reconciliation.totals["trade_rows_excluded_error"], 1)
        self.assertEqual(result.reconciliation.totals["ledger_trade_count"], 2)

    def test_empty_ledger_and_empty_summary_produce_no_missing_findings(self):
        result = self.run_pair([], [])
        self.assertEqual(self.rules(result).count("SCHEMA_EMPTY_DATASET"), 2)
        self.assertEqual(result.reconciliation.groups, [])


# ==========================================================================
# 8. JSON input support and input errors
# ==========================================================================


class InputFormatTests(RegcheckTestCase):
    def test_json_datasets_are_supported(self):
        trades = [
            {
                "trade_id": "TR-JSON-1",
                "trade_date": "2026-01-05",
                "portfolio": "RATES-KRW",
                "instrument_type": "IRS",
                "currency": "KRW",
                "notional_amount": "1000000.00",
                "net_amount": 100.5,
                "counterparty_id": "CP-001",
                "status": "ACTIVE",
            }
        ]
        summary = [
            {
                "portfolio": "RATES-KRW",
                "currency": "KRW",
                "trade_count": 1,
                "total_notional": "1000000.00",
                "total_net_amount": "100.50",
            }
        ]
        result = validate(
            self.write_json("trades.json", trades),
            self.write_json("summary.json", summary),
        )
        self.assertEqual(result.status, "PASS")
        self.assertEqual([d.format for d in result.datasets], ["json", "json"])

    def test_json_invalid_values_are_still_validated(self):
        trades = [trade_row(notional_amount="oops")]
        trades_path = self.write_json("trades.json", trades)
        summary_path = self.write_json("summary.json", [summary_row(total_notional="1.00")])
        result = validate(trades_path, summary_path)
        self.assertIn("TYPE_INVALID_DECIMAL", self.rules(result))

    def test_json_must_be_array_of_objects(self):
        bad_object = self.write_json("bad1.json", {"trade_id": "TR-1"})
        summary = self.write_json("summary.json", [summary_row()])
        with self.assertRaises(InputError):
            validate(bad_object, summary)

        bad_items = self.write_json("bad2.json", ["not", "objects"])
        with self.assertRaises(InputError):
            validate(bad_items, summary)

    def test_invalid_json_syntax_raises_input_error(self):
        bad = self.write_raw("trades.json", "{not valid json")
        summary = self.write_json("summary.json", [summary_row()])
        with self.assertRaises(InputError):
            validate(bad, summary)

    def test_unsupported_extension_raises_input_error(self):
        trades = self.write_raw("trades.txt", "trade_id\nTR-1\n")
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, [summary_row()])
        with self.assertRaises(InputError):
            validate(trades, summary)

    def test_missing_file_raises_input_error(self):
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, [summary_row()])
        with self.assertRaises(InputError):
            validate(self.tmp / "does_not_exist.csv", summary)

    def test_csv_without_header_raises_input_error(self):
        empty = self.write_raw("empty.csv", "")
        summary = self.write_csv("summary.csv", SUMMARY_HEADER, [summary_row()])
        with self.assertRaises(InputError):
            validate(empty, summary)


# ==========================================================================
# 9. Audit report generation
# ==========================================================================


class ReportTests(RegcheckTestCase):
    FIXED_TIME = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)

    def test_report_json_structure_and_fingerprints(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)

        self.assertEqual(report["generated_at_utc"], "2026-12-18T12:00:00Z")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(report["tool"], {"name": "regcheck", "version": "1.2.0"})
        self.assertEqual(report["report_schema_version"], "1.1")
        self.assertEqual(report["counts"]["errors"], 16)
        self.assertEqual(report["counts"]["warnings"], 1)
        self.assertEqual(report["counts"]["rows_evaluated"], 26)
        self.assertEqual(report["counts"]["findings_total"], 17)

        # Input fingerprints must match the raw file bytes.
        trades_input = report["inputs"][0]
        summary_input = report["inputs"][1]
        self.assertEqual(trades_input["dataset"], "trades")
        self.assertEqual(
            trades_input["sha256"],
            hashlib.sha256(FAILING_TRADES.read_bytes()).hexdigest(),
        )
        self.assertEqual(trades_input["size_bytes"], FAILING_TRADES.stat().st_size)
        self.assertEqual(trades_input["row_count"], 20)
        self.assertEqual(summary_input["dataset"], "summary")
        self.assertEqual(
            summary_input["sha256"],
            hashlib.sha256(FAILING_SUMMARY.read_bytes()).hexdigest(),
        )
        self.assertEqual(summary_input["row_count"], 6)

        # Error row numbers are reported per dataset.
        self.assertEqual(
            report["error_rows"]["trades"],
            [4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18],
        )
        self.assertEqual(report["error_rows"]["summary"], [])

        # Check summary covers every check group.
        self.assertEqual(
            [c["id"] for c in report["checks"]],
            ["schema", "type", "domain", "threshold", "uniqueness", "reconciliation"],
        )
        self.assertEqual(sum(c["rules_evaluated"] for c in report["checks"]), 23)
        self.assertEqual(sum(c["errors"] for c in report["checks"]), 16)
        self.assertEqual(sum(c["warnings"] for c in report["checks"]), 1)

        # Findings are JSON friendly dicts with the declared keys.
        finding = report["findings"][0]
        self.assertEqual(
            set(finding),
            {"severity", "rule", "check", "dataset", "row", "field", "value", "message"},
        )

        # Reconciliation block.
        recon = report["reconciliation"]
        self.assertEqual(recon["status"], "FAIL")
        self.assertEqual(recon["tolerance"], "0.01")
        self.assertEqual(len(recon["groups"]), 7)
        self.assertEqual(recon["totals"]["matched_groups"], 2)

    def test_report_is_json_serializable(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        text = json.dumps(report)
        self.assertEqual(json.loads(text), report)

    def test_report_with_fixed_timestamp_is_reproducible(self):
        first = build_report(validate(FAILING_TRADES, FAILING_SUMMARY), generated_at=self.FIXED_TIME)
        second = build_report(validate(FAILING_TRADES, FAILING_SUMMARY), generated_at=self.FIXED_TIME)
        self.assertEqual(first, second)
        self.assertEqual(render_markdown(first), render_markdown(second))

    def test_naive_timestamp_is_treated_as_utc(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        report = build_report(result, generated_at=datetime(2026, 1, 2, 3, 4, 5))
        self.assertEqual(report["generated_at_utc"], "2026-01-02T03:04:05Z")

    def test_write_reports_creates_both_files(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        out_dir = self.tmp / "out" / "nested"
        paths = write_reports(report, out_dir)
        self.assertTrue(paths["json"].is_file())
        self.assertTrue(paths["markdown"].is_file())
        self.assertEqual(paths["json"].name, "audit_report.json")
        self.assertEqual(paths["markdown"].name, "audit_report.md")
        self.assertEqual(json.loads(paths["json"].read_text(encoding="utf-8")), report)

    def test_markdown_report_contains_evidence_sections(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        markdown = render_markdown(report)

        for heading in (
            "# Regulatory Data Quality Audit Report",
            "## 1. Inputs and Integrity Fingerprints",
            "## 2. Validation Parameters",
            "## 3. Check Results",
            "## 4. Reconciliation Detail",
            "## 5. Findings",
            "## 6. Error Rows",
            "## 7. Attestation",
        ):
            self.assertIn(heading, markdown)

        self.assertIn("2026-12-18T12:00:00Z", markdown)
        self.assertIn("`FAIL`", markdown)
        self.assertIn(report["inputs"][0]["sha256"], markdown)
        self.assertIn("RECON_NOTIONAL_MISMATCH", markdown)
        self.assertIn("| trades | 4 | notional_amount |", markdown)
        self.assertIn("**trades:** rows 4, 5, 9, 10, 11, 12, 13, 14, 15, 16, 18", markdown)
        self.assertIn("**summary:** none", markdown)
        # 17 findings in the table.
        self.assertIn("| 17 | ERROR | RECON_NOTIONAL_MISMATCH |", markdown)

    def test_markdown_pass_report_states_no_findings(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        markdown = render_markdown(report)
        self.assertIn("`PASS`", markdown)
        self.assertIn("No findings.", markdown)
        self.assertIn("7 matched, 0 unmatched", markdown)

    def test_markdown_escapes_pipe_characters_in_cells(self):
        result = self.run_pair(
            [trade_row(currency="US|D")], [summary_row()]
        )
        report = build_report(result, generated_at=self.FIXED_TIME)
        markdown = render_markdown(report)
        self.assertIn("US\\|D", markdown)
        self.assertNotIn("| US|D |", markdown)


# ==========================================================================
# 10. Command-line interface
# ==========================================================================


class CliTests(RegcheckTestCase):
    def invoke(self, argv):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli_main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_clean_sample_exits_zero_and_writes_reports(self):
        out_dir = self.tmp / "out_clean"
        code, stdout, _stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir),
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("Overall status: PASS", stdout)
        self.assertIn("reconciliation: 7/7 groups matched", stdout)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["overall_status"], "PASS")
        self.assertTrue((out_dir / "audit_report.md").is_file())

    def test_failing_sample_exits_one(self):
        out_dir = self.tmp / "out_failing"
        code, stdout, _stderr = self.invoke(
            [
                "--trades",
                str(FAILING_TRADES),
                "--summary",
                str(FAILING_SUMMARY),
                "--out-dir",
                str(out_dir),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("Overall status: FAIL", stdout)
        self.assertIn("... and 7 more", stdout)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(report["counts"]["errors"], 16)

    def test_missing_input_file_exits_two(self):
        code, _stdout, stderr = self.invoke(
            [
                "--trades",
                str(self.tmp / "missing.csv"),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(self.tmp / "out"),
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("regcheck: error:", stderr)

    def test_invalid_threshold_configuration_exits_two(self):
        code, _stdout, stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(self.tmp / "out"),
                "--date-from",
                "2030-01-01",
                "--date-to",
                "2020-01-01",
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("invalid configuration", stderr)

    def test_bad_decimal_argument_exits_two(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stderr(io.StringIO()):
            cli_main(
                [
                    "--trades",
                    str(CLEAN_TRADES),
                    "--summary",
                    str(CLEAN_SUMMARY),
                    "--max-notional",
                    "abc",
                ]
            )
        self.assertEqual(ctx.exception.code, 2)

    def test_fail_on_warning_flag(self):
        trades = self.write_csv(
            "trades.csv", TRADE_HEADER, [trade_row(net_amount="100.123")]
        )
        summary = self.write_csv(
            "summary.csv", SUMMARY_HEADER, [summary_row(total_net_amount="100.12")]
        )
        base_args = [
            "--trades",
            str(trades),
            "--summary",
            str(summary),
            "--out-dir",
            str(self.tmp / "out_warn"),
        ]

        code, stdout, _ = self.invoke(base_args)
        self.assertEqual(code, 0)
        self.assertIn("Overall status: PASS_WITH_WARNINGS", stdout)

        code, _stdout, _ = self.invoke(base_args + ["--fail-on-warning"])
        self.assertEqual(code, 1)

    def test_timestamp_override_is_written_to_reports(self):
        out_dir = self.tmp / "out_ts"
        code, _stdout, _stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir),
                "--timestamp",
                "2026-01-02T03:04:05Z",
            ]
        )
        self.assertEqual(code, 0)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["generated_at_utc"], "2026-01-02T03:04:05Z")

    def test_quiet_suppresses_console_output(self):
        out_dir = self.tmp / "out_quiet"
        code, stdout, stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir),
                "--quiet",
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")
        self.assertTrue((out_dir / "audit_report.md").is_file())

    def test_custom_thresholds_via_cli(self):
        trades = self.write_csv(
            "trades.csv", TRADE_HEADER, [trade_row(notional_amount="500000.00")]
        )
        summary = self.write_csv(
            "summary.csv",
            SUMMARY_HEADER,
            [summary_row(total_notional="500000.00")],
        )
        out_dir = self.tmp / "out_threshold"
        code, stdout, _ = self.invoke(
            [
                "--trades",
                str(trades),
                "--summary",
                str(summary),
                "--out-dir",
                str(out_dir),
                "--max-notional",
                "100000",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("AMOUNT_THRESHOLD_EXCEEDED", stdout)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["parameters"]["max_notional"], "100000")

    def test_allowed_currencies_via_cli(self):
        out_dir = self.tmp / "out_currencies"
        code, stdout, _ = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir),
                "--allowed-currencies",
                "USD,EUR",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("CURRENCY_INVALID", stdout)

    def test_version_flag(self):
        stdout = io.StringIO()
        with self.assertRaises(SystemExit) as ctx, redirect_stdout(stdout):
            cli_main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("regcheck 1.2.0", stdout.getvalue())

    def test_module_entry_point_runs_as_subprocess(self):
        out_dir = self.tmp / "out_subprocess"
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "regcheck",
                "--trades",
                "sample_data/trades.csv",
                "--summary",
                "sample_data/summary.csv",
                "--out-dir",
                str(out_dir),
            ],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Overall status: PASS", completed.stdout)
        self.assertTrue((out_dir / "audit_report.json").is_file())
        self.assertTrue((out_dir / "audit_report.md").is_file())


# ==========================================================================
# 11. External configuration profiles (--config)
# ==========================================================================


class ConfigProfileTests(RegcheckTestCase):
    def invoke(self, argv):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli_main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def write_config(self, payload):
        path = self.tmp / "profile.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_empty_profile_equals_default_config(self):
        path = self.write_config({})
        self.assertEqual(load_config_file(path).to_dict(), ValidationConfig().to_dict())
        self.assertEqual(parse_config_text("{}"), ValidationConfig())

    def test_config_from_dict_round_trip(self):
        config = ValidationConfig(
            date_from=date(2026, 1, 1),
            date_to=date(2026, 12, 31),
            min_notional=Decimal("1.00"),
            max_notional=Decimal("500000"),
            max_abs_net_amount=Decimal("25000"),
            allowed_currencies=frozenset({"USD", "KRW"}),
            allowed_instruments=frozenset({"IRS"}),
            allowed_statuses=frozenset({"ACTIVE"}),
            excluded_statuses=frozenset(),
            reconciliation_tolerance=Decimal("0.50"),
            max_decimal_places=3,
        )
        self.assertEqual(ValidationConfig.from_dict(config.to_dict()), config)
        self.assertEqual(ValidationConfig.from_dict({}), ValidationConfig())

    def test_profile_via_cli_injects_thresholds_and_tolerance(self):
        config_path = self.write_config(
            {
                "max_notional": "500000",
                "allowed_currencies": ["USD"],
                "reconciliation_tolerance": "0.50",
            }
        )
        trades = self.write_csv(
            "trades.csv",
            TRADE_HEADER,
            [trade_row(currency="USD", notional_amount="600000.00", net_amount="10.00")],
        )
        summary = self.write_csv(
            "summary.csv",
            SUMMARY_HEADER,
            [summary_row(currency="USD", total_notional="600000.00", total_net_amount="10.00")],
        )
        out_dir = self.tmp / "out_profile"
        code, stdout, _stderr = self.invoke(
            [
                "--trades",
                str(trades),
                "--summary",
                str(summary),
                "--out-dir",
                str(out_dir),
                "--config",
                str(config_path),
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("AMOUNT_THRESHOLD_EXCEEDED", stdout)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["parameters"]["max_notional"], "500000")
        self.assertEqual(report["parameters"]["allowed_currencies"], ["USD"])
        self.assertEqual(report["parameters"]["reconciliation_tolerance"], "0.50")

    def test_cli_flag_overrides_profile_value(self):
        config_path = self.write_config({"max_notional": "500000"})
        trades = self.write_csv(
            "trades.csv",
            TRADE_HEADER,
            [trade_row(currency="USD", notional_amount="600000.00", net_amount="10.00")],
        )
        summary = self.write_csv(
            "summary.csv",
            SUMMARY_HEADER,
            [summary_row(currency="USD", total_notional="600000.00", total_net_amount="10.00")],
        )
        out_dir = self.tmp / "out_override"
        code, _stdout, _stderr = self.invoke(
            [
                "--trades",
                str(trades),
                "--summary",
                str(summary),
                "--out-dir",
                str(out_dir),
                "--config",
                str(config_path),
                "--max-notional",
                "10000000",
            ]
        )
        self.assertEqual(code, 0)
        report = json.loads((out_dir / "audit_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["parameters"]["max_notional"], "10000000")

    def test_profile_without_config_is_identity(self):
        # Same result with and without an empty profile file.
        out_plain = self.tmp / "out_plain"
        out_profile = self.tmp / "out_profile_empty"
        config_path = self.write_config({})
        base = [
            "--trades",
            str(CLEAN_TRADES),
            "--summary",
            str(CLEAN_SUMMARY),
            "--timestamp",
            "2026-01-02T03:04:05Z",
        ]
        code1, _out1, _err1 = self.invoke(base + ["--out-dir", str(out_plain), "--quiet"])
        code2, _out2, _err2 = self.invoke(
            base + ["--out-dir", str(out_profile), "--config", str(config_path), "--quiet"]
        )
        self.assertEqual((code1, code2), (0, 0))
        report_plain = json.loads((out_plain / "audit_report.json").read_text(encoding="utf-8"))
        report_profile = json.loads(
            (out_profile / "audit_report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(report_plain, report_profile)

    def test_new_cli_domain_and_precision_flags(self):
        out_dir = self.tmp / "out_new_flags"
        code, stdout, _stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir),
                "--max-decimal-places",
                "1",
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("Overall status: PASS_WITH_WARNINGS", stdout)

        out_dir2 = self.tmp / "out_empty_excluded"
        code, stdout, _stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(out_dir2),
                "--excluded-statuses",
                "",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("RECON_COUNT_MISMATCH", stdout)

    def test_invalid_profiles_are_rejected(self):
        cases = [
            {"unknown_key": 1},
            {"date_from": "2026/01/01"},
            {"min_notional": "NaN"},
            {"allowed_currencies": []},
            {"allowed_currencies": "USD,EUR"},
            {"reconciliation_tolerance": "-1"},
            {"max_decimal_places": -1},
            {"date_from": "2030-01-01", "date_to": "2020-01-01"},
            {"min_notional": "100", "max_notional": "10"},
            {"allowed_statuses": [""]},
            {"max_abs_net_amount": True},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ConfigError):
                    ValidationConfig.from_dict(payload)

    def test_malformed_config_files_exit_two(self):
        bad_json = self.write_raw("bad_profile.json", "{not json")
        non_object = self.write_raw("list_profile.json", "[1, 2]")
        for path in (bad_json, non_object, self.tmp / "missing.json"):
            code, _stdout, stderr = self.invoke(
                [
                    "--trades",
                    str(CLEAN_TRADES),
                    "--summary",
                    str(CLEAN_SUMMARY),
                    "--out-dir",
                    str(self.tmp / "out_bad_cfg"),
                    "--config",
                    str(path),
                ]
            )
            self.assertEqual(code, 2)
            self.assertIn("regcheck: error: invalid configuration", stderr)

    def test_unknown_profile_key_via_cli_exits_two(self):
        path = self.write_config({"max_notional": "10", "bogus": 1})
        code, _stdout, stderr = self.invoke(
            [
                "--trades",
                str(CLEAN_TRADES),
                "--summary",
                str(CLEAN_SUMMARY),
                "--out-dir",
                str(self.tmp / "out_unknown"),
                "--config",
                str(path),
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("unknown configuration key", stderr)


# ==========================================================================
# 11b. Shipped regulatory configuration profiles (configs/*.json)
# ==========================================================================


CONFIG_DIR = PROJECT_ROOT / "configs"
REGULATORY_PROFILES = (
    "otc_trade_reporting.json",
    "ifrs9_ledger_recon.json",
    "internal_control_sox.json",
)


class RegulatoryProfileTests(RegcheckTestCase):
    """The three shipped regulatory profiles load, enforce and run via --config."""

    def invoke(self, argv):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli_main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def profile_path(self, name):
        return CONFIG_DIR / name

    def test_shipped_profile_set_is_exactly_the_three_regulatory_profiles(self):
        shipped = sorted(path.name for path in CONFIG_DIR.glob("*.json"))
        self.assertEqual(shipped, sorted(REGULATORY_PROFILES))

    def test_every_profile_loads_into_validation_config_without_error(self):
        for name in REGULATORY_PROFILES:
            with self.subTest(profile=name):
                path = self.profile_path(name)
                config = load_config_file(path)
                self.assertIsInstance(config, ValidationConfig)
                self.assertEqual(ValidationConfig.from_dict(config.to_dict()), config)
                text = path.read_text(encoding="utf-8")
                self.assertEqual(parse_config_text(text), config)
                # A full explicit profile: every schema key present and nothing else.
                payload = json.loads(text)
                self.assertEqual(set(payload), set(ValidationConfig().to_dict()))

    def test_otc_reporting_profile_is_strict_on_domains_and_scale(self):
        config = load_config_file(self.profile_path("otc_trade_reporting.json"))
        defaults = ValidationConfig()
        self.assertEqual(config.max_decimal_places, 2)
        self.assertEqual(config.reconciliation_tolerance, Decimal("0.01"))
        self.assertTrue(config.allowed_currencies < defaults.allowed_currencies)
        self.assertNotIn("CNY", config.allowed_currencies)
        self.assertNotIn("HKD", config.allowed_currencies)
        self.assertEqual(
            config.allowed_instruments,
            frozenset({"CDS", "FX_FORWARD", "FX_SWAP", "IRS"}),
        )
        self.assertNotIn("BOND", config.allowed_instruments)
        self.assertEqual(config.min_notional, Decimal("100000.00"))
        self.assertEqual(config.max_notional, Decimal("10000000000.00"))

    def test_ifrs9_profile_requires_zero_tolerance_tie_out(self):
        config = load_config_file(self.profile_path("ifrs9_ledger_recon.json"))
        self.assertEqual(config.reconciliation_tolerance, Decimal("0.00"))
        self.assertEqual(config.max_decimal_places, 2)
        self.assertEqual(config.allowed_currencies, ValidationConfig().allowed_currencies)
        self.assertEqual(config.allowed_instruments, ValidationConfig().allowed_instruments)

    def test_sox_profile_tightens_thresholds_and_tolerance(self):
        config = load_config_file(self.profile_path("internal_control_sox.json"))
        defaults = ValidationConfig()
        self.assertEqual(config.reconciliation_tolerance, Decimal("0.00"))
        self.assertLess(config.max_notional, defaults.max_notional)
        self.assertLess(config.max_abs_net_amount, defaults.max_abs_net_amount)
        self.assertGreater(config.min_notional, defaults.min_notional)
        self.assertEqual(config.max_decimal_places, 2)

    def test_every_profile_runs_via_cli_on_clean_and_failing_samples(self):
        for name in REGULATORY_PROFILES:
            with self.subTest(profile=name):
                config_path = self.profile_path(name)
                clean_out = self.tmp / f"out_{name}_clean"
                code, stdout, stderr = self.invoke(
                    [
                        "--trades",
                        str(CLEAN_TRADES),
                        "--summary",
                        str(CLEAN_SUMMARY),
                        "--config",
                        str(config_path),
                        "--out-dir",
                        str(clean_out),
                        "--timestamp",
                        "2026-01-02T03:04:05Z",
                        "--quiet",
                    ]
                )
                self.assertEqual(code, 0, stderr + stdout)
                report = json.loads(
                    (clean_out / "audit_report.json").read_text(encoding="utf-8")
                )
                self.assertEqual(report["overall_status"], "PASS")
                self.assertEqual(
                    report["parameters"], load_config_file(config_path).to_dict()
                )
                verify_code, verify_out, _verify_err = self.invoke(
                    ["--verify-report", str(clean_out / "audit_report.json")]
                )
                self.assertEqual(verify_code, 0)
                self.assertIn("Integrity: VALID", verify_out)

                failing_out = self.tmp / f"out_{name}_failing"
                code, _stdout, _stderr = self.invoke(
                    [
                        "--trades",
                        str(FAILING_TRADES),
                        "--summary",
                        str(FAILING_SUMMARY),
                        "--config",
                        str(config_path),
                        "--out-dir",
                        str(failing_out),
                        "--quiet",
                    ]
                )
                self.assertEqual(code, 1)
                failing_report = json.loads(
                    (failing_out / "audit_report.json").read_text(encoding="utf-8")
                )
                self.assertEqual(failing_report["overall_status"], "FAIL")

    def test_ifrs9_zero_tolerance_flags_one_cent_break_that_default_tolerance_accepts(self):
        trades = [trade_row(notional_amount="1000000.00", net_amount="100.00")]
        summary = [summary_row(total_notional="1000000.01", total_net_amount="100.00")]
        default_result = self.run_pair(trades, summary)
        # Difference 0.01 is equal to the default tolerance and passes.
        self.assertEqual(default_result.status, "PASS")
        profile = load_config_file(self.profile_path("ifrs9_ledger_recon.json"))
        strict_result = self.run_pair(trades, summary, profile)
        self.assertEqual(strict_result.status, "FAIL")
        findings = self.findings_for(strict_result, "RECON_NOTIONAL_MISMATCH")
        self.assertEqual(len(findings), 1)
        self.assertIn("tolerance 0.00", findings[0].message)

    def test_otc_profile_rejects_instrument_and_currency_outside_its_allow_list(self):
        profile = load_config_file(self.profile_path("otc_trade_reporting.json"))
        bond_trade = trade_row(
            instrument_type="BOND",
            currency="USD",
            notional_amount="1000000.00",
            net_amount="10.00",
        )
        bond_summary = summary_row(
            currency="USD", total_notional="1000000.00", total_net_amount="10.00"
        )
        self.assertEqual(self.run_pair([bond_trade], [bond_summary]).status, "PASS")
        result = self.run_pair([bond_trade], [bond_summary], profile)
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(len(self.findings_for(result, "INSTRUMENT_INVALID")), 1)

        cny_trade = trade_row(
            currency="CNY",
            instrument_type="IRS",
            notional_amount="1000000.00",
            net_amount="10.00",
        )
        cny_summary = summary_row(
            currency="CNY", total_notional="1000000.00", total_net_amount="10.00"
        )
        self.assertEqual(self.run_pair([cny_trade], [cny_summary]).status, "PASS")
        result = self.run_pair([cny_trade], [cny_summary], profile)
        self.assertEqual(result.status, "FAIL")
        currency_findings = self.findings_for(result, "CURRENCY_INVALID")
        self.assertEqual(
            {finding.dataset for finding in currency_findings},
            {"trades", "summary"},
        )

    def test_sox_profile_flags_amounts_above_its_tightened_caps(self):
        profile = load_config_file(self.profile_path("internal_control_sox.json"))
        big_notional_trade = trade_row(
            notional_amount="8500000000.00", net_amount="100.00"
        )
        big_notional_summary = summary_row(
            total_notional="8500000000.00", total_net_amount="100.00"
        )
        self.assertEqual(
            self.run_pair([big_notional_trade], [big_notional_summary]).status, "PASS"
        )
        result = self.run_pair([big_notional_trade], [big_notional_summary], profile)
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(len(self.findings_for(result, "AMOUNT_THRESHOLD_EXCEEDED")), 1)

        big_net_trade = trade_row(
            notional_amount="1000000.00", net_amount="26000000.00"
        )
        big_net_summary = summary_row(
            total_notional="1000000.00", total_net_amount="26000000.00"
        )
        self.assertEqual(self.run_pair([big_net_trade], [big_net_summary]).status, "PASS")
        result = self.run_pair([big_net_trade], [big_net_summary], profile)
        self.assertEqual(result.status, "FAIL")
        self.assertEqual(
            len(self.findings_for(result, "NET_AMOUNT_THRESHOLD_EXCEEDED")), 1
        )


# ==========================================================================
# 12. Declarative rule engine registry
# ==========================================================================


class RuleEngineTests(RegcheckTestCase):
    def test_registry_covers_catalog_exactly(self):
        self.assertEqual(registered_rule_ids(), frozenset(RULE_CATALOG))
        self.assertEqual(len(RULE_CATALOG), 23)

    def test_all_registered_rules_implement_protocols(self):
        for registry in (
            TRADE_DATASET_RULES,
            SUMMARY_DATASET_RULES,
            TRADE_ROW_RULES,
            SUMMARY_ROW_RULES,
        ):
            for rule in registry:
                self.assertIsInstance(rule, Rule)
        for rule in RECONCILIATION_RULES:
            self.assertIsInstance(rule, ReconciliationRule)

    def test_definitions_match_catalog_metadata(self):
        self.assertEqual(
            [definition.rule_id for definition in RULE_DEFINITIONS],
            list(RULE_CATALOG),
        )
        for definition in RULE_DEFINITIONS:
            self.assertIs(RULE_REGISTRY[definition.rule_id], definition)
            meta = RULE_CATALOG[definition.rule_id]
            self.assertEqual(meta["check"], definition.check)
            self.assertEqual(meta["severity"], definition.severity)
            self.assertEqual(meta["description"], definition.description)

    def test_rule_ids_unique(self):
        ids = [definition.rule_id for definition in RULE_DEFINITIONS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_check_group_has_at_least_one_rule(self):
        from regcheck.validator import CHECK_GROUPS

        check_ids = {group_id for group_id, _title in CHECK_GROUPS}
        catalog_checks = {meta["check"] for meta in RULE_CATALOG.values()}
        self.assertEqual(check_ids, catalog_checks)


# ==========================================================================
# 13. Exact decimal policy
# ==========================================================================


class DecimalPolicyTests(RegcheckTestCase):
    def test_working_decimal_context_precision(self):
        self.assertEqual(DECIMAL_PRECISION, 50)
        self.assertEqual(DECIMAL_CONTEXT.prec, 50)

    def test_quantize_decimal_half_up_policy(self):
        self.assertEqual(quantize_decimal(Decimal("2.345"), 2), Decimal("2.35"))
        self.assertEqual(quantize_decimal(Decimal("-2.345"), 2), Decimal("-2.35"))
        self.assertEqual(quantize_decimal(Decimal("2.344"), 2), Decimal("2.34"))
        with self.assertRaises(ValueError):
            quantize_decimal(Decimal("1"), -1)

    def test_float_values_convert_through_decimal_string(self):
        self.assertEqual(_parse_decimal(0.1), Decimal("0.1"))
        self.assertEqual(_parse_decimal(0.1) + _parse_decimal(0.2), Decimal("0.3"))
        self.assertEqual(_parse_decimal(True), None)
        self.assertEqual(_parse_decimal(float("nan")), None)
        self.assertEqual(_parse_decimal(float("inf")), None)

    def test_large_sum_uses_50_digit_context_exactly(self):
        big = "100000000000000000000000000000000000000.01"  # 1e38 + 0.01 (41 digits)
        total = "300000000000000000000000000000000000000.03"
        config = ValidationConfig(
            max_notional=Decimal("1e45"),
            max_abs_net_amount=Decimal("1e45"),
            reconciliation_tolerance=Decimal("0"),
        )
        trades = [
            trade_row(trade_id="TR-1", notional_amount=big, net_amount="0.00"),
            trade_row(trade_id="TR-2", notional_amount=big, net_amount="0.00"),
            trade_row(trade_id="TR-3", notional_amount=big, net_amount="0.00"),
        ]
        summary = [
            summary_row(
                trade_count="3", total_notional=total, total_net_amount="0.00"
            )
        ]
        result = self.run_pair(trades, summary, config)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.reconciliation.totals["notional_difference"], "0.00")
        self.assertEqual(result.reconciliation.totals["ledger_total_notional"], total)

    def test_json_numbers_are_decoded_to_exact_decimals(self):
        trades_text = json.dumps(
            [
                {
                    "trade_id": "TR-J1",
                    "trade_date": "2026-01-05",
                    "portfolio": "RATES-KRW",
                    "instrument_type": "IRS",
                    "currency": "KRW",
                    "notional_amount": "1000000.00",
                    "net_amount": 0.1,
                    "counterparty_id": "CP-1",
                    "status": "ACTIVE",
                },
                {
                    "trade_id": "TR-J2",
                    "trade_date": "2026-01-06",
                    "portfolio": "RATES-KRW",
                    "instrument_type": "IRS",
                    "currency": "KRW",
                    "notional_amount": "1000000.00",
                    "net_amount": 0.2,
                    "counterparty_id": "CP-2",
                    "status": "ACTIVE",
                },
            ]
        )
        summary_text = json.dumps(
            [
                {
                    "portfolio": "RATES-KRW",
                    "currency": "KRW",
                    "trade_count": 2,
                    "total_notional": "2000000.00",
                    "total_net_amount": "0.30",
                }
            ]
        )
        trades = self.write_raw("trades.json", trades_text)
        summary = self.write_raw("summary.json", summary_text)
        config = ValidationConfig(reconciliation_tolerance=Decimal("0"))
        result = validate(trades, summary, config)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.reconciliation.totals["net_difference"], "0.00")


# ==========================================================================
# 14. Report integrity hash and --verify-report
# ==========================================================================


class ReportIntegrityTests(RegcheckTestCase):
    FIXED_TIME = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)

    def test_report_contains_deterministic_sha256(self):
        result = validate(FAILING_TRADES, FAILING_SUMMARY)
        first = build_report(result, generated_at=self.FIXED_TIME)
        second = build_report(result, generated_at=self.FIXED_TIME)
        self.assertEqual(first[REPORT_HASH_FIELD], second[REPORT_HASH_FIELD])
        self.assertRegex(first[REPORT_HASH_FIELD], r"^[0-9a-f]{64}$")
        self.assertEqual(first[REPORT_HASH_FIELD], compute_report_sha256(first))
        self.assertTrue(verify_report_dict(first).valid)

    def test_markdown_attestation_includes_report_hash(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        markdown = render_markdown(report)
        self.assertIn(report[REPORT_HASH_FIELD], markdown)
        self.assertIn("report_sha256", markdown)
        self.assertIn("--verify-report", markdown)

    def test_input_fingerprint_cross_check_statuses(self):
        result = validate(CLEAN_TRADES, CLEAN_SUMMARY)
        report = build_report(result, generated_at=self.FIXED_TIME)
        # Resolve relative sample paths against the project root.
        verification = verify_report_dict(report, check_inputs=True, base_dir=PROJECT_ROOT)
        self.assertTrue(verification.valid)
        self.assertEqual([c.status for c in verification.inputs], ["MATCH", "MATCH"])

    def test_cli_verify_report_round_trip_and_tamper(self):
        out_dir = self.tmp / "out_verify"
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = cli_main(
                [
                    "--trades",
                    str(CLEAN_TRADES),
                    "--summary",
                    str(CLEAN_SUMMARY),
                    "--out-dir",
                    str(out_dir),
                    "--timestamp",
                    "2026-12-18T12:00:00Z",
                    "--quiet",
                ]
            )
        self.assertEqual(code, 0)
        report_path = out_dir / "audit_report.json"
        verification = verify_report_file(report_path, check_inputs=True)
        self.assertTrue(verification.valid)

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = cli_main(["--verify-report", str(report_path)])
        self.assertEqual(code, 0)
        self.assertIn("Integrity: VALID", stdout.getvalue())

        payload = json.loads(report_path.read_text(encoding="utf-8"))
        payload["reconciliation"]["totals"]["ledger_total_notional"] = "1.00"
        report_path.write_text(json.dumps(payload), encoding="utf-8")
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = cli_main(["--verify-report", str(report_path)])
        self.assertEqual(code, 1)
        self.assertIn("Integrity: INVALID", stdout.getvalue())

    def test_verify_report_missing_trades_without_verify_flag_exits_two(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli_main(["--summary", str(CLEAN_SUMMARY)])
        self.assertEqual(code, 2)
        self.assertIn("regcheck: error:", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
