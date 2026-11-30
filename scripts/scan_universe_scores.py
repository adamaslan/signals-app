#!/usr/bin/env python3
"""Score the full universe with signals_app.scanner.score_symbol() and dump
per-symbol confluence scores to JSON — no LLM calls, no Supabase writes.

Reuses the exact fetch -> indicators -> detect -> confluence pipeline that
scan_universe() runs (score_symbol is phase one of scan_one_symbol), just
without the publication gate / synthesis / persistence phase two, so every
successfully-scored symbol's raw confluence score is kept, not just the
ones that cleared the publish gate.

Usage:
    python scripts/scan_universe_scores.py --seed seed/universe_symbols.csv --out /tmp/scores.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root / "src"))
sys.path.insert(0, str(_project_root))

from signals_app.config import DEFAULT_PERIOD, get_settings  # noqa: E402
from signals_app.scanner import SymbolResult, load_symbols_from_csv, score_symbol  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("symbols", nargs="*")
    parser.add_argument("--seed")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--period", default=DEFAULT_PERIOD)
    parser.add_argument("--max-concurrent", type=int, default=4)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    symbols = list(args.symbols)
    if args.seed:
        symbols.extend(load_symbols_from_csv(args.seed))
    symbols = sorted(set(symbols))
    if args.limit:
        symbols = symbols[: args.limit]

    settings = get_settings()
    t0 = time.time()
    rows: list[dict] = []
    fail_count = 0

    with ThreadPoolExecutor(max_workers=args.max_concurrent) as pool:
        futures = {pool.submit(score_symbol, t, args.period, settings): t for t in symbols}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                scored = future.result()
            except Exception as exc:  # noqa: BLE001
                fail_count += 1
                logger.warning("%s: unhandled %s", ticker, exc)
                continue
            if isinstance(scored, SymbolResult):
                fail_count += 1
                continue
            c = scored.confluence
            rows.append(
                {
                    "ticker": scored.ticker,
                    "score": round(c.score, 4),
                    "bias": c.bias,
                    "action": c.action,
                    "bull_count": c.bull_count,
                    "bear_count": c.bear_count,
                    "total_signals": len(scored.signal_list),
                    "data_quality": round(scored.data_quality.score, 3)
                    if scored.data_quality.score is not None
                    else None,
                }
            )

    elapsed = time.time() - t0
    print(f"scored {len(rows)} / {len(symbols)} ({fail_count} failed) in {elapsed:.1f}s")

    with open(args.out, "w") as f:
        json.dump({"elapsed_s": round(elapsed, 1), "rows": rows}, f)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
