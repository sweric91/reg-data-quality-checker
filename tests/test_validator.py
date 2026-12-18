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
from regcheck.report import (  # noqa: E402
    build_report,
    render_markdown,
    write_reports,
)
from regcheck.validator import (  # noqa: E402
    InputError,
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
        self.assertEqual(report["tool"], {"name": "regcheck", "version": "1.0.0"})
        self.assertEqual(report["report_schema_version"], "1.0")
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
        self.assertIn("regcheck 1.0.0", stdout.getvalue())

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


if __name__ == "__main__":
    unittest.main()
