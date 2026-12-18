"""Property-based and fuzz tests for regcheck (stdlib unittest only).

Run from the repository root:
    python3 -m unittest discover -s tests -v

Properties covered:
1. Permutation invariance of validation and reconciliation.
2. Conservation laws under trade split / merge and across group totals.
3. Tamper detection for the report_sha256 integrity hash.
4. Random malformed-input fuzzing: no crashes, catalogue-consistent findings,
   deterministic output, JSON-serializable float-free reports.

All randomized generators use fixed seeds so failures are reproducible.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from regcheck.cli import main as cli_main  # noqa: E402
from regcheck.models import (  # noqa: E402
    SUMMARY_REQUIRED_COLUMNS,
    TRADE_REQUIRED_COLUMNS,
    ValidationConfig,
)
from regcheck.report import (  # noqa: E402
    REPORT_HASH_FIELD,
    build_report,
    compute_report_sha256,
    verify_report_dict,
)
from regcheck.rules import RULE_CATALOG  # noqa: E402
from regcheck.validator import validate  # noqa: E402

FIXED_TIME = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)

TRADE_HEADER = list(TRADE_REQUIRED_COLUMNS)
SUMMARY_HEADER = list(SUMMARY_REQUIRED_COLUMNS)


class PropertyTestBase(unittest.TestCase):
    """Temp-dir and CSV/JSON writing helpers shared by property tests."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._serial = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _next_path(self, suffix: str) -> Path:
        self._serial += 1
        return self.tmp / f"ds_{self._serial}{suffix}"

    def write_csv(self, header: list[str], rows: list[Mapping[str, Any]]) -> Path:
        path = self._next_path(".csv")
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({column: row.get(column, "") for column in header})
        return path

    def write_json(self, payload: Any) -> Path:
        path = self._next_path(".json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def run_pair(
        self,
        trades: list[Mapping[str, Any]],
        summary: list[Mapping[str, Any]],
        header: list[str] | None = None,
        summary_header: list[str] | None = None,
    ) -> Any:
        trades_path = self.write_csv(header or TRADE_HEADER, trades)
        summary_path = self.write_csv(summary_header or SUMMARY_HEADER, summary)
        return validate(trades_path, summary_path)

    @staticmethod
    def normalize_findings(result: Any) -> list[tuple[Any, ...]]:
        """Findings as a sorted multiset ignoring row numbers."""

        return sorted(
            (
                f.rule,
                f.check,
                f.severity,
                f.dataset,
                f.field,
                f.value,
                f.message,
            )
            for f in result.findings
        )


# --------------------------------------------------------------------------
# Data generators
# --------------------------------------------------------------------------


def build_trade(
    idx: int,
    *,
    portfolio: str = "RATES-KRW",
    currency: str = "KRW",
    instrument_type: str = "IRS",
    notional: str = "1000000.00",
    net: str = "100.00",
    status: str = "ACTIVE",
    trade_date: str = "2026-01-05",
) -> dict[str, str]:
    return {
        "trade_id": f"TR-P-{idx:05d}",
        "trade_date": trade_date,
        "portfolio": portfolio,
        "instrument_type": instrument_type,
        "currency": currency,
        "notional_amount": notional,
        "net_amount": net,
        "counterparty_id": f"CP-{idx % 17:03d}",
        "status": status,
    }


def summarize(trades: Iterable[Mapping[str, str]]) -> list[dict[str, str]]:
    """Build a matching summary from eligible (non-CANCELLED) valid trades."""

    buckets: dict[tuple[str, str], list[Any]] = {}
    for trade in trades:
        if trade["status"] in ("CANCELLED",):
            continue
        key = (trade["portfolio"], trade["currency"])
        bucket = buckets.setdefault(key, [0, Decimal("0"), Decimal("0")])
        bucket[0] += 1
        bucket[1] += Decimal(trade["notional_amount"])
        bucket[2] += Decimal(trade["net_amount"])
    return [
        {
            "portfolio": portfolio,
            "currency": currency,
            "trade_count": str(values[0]),
            "total_notional": format(values[1], "f"),
            "total_net_amount": format(values[2], "f"),
        }
        for (portfolio, currency), values in sorted(buckets.items())
    ]


def make_valid_trades(rng: random.Random, count: int) -> list[dict[str, str]]:
    groups = [
        ("RATES-KRW", "KRW", "IRS"),
        ("RATES-USD", "USD", "IRS"),
        ("FX-G10", "EUR", "FX_FORWARD"),
        ("FX-G10", "USD", "FX_SWAP"),
        ("CREDIT-APAC", "USD", "CDS"),
    ]
    trades: list[dict[str, str]] = []
    for idx in range(count):
        portfolio, currency, instrument = rng.choice(groups)
        notional_units = rng.randint(100_000, 50_000_000)
        net_cents = rng.randint(-50_000, 50_000)
        status = rng.choices(
            ["ACTIVE", "MATURED", "CANCELLED"], weights=[75, 20, 5], k=1
        )[0]
        trades.append(
            build_trade(
                idx,
                portfolio=portfolio,
                currency=currency,
                instrument_type=instrument,
                notional=f"{Decimal(notional_units) / Decimal(100):.2f}",
                net=f"{Decimal(net_cents) / Decimal(100):.2f}",
                status=status,
                trade_date=f"2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}",
            )
        )
    return trades


# ==========================================================================
# 1. Permutation invariance
# ==========================================================================


class PermutationInvarianceTests(PropertyTestBase):
    def _assert_permutation_invariant(self, trades: list[dict[str, str]]) -> None:
        summary = summarize(trades)
        baseline = self.run_pair(trades, summary)
        baseline_recon = baseline.reconciliation.to_dict()
        baseline_findings = self.normalize_findings(baseline)
        baseline_error_rows = sorted(
            [len([f for f in baseline.findings if f.row is not None and f.severity == "ERROR"])]
        )

        for seed in range(1, 9):
            rng = random.Random(seed)
            shuffled_trades = [dict(t) for t in trades]
            shuffled_summary = [dict(s) for s in summary]
            rng.shuffle(shuffled_trades)
            rng.shuffle(shuffled_summary)
            result = self.run_pair(shuffled_trades, shuffled_summary)
            self.assertEqual(result.status, baseline.status)
            self.assertEqual(result.error_count, baseline.error_count)
            self.assertEqual(result.warning_count, baseline.warning_count)
            self.assertEqual(result.reconciliation.to_dict(), baseline_recon)
            self.assertEqual(self.normalize_findings(result), baseline_findings)
            self.assertEqual(
                sorted(
                    [
                        len(
                            [
                                f
                                for f in result.findings
                                if f.row is not None and f.severity == "ERROR"
                            ]
                        )
                    ]
                ),
                baseline_error_rows,
            )

    def test_clean_dataset_is_permutation_invariant(self) -> None:
        rng = random.Random(20261218)
        trades = make_valid_trades(rng, 24)
        result = self.run_pair(trades, summarize(trades))
        self.assertEqual(result.status, "PASS")
        self._assert_permutation_invariant(trades)

    def test_mixed_valid_and_invalid_rows_are_permutation_invariant(self) -> None:
        rng = random.Random(42)
        trades = make_valid_trades(rng, 30)
        # Compute the summary from the original valid rows, then corrupt several
        # rows in different ways (unique trade_ids are preserved).
        summary = summarize(trades)
        trades[2]["currency"] = "ZZZ"
        trades[5]["trade_date"] = "2026-13-40"
        trades[7]["notional_amount"] = "-5.00"
        trades[9]["net_amount"] = "999999999999.00"
        trades[11]["status"] = "SETTLED"
        trades[13]["instrument_type"] = "SWAP"
        trades[15]["counterparty_id"] = ""
        trades[17]["notional_amount"] = "1234.567"
        if summary:
            mutated_summary = [dict(s) for s in summary]
            mutated_summary[0]["total_notional"] = "1.00"
            baseline = self.run_pair(trades, mutated_summary)
            self.assertIn("FAIL", baseline.status)
            for seed in range(1, 6):
                rng2 = random.Random(seed)
                shuffled_trades = [dict(t) for t in trades]
                shuffled_summary = [dict(s) for s in mutated_summary]
                rng2.shuffle(shuffled_trades)
                rng2.shuffle(shuffled_summary)
                result = self.run_pair(shuffled_trades, shuffled_summary)
                self.assertEqual(result.status, baseline.status)
                self.assertEqual(result.error_count, baseline.error_count)
                self.assertEqual(result.warning_count, baseline.warning_count)
                self.assertEqual(
                    result.reconciliation.to_dict(),
                    baseline.reconciliation.to_dict(),
                )
                self.assertEqual(
                    self.normalize_findings(result),
                    self.normalize_findings(baseline),
                )


# ==========================================================================
# 2. Conservation laws (split / merge and group-total conservation)
# ==========================================================================


class ConservationInvariantTests(PropertyTestBase):
    def test_split_and_merge_preserve_reconciliation_totals(self) -> None:
        rng = random.Random(7)
        for trial in range(25):
            total_units = rng.randint(10_000, 900_000_000)  # cents
            total = Decimal(total_units) / Decimal(100)
            part_a = Decimal(rng.randint(1, total_units - 1)) / Decimal(100)
            part_b = total - part_a
            if part_a < Decimal("0.01") or part_b < Decimal("0.01"):
                continue
            net_a = Decimal(rng.randint(-100_000, 100_000)) / Decimal(100)
            net_b = Decimal(rng.randint(-100_000, 100_000)) / Decimal(100)

            original = build_trade(
                1, notional=format(total, "f"), net=format(net_a + net_b, "f")
            )
            summary_one = [
                {
                    "portfolio": "RATES-KRW",
                    "currency": "KRW",
                    "trade_count": "1",
                    "total_notional": format(total, "f"),
                    "total_net_amount": format(net_a + net_b, "f"),
                }
            ]
            single = self.run_pair([original], summary_one)
            self.assertEqual(single.status, "PASS", f"trial {trial}")

            split_trades = [
                build_trade(
                    2, notional=format(part_a, "f"), net=format(net_a, "f")
                ),
                build_trade(
                    3, notional=format(part_b, "f"), net=format(net_b, "f")
                ),
            ]
            summary_two = [
                {
                    "portfolio": "RATES-KRW",
                    "currency": "KRW",
                    "trade_count": "2",
                    "total_notional": format(total, "f"),
                    "total_net_amount": format(net_a + net_b, "f"),
                }
            ]
            split = self.run_pair(split_trades, summary_two)
            self.assertEqual(split.status, "PASS", f"trial {trial}")
            self.assertEqual(
                Decimal(split.reconciliation.totals["ledger_total_notional"]),
                Decimal(single.reconciliation.totals["ledger_total_notional"]),
            )
            self.assertEqual(
                Decimal(split.reconciliation.totals["ledger_total_net_amount"]),
                Decimal(single.reconciliation.totals["ledger_total_net_amount"]),
            )
            self.assertEqual(split.reconciliation.totals["ledger_trade_count"], 2)

            merged_trade = build_trade(
                4, notional=format(total, "f"), net=format(net_a + net_b, "f")
            )
            merged = self.run_pair([merged_trade], summary_one)
            self.assertEqual(merged.status, "PASS", f"trial {trial}")
            self.assertEqual(
                Decimal(merged.reconciliation.totals["ledger_total_notional"]),
                Decimal(single.reconciliation.totals["ledger_total_notional"]),
            )
            self.assertEqual(merged.reconciliation.totals["ledger_trade_count"], 1)

    def test_group_totals_conserve_overall_totals(self) -> None:
        rng = random.Random(99)
        trades = make_valid_trades(rng, 40)
        summary = summarize(trades)
        # Inject two malformed rows so excluded-error accounting is exercised.
        trades[3]["notional_amount"] = "bad"
        trades[8]["status"] = "BOGUS"
        result = self.run_pair(trades, summary)
        totals = result.reconciliation.totals
        groups = result.reconciliation.groups

        self.assertEqual(
            sum(g["ledger_trade_count"] for g in groups),
            totals["ledger_trade_count"],
        )
        self.assertEqual(
            sum((Decimal(g["ledger_total_notional"]) for g in groups), Decimal("0")),
            Decimal(totals["ledger_total_notional"]),
        )
        self.assertEqual(
            sum((Decimal(g["ledger_total_net_amount"]) for g in groups), Decimal("0")),
            Decimal(totals["ledger_total_net_amount"]),
        )
        # Partition identity: every ledger row is either an error row, an
        # excluded-status row, or counted in the eligible ledger.
        self.assertEqual(
            totals["trade_rows_total"],
            totals["trade_rows_excluded_error"]
            + totals["trade_rows_excluded_status"]
            + totals["ledger_trade_count"],
        )
        # Every ledger group appears in the summary and vice versa.
        self.assertEqual(totals["ledger_groups"], totals["summary_groups"])
        self.assertEqual(
            totals["matched_groups"] + totals["mismatched_groups"],
            len(groups),
        )

    def test_decimal_split_identity_with_tenths_avoids_binary_float_noise(self) -> None:
        # 0.1 + 0.2 is exactly 0.3 in Decimal; with zero tolerance a binary
        # float implementation would report a phantom mismatch.
        config = ValidationConfig(reconciliation_tolerance=Decimal("0"))
        trades = [
            build_trade(1, notional="1000000.00", net="0.10"),
            build_trade(2, notional="1000000.00", net="0.20"),
        ]
        summary = [
            {
                "portfolio": "RATES-KRW",
                "currency": "KRW",
                "trade_count": "2",
                "total_notional": "2000000.00",
                "total_net_amount": "0.30",
            }
        ]
        trades_path = self.write_csv(TRADE_HEADER, trades)
        summary_path = self.write_csv(SUMMARY_HEADER, summary)
        result = validate(trades_path, summary_path, config)
        self.assertEqual(result.status, "PASS")
        self.assertEqual(result.reconciliation.totals["net_difference"], "0.00")


# ==========================================================================
# 3. Tampered report detection
# ==========================================================================


class TamperedReportDetectionTests(PropertyTestBase):
    def _build_sample_report(self) -> dict[str, Any]:
        trades = make_valid_trades(random.Random(5), 12)
        trades[1]["currency"] = "ZZZ"
        trades[4]["notional_amount"] = "0.00"
        result = self.run_pair(trades, summarize(trades))
        return build_report(result, generated_at=FIXED_TIME)

    def test_untampered_report_verifies(self) -> None:
        report = self._build_sample_report()
        self.assertEqual(report[REPORT_HASH_FIELD], compute_report_sha256(report))
        verification = verify_report_dict(report)
        self.assertTrue(verification.valid)
        self.assertEqual(verification.stored_sha256, report[REPORT_HASH_FIELD])
        self.assertEqual(verification.computed_sha256, report[REPORT_HASH_FIELD])

    def test_tampering_any_field_invalidates_the_report(self) -> None:
        report = self._build_sample_report()
        mutations: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
            ("overall_status", lambda r: r.__setitem__("overall_status", "PASS")),
            ("counts", lambda r: r["counts"].__setitem__("errors", 0)),
            (
                "finding_message",
                lambda r: r["findings"][0].__setitem__("message", "benign"),
            ),
            (
                "finding_removed",
                lambda r: r["findings"].pop(),
            ),
            (
                "input_sha256",
                lambda r: r["inputs"][0].__setitem__("sha256", "0" * 64),
            ),
            (
                "parameter",
                lambda r: r["parameters"].__setitem__("max_notional", "1"),
            ),
            (
                "reconciliation_total",
                lambda r: r["reconciliation"]["totals"].__setitem__(
                    "ledger_total_notional", "0"
                ),
            ),
            (
                "error_rows",
                lambda r: r["error_rows"].__setitem__("trades", []),
            ),
            ("extra_field", lambda r: r.__setitem__("injected", True)),
            (
                "stored_hash_corrupted",
                lambda r: r.__setitem__(
                    REPORT_HASH_FIELD, "f" * 64
                ),
            ),
            (
                "stored_hash_removed",
                lambda r: r.pop(REPORT_HASH_FIELD, None),
            ),
        ]
        for name, mutate in mutations:
            with self.subTest(mutation=name):
                tampered = copy.deepcopy(report)
                mutate(tampered)
                verification = verify_report_dict(tampered)
                self.assertFalse(
                    verification.valid,
                    f"{name} should be detected as tampered: {verification.reason}",
                )

    def test_random_leaf_tampering_is_always_detected(self) -> None:
        report = self._build_sample_report()
        leaves: list[tuple[Any, Any]] = []

        def collect(node: Any, path: tuple[Any, ...]) -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    if path == () and key == REPORT_HASH_FIELD:
                        continue
                    collect(value, path + (key,))
            elif isinstance(node, list):
                for idx, value in enumerate(node):
                    collect(value, path + (idx,))
            else:
                leaves.append((path, node))

        collect(report, ())
        rng = random.Random(1234)
        for _ in range(20):
            path, value = rng.choice(leaves)
            tampered = copy.deepcopy(report)
            parent: Any = tampered
            for key in path[:-1]:
                parent = parent[key]
            parent[path[-1]] = f"{value}tampered" if isinstance(value, str) else 1234567
            verification = verify_report_dict(tampered)
            self.assertFalse(verification.valid, f"tamper at {path} was not detected")

    def test_json_reformatting_does_not_break_validity(self) -> None:
        report = self._build_sample_report()
        reserialized = json.loads(json.dumps(report, indent=4, sort_keys=False))
        self.assertTrue(verify_report_dict(reserialized).valid)
        # Reorder top-level keys (canonical payload sorts keys).
        reordered = {key: reserialized[key] for key in reversed(list(reserialized))}
        self.assertTrue(verify_report_dict(reordered).valid)

    def test_cli_verify_report_exit_codes(self) -> None:
        report = self._build_sample_report()
        report_path = self.tmp / "audit_report.json"
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

        def invoke(argv: list[str]) -> tuple[int, str, str]:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = cli_main(argv)
            return code, stdout.getvalue(), stderr.getvalue()

        code, stdout, _stderr = invoke(["--verify-report", str(report_path)])
        self.assertEqual(code, 0, stdout)
        self.assertIn("Integrity: VALID", stdout)

        tampered = copy.deepcopy(report)
        tampered["overall_status"] = "PASS"
        tampered_path = self.tmp / "tampered.json"
        tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
        code, stdout, _stderr = invoke(["--verify-report", str(tampered_path)])
        self.assertEqual(code, 1)
        self.assertIn("Integrity: INVALID", stdout)

        code, _stdout, stderr = invoke(["--verify-report", str(self.tmp / "missing.json")])
        self.assertEqual(code, 2)
        self.assertIn("regcheck: error:", stderr)

        bad_json_path = self.tmp / "bad.json"
        bad_json_path.write_text("{not json", encoding="utf-8")
        code, _stdout, stderr = invoke(["--verify-report", str(bad_json_path)])
        self.assertEqual(code, 2)


# ==========================================================================
# 4. Random malformed-input fuzzing
# ==========================================================================

_FUZZ_POOL: tuple[str, ...] = (
    "",
    " ",
    "N/A",
    "NaN",
    "Infinity",
    "-Infinity",
    "abc",
    "0",
    "-0.00",
    "-5.00",
    "0.001",
    "12345.678",
    "1e3",
    "1e30",
    "9" * 25 + ".99",
    "2026-13-40",
    "2026-02-29",
    "2019-12-31",
    "2031-01-01",
    "2026-01-05",
    "ZZZ",
    "usd",
    "IRS",
    "SWAP",
    "SETTLED",
    "CANCELLED",
    "ACTIVE",
    "MATURED",
    "US|D",
    'quo"te',
    "a,b",
    "line\nbreak",
    "한글",
    "+5",
    "-1",
    "true",
    "null",
    "0.1",
    "0.2",
    "100.00",
    "999999999999999999999999.99",
)


def _contains_float(node: Any) -> bool:
    if isinstance(node, float):
        return True
    if isinstance(node, dict):
        return any(_contains_float(value) for value in node.values())
    if isinstance(node, list):
        return any(_contains_float(item) for item in node)
    return False


class FuzzingTests(PropertyTestBase):
    def _random_csv_row(self, rng: random.Random, header: list[str]) -> dict[str, str]:
        row: dict[str, str] = {}
        for column in header:
            if column == "trade_id":
                row[column] = f"TR-{rng.randint(0, 999):03d}"
            elif column == "portfolio":
                row[column] = rng.choice(["RATES-KRW", "FX-G10", "CREDIT-APAC", "", "한글"])
            else:
                row[column] = rng.choice(_FUZZ_POOL)
        return row

    def _random_json_value(self, rng: random.Random) -> Any:
        kind = rng.randrange(6)
        if kind == 0:
            return None
        if kind == 1:
            return rng.choice([True, False])
        if kind == 2:
            return rng.choice([0, -1, 7, 10**12])
        if kind == 3:
            return rng.choice([0.1, 0.2, 123.45, 1e12])
        if kind == 4:
            return rng.choice(_FUZZ_POOL)
        return rng.choice(["2026-01-05", "USD", "ACTIVE", "5000000.00", "100.50"])

    def _assert_result_invariants(
        self, result: Any, trade_rows: int, summary_rows: int
    ) -> None:
        self.assertIn(result.status, {"PASS", "PASS_WITH_WARNINGS", "FAIL"})
        for finding in result.findings:
            self.assertIn(finding.rule, RULE_CATALOG)
            self.assertEqual(finding.check, RULE_CATALOG[finding.rule]["check"])
            self.assertEqual(finding.severity, RULE_CATALOG[finding.rule]["severity"])
            if finding.row is not None:
                limit = trade_rows if finding.dataset == "trades" else summary_rows
                self.assertGreaterEqual(finding.row, 1)
                self.assertLessEqual(finding.row, limit)

        error_rows = result.error_rows
        self.assertEqual(error_rows["trades"], sorted(error_rows["trades"]))
        self.assertEqual(error_rows["summary"], sorted(error_rows["summary"]))

        totals = result.reconciliation.totals
        self.assertEqual(
            totals["trade_rows_total"],
            totals["trade_rows_excluded_error"]
            + totals["trade_rows_excluded_status"]
            + totals["ledger_trade_count"],
        )
        # Totals must always be parseable plain decimals (no scientific notation).
        for key in (
            "ledger_total_notional",
            "summary_total_notional",
            "notional_difference",
            "ledger_total_net_amount",
            "summary_total_net_amount",
            "net_difference",
        ):
            Decimal(totals[key])  # raises if malformed

        report = build_report(result, generated_at=FIXED_TIME)
        self.assertFalse(_contains_float(report), "report must not contain floats")
        text = json.dumps(report)
        self.assertIsInstance(text, str)
        verification = verify_report_dict(json.loads(text))
        self.assertTrue(verification.valid, verification.reason)

        # Determinism: re-running on the same files yields identical output.
        repeat = validate(result.datasets[0].path, result.datasets[1].path)
        self.assertEqual(
            [f.to_dict() for f in repeat.findings],
            [f.to_dict() for f in result.findings],
        )
        self.assertEqual(repeat.reconciliation.to_dict(), result.reconciliation.to_dict())

    def test_fuzz_random_csv_inputs(self) -> None:
        rng = random.Random(20261218)
        for iteration in range(40):
            header = [
                column
                for column in TRADE_HEADER
                if rng.random() > 0.15
            ] or ["trade_id"]
            if rng.random() < 0.2:
                header = header + ["extra_col"]
            summary_header = [
                column
                for column in SUMMARY_HEADER
                if rng.random() > 0.15
            ] or ["portfolio"]
            n_trades = rng.randint(0, 6)
            n_summary = rng.randint(0, 4)
            trades = [self._random_csv_row(rng, header) for _ in range(n_trades)]
            summary = [self._random_csv_row(rng, summary_header) for _ in range(n_summary)]
            with self.subTest(iteration=iteration):
                result = self.run_pair(trades, summary, header, summary_header)
                self._assert_result_invariants(result, n_trades, n_summary)

    def test_fuzz_random_json_inputs(self) -> None:
        rng = random.Random(101)
        for iteration in range(30):
            header = [column for column in TRADE_HEADER if rng.random() > 0.15]
            summary_header = [column for column in SUMMARY_HEADER if rng.random() > 0.15]
            trades = [
                {column: self._random_json_value(rng) for column in header}
                for _ in range(rng.randint(0, 5))
            ]
            summary = [
                {column: self._random_json_value(rng) for column in summary_header}
                for _ in range(rng.randint(0, 3))
            ]
            with self.subTest(iteration=iteration):
                trades_path = self.write_json(trades)
                summary_path = self.write_json(summary)
                result = validate(trades_path, summary_path)
                self._assert_result_invariants(result, len(trades), len(summary))

    def test_fuzz_never_emits_uncatalogued_or_malformed_findings(self) -> None:
        # Targeted edge cases for numeric extremes and control characters.
        edge_rows = [
            build_trade(1, notional="1e30", net="1e30"),
            build_trade(2, notional="0.0000001", net="-0.0000001"),
            build_trade(3, notional="NaN", net="Infinity"),
            build_trade(4, trade_date="2026-02-30"),
            build_trade(5, currency=""),
            build_trade(6, portfolio="한글|파이프"),
            build_trade(7, status="ACTIVE", net="-9999999999.99"),
        ]
        summary = [
            {
                "portfolio": "RATES-KRW",
                "currency": "KRW",
                "trade_count": "-2",
                "total_notional": "NaN",
                "total_net_amount": "1e30",
            }
        ]
        result = self.run_pair(edge_rows, summary)
        self._assert_result_invariants(result, len(edge_rows), len(summary))


if __name__ == "__main__":
    unittest.main()
