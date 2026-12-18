"""Synthetic-data benchmark for regcheck (stdlib only).

Measures end-to-end performance of ``regcheck.validator.validate`` (CSV load +
SHA-256 fingerprinting + rule evaluation + reconciliation) and
``regcheck.report.build_report`` for 10,000 and 100,000 trade rows, and
reports throughput and the scaling ratio between sizes.

Usage:
    python3 benchmarks/bench.py
    python3 benchmarks/bench.py --sizes 10000 100000 --repeats 3 --seed 20261218
    python3 benchmarks/bench.py --json benchmarks/results.json
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import random
import statistics
import sys
import tempfile
import time
import tracemalloc
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from regcheck.models import SUMMARY_REQUIRED_COLUMNS, TRADE_REQUIRED_COLUMNS  # noqa: E402
from regcheck.report import build_report  # noqa: E402
from regcheck.validator import validate  # noqa: E402

FIXED_GENERATED_AT = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)

PORTFOLIO_GROUPS: tuple[tuple[str, str, str], ...] = (
    ("RATES-KRW", "KRW", "IRS"),
    ("RATES-KRW", "KRW", "IRS"),
    ("RATES-USD", "USD", "IRS"),
    ("RATES-USD", "USD", "BOND"),
    ("FX-G10", "EUR", "FX_FORWARD"),
    ("FX-G10", "GBP", "FX_FORWARD"),
    ("FX-G10", "USD", "FX_SWAP"),
    ("FX-G10", "JPY", "FX_SWAP"),
    ("CREDIT-APAC", "USD", "CDS"),
    ("CREDIT-APAC", "USD", "CDS"),
    ("CREDIT-EMEA", "EUR", "CDS"),
    ("EQUITY-DESK", "USD", "EQUITY_SWAP"),
)


def format_cents(value: int) -> str:
    """Format an integer number of cents as a plain 2-decimal string."""

    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    return f"{sign}{magnitude // 100}.{magnitude % 100:02d}"


def generate_dataset(
    directory: Path, rows: int, seed: int
) -> tuple[Path, Path, int]:
    """Write a clean synthetic trades/summary pair and return their paths.

    The dataset is valid under the default configuration (status PASS):
    2-decimal amounts inside the default thresholds, allowed codes, dates in
    2026, and a matching summary built from the non-CANCELLED trades.
    """

    rng = random.Random(seed ^ rows)
    trades_path = directory / f"trades_{rows}.csv"
    summary_path = directory / f"summary_{rows}.csv"
    buckets: dict[tuple[str, str], list[int]] = {}

    with trades_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(TRADE_REQUIRED_COLUMNS)
        for index in range(rows):
            portfolio, currency, instrument = PORTFOLIO_GROUPS[
                rng.randrange(len(PORTFOLIO_GROUPS))
            ]
            trade_date = (
                f"2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}"
            )
            notional_cents = rng.randint(100_000, 999_999_999_999)
            net_cents = rng.randint(-500_000_000, 500_000_000)
            roll = rng.random()
            if roll < 0.03:
                status = "CANCELLED"
            elif roll < 0.15:
                status = "MATURED"
            else:
                status = "ACTIVE"
            writer.writerow(
                [
                    f"TR-{index:07d}",
                    trade_date,
                    portfolio,
                    instrument,
                    currency,
                    format_cents(notional_cents),
                    format_cents(net_cents),
                    f"CP-{index % 250:03d}",
                    status,
                ]
            )
            if status != "CANCELLED":
                bucket = buckets.setdefault((portfolio, currency), [0, 0, 0])
                bucket[0] += 1
                bucket[1] += notional_cents
                bucket[2] += net_cents

    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(SUMMARY_REQUIRED_COLUMNS)
        for (portfolio, currency), (count, notional, net) in sorted(buckets.items()):
            writer.writerow(
                [
                    portfolio,
                    currency,
                    count,
                    format_cents(notional),
                    format_cents(net),
                ]
            )

    return trades_path, summary_path, len(buckets)


@dataclass(frozen=True)
class BenchResult:
    rows: int
    summary_rows: int
    repeats: int
    validate_median_s: float
    validate_min_s: float
    report_median_s: float
    total_median_s: float
    rows_per_second: float
    peak_traced_mb: float
    status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _peak_memory_mb(trades_path: Path, summary_path: Path) -> float:
    tracemalloc.start()
    try:
        result = validate(trades_path, summary_path)
        report = build_report(result, generated_at=FIXED_GENERATED_AT)
        _current, peak = tracemalloc.get_traced_memory()
        status = report["overall_status"]
        del result, report
    finally:
        tracemalloc.stop()
    if status != "PASS":  # pragma: no cover - benchmark fixture guard
        raise RuntimeError(f"unexpected validation status: {status}")
    return peak / (1024 * 1024)


def benchmark_size(
    rows: int, repeats: int, seed: int, workdir: Path
) -> BenchResult:
    trades_path, summary_path, summary_rows = generate_dataset(workdir, rows, seed)

    # Warm-up run (not timed) validates the fixture and warms caches.
    warm = validate(trades_path, summary_path)
    if warm.status != "PASS":  # pragma: no cover - benchmark fixture guard
        raise RuntimeError(f"benchmark dataset is not clean: {warm.status}")

    validate_times: list[float] = []
    report_times: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        result = validate(trades_path, summary_path)
        mid = time.perf_counter()
        report = build_report(result, generated_at=FIXED_GENERATED_AT)
        end = time.perf_counter()
        validate_times.append(mid - start)
        report_times.append(end - mid)
        if result.status != "PASS" or report["overall_status"] != "PASS":
            raise RuntimeError("benchmark dataset is not clean")

    total_times = [v + r for v, r in zip(validate_times, report_times)]
    validate_median = statistics.median(validate_times)
    peak_mb = _peak_memory_mb(trades_path, summary_path)

    return BenchResult(
        rows=rows,
        summary_rows=summary_rows,
        repeats=repeats,
        validate_median_s=validate_median,
        validate_min_s=min(validate_times),
        report_median_s=statistics.median(report_times),
        total_median_s=statistics.median(total_times),
        rows_per_second=rows / validate_median if validate_median > 0 else 0.0,
        peak_traced_mb=peak_mb,
        status="PASS",
    )


def render_markdown(results: Sequence[BenchResult]) -> str:
    lines = [
        "| Trades rows | Summary groups | Repeats | validate median (s) | validate min (s) "
        "| report median (s) | Total median (s) | Trades/sec | Scaling vs smallest | Peak traced memory (MB) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    smallest = results[0].validate_median_s if results else 0.0
    for result in results:
        scaling = (
            f"{result.validate_median_s / smallest:.2f}x"
            if smallest > 0
            else "-"
        )
        lines.append(
            f"| {result.rows:,} | {result.summary_rows} | {result.repeats} "
            f"| {result.validate_median_s:.4f} | {result.validate_min_s:.4f} "
            f"| {result.report_median_s:.4f} | {result.total_median_s:.4f} "
            f"| {result.rows_per_second:,.0f} | {scaling} "
            f"| {result.peak_traced_mb:.1f} |"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__ or "regcheck benchmark")
    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=[10_000, 100_000],
        help="Trade row counts to benchmark (default: 10000 100000).",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=3,
        help="Timed repetitions per size (default: 3); median is reported.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=20261218,
        help="Base random seed for deterministic synthetic data.",
    )
    parser.add_argument(
        "--json",
        default=None,
        metavar="PATH",
        help="Optional path to write results as JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.repeats < 1:
        print("bench: error: --repeats must be >= 1", file=sys.stderr)
        return 2
    sizes = sorted(dict.fromkeys(size for size in args.sizes if size > 0))
    if not sizes:
        print("bench: error: --sizes must contain positive integers", file=sys.stderr)
        return 2

    results: list[BenchResult] = []
    with tempfile.TemporaryDirectory(prefix="regcheck-bench-") as tmp:
        workdir = Path(tmp)
        for rows in sizes:
            results.append(benchmark_size(rows, args.repeats, args.seed, workdir))

    print("regcheck synthetic benchmark")
    print(
        f"Environment: Python {platform.python_version()} on "
        f"{platform.system()} {platform.machine()}; "
        f"repeats={args.repeats}, seed={args.seed}"
    )
    print()
    print(render_markdown(results))
    print()

    if len(results) >= 2:
        first, last = results[0], results[-1]
        row_ratio = last.rows / first.rows
        time_ratio = (
            last.validate_median_s / first.validate_median_s
            if first.validate_median_s > 0
            else 0.0
        )
        print(
            f"Scaling: {row_ratio:.0f}x rows -> {time_ratio:.2f}x validate time "
            f"(ratio-to-linear {time_ratio / row_ratio:.2f})"
        )
    if args.json:
        json_path = Path(args.json)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(
                {
                    "python": platform.python_version(),
                    "platform": f"{platform.system()} {platform.machine()}",
                    "repeats": args.repeats,
                    "seed": args.seed,
                    "results": [result.to_dict() for result in results],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"JSON results written: {json_path.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
