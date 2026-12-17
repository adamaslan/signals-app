#!/usr/bin/env python3
"""Gate selectivity: what share of a universe passes the publication gate?

Proposal #1 from docs/nwf-25-provocative-scripts-2026-12-17.md (homebase PR #227).

For each symbol it computes the three gate inputs (data quality, signal count,
confluence score) with the same functions the scanner uses, then reports the
pass rate at the current threshold and at stricter ones. It does not call an
LLM and does not write to Supabase. The only file it writes is the optional
--csv output.

Usage:
    python scripts/gate_selectivity.py --seed seed/universe_symbols.csv
    python scripts/gate_selectivity.py AAPL NVDA MU --csv /tmp/gate.csv
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import signals_engine_single as eng  # noqa: E402  (scripts/ on sys.path above)

# Thresholds swept by the report. The first entry is the live gate.
SCORE_THRESHOLDS = [eng.PUBLISH_MIN_CONFLUENCE_SCORE, 0.5, 0.7, 1.0]


@dataclass(frozen=True)
class GateInputs:
    ticker: str
    data_quality: float
    total_signals: int
    score: float  # final window score, signed


def measure(ticker: str, period: str) -> GateInputs | None:
    """Return the gate inputs for one symbol, or None if it cannot be scored."""
    df = eng.fetch_data(ticker, period)
    if len(df) < 200:
        return None
    df = eng.compute_indicators(df)
    dq = eng.score_data_quality(df)
    metrics = eng.compute_window_metrics(df)
    if metrics is None:
        return None
    latest = eng.rank_signals(eng.detect_all_signals(df, len(df) - 1))
    return GateInputs(ticker, dq, latest["total_signals"], metrics["final_score"])


def passes(row: GateInputs, score_threshold: float, direction: str | None = None,
           min_dq: float = eng.PUBLISH_MIN_DATA_QUALITY,
           min_signals: int = eng.PUBLISH_MIN_SIGNALS) -> bool:
    """Same rule as eng.passes_gate, with the score threshold as a parameter."""
    if row.data_quality < min_dq or row.total_signals < min_signals:
        return False
    if direction == "bullish":
        return row.score >= score_threshold
    if direction == "bearish":
        return row.score <= -score_threshold
    return abs(row.score) >= score_threshold


def selectivity(rows: list[GateInputs]) -> list[dict]:
    """Pass counts at each score threshold, for direction 'both'."""
    total = len(rows)
    out = []
    for thr in SCORE_THRESHOLDS:
        n = sum(1 for r in rows if passes(r, thr))
        out.append({
            "score_threshold": thr,
            "passed": n,
            "total": total,
            "pass_rate": (n / total) if total else 0.0,
        })
    return out


def load_symbols(args: argparse.Namespace) -> list[str]:
    symbols = [s.strip().upper() for s in args.symbols]
    if args.seed:
        with open(args.seed, newline="") as fh:
            symbols += [r["ticker"].strip().upper() for r in csv.DictReader(fh) if r.get("ticker")]
    symbols = sorted(set(symbols))
    if args.limit:
        symbols = symbols[: args.limit]
    if not symbols:
        raise SystemExit("No symbols given. Pass tickers or --seed.")
    return symbols


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("symbols", nargs="*", help="Tickers to measure")
    p.add_argument("--seed", help="CSV with a 'ticker' column")
    p.add_argument("--period", default=eng.DEFAULT_PERIOD)
    p.add_argument("--workers", type=int, default=eng.MAX_CONCURRENT_FETCHES)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--csv", type=Path, help="Write per-symbol gate inputs here")
    args = p.parse_args()

    symbols = load_symbols(args)
    t0 = time.perf_counter()
    rows: list[GateInputs] = []
    skipped = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(measure, t, args.period): t for t in symbols}
        for fut in as_completed(futures):
            try:
                res = fut.result()
            except Exception:  # one bad symbol must not stop the sweep
                res = None
            if res is None:
                skipped += 1
            else:
                rows.append(res)

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["ticker", "data_quality", "total_signals", "score"])
            for r in sorted(rows, key=lambda r: r.ticker):
                w.writerow([r.ticker, f"{r.data_quality:.4f}", r.total_signals, f"{r.score:.4f}"])

    print(f"symbols={len(symbols)} scored={len(rows)} skipped={skipped} "
          f"elapsed={time.perf_counter() - t0:.1f}s")
    for s in selectivity(rows):
        tag = "  <- live gate" if s["score_threshold"] == eng.PUBLISH_MIN_CONFLUENCE_SCORE else ""
        print(f"score>={s['score_threshold']:<5} passed {s['passed']:>5}/{s['total']:<5} "
              f"({s['pass_rate']:.1%}){tag}")


if __name__ == "__main__":
    main()
