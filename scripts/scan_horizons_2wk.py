#!/usr/bin/env python3
"""Swing vs long-term horizon scan, with 2-week price context and explanations.

Reuses the same fetch -> indicators -> detect pipeline as score_symbol(), but
splits the confluence score two ways instead of one:

- "swing" score: only the short-horizon oscillator/momentum/volume detector
  categories (RSI, MACD, STOCHASTIC, VOLUME, OBV_CMF, BB_BREAKOUT,
  PRICE_ACTION) — these fire and decay over days to a few weeks.
- "long_term" score: only the slower trend-following categories (MA_CROSS,
  MA_TREND, TREND, ADX, ICHIMOKU, BOLLINGER) — these persist over weeks to
  months.

Each symbol also gets its raw price return over the last 10 trading days
(~2 calendar weeks), and a plain-English explanation built from the actual
signal descriptions that fired in each horizon bucket.

No LLM calls, no Supabase writes.

Usage:
    python scripts/scan_horizons_2wk.py --seed seed/universe_symbols.csv --out /tmp/horizons.json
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

from signals_app.config import DEFAULT_PERIOD, SignalCategory, get_settings  # noqa: E402
from signals_app.data.fetcher import DataFetcher  # noqa: E402
from signals_app.detection.orchestrator import detect_all_signals  # noqa: E402
from signals_app.indicators.compute import compute_indicators  # noqa: E402
from signals_app.scanner import load_symbols_from_csv  # noqa: E402
from signals_app.scoring.confluence import ConfluenceRanker  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

TWO_WEEK_TRADING_DAYS = 10

SWING_CATEGORIES = {
    SignalCategory.RSI.value,
    SignalCategory.MACD.value,
    SignalCategory.STOCHASTIC.value,
    SignalCategory.VOLUME.value,
    SignalCategory.OBV_CMF.value,
    SignalCategory.BB_BREAKOUT.value,
    SignalCategory.PRICE_ACTION.value,
}

LONG_TERM_CATEGORIES = {
    SignalCategory.MA_CROSS.value,
    SignalCategory.MA_TREND.value,
    SignalCategory.TREND.value,
    SignalCategory.ADX.value,
    SignalCategory.ICHIMOKU.value,
    SignalCategory.BOLLINGER.value,
}

_STRENGTH_RANK = {
    "EXTREME_BULLISH": 3, "STRONG_BULLISH": 2, "BULLISH": 1,
    "EXTREME_BEARISH": 3, "STRONG_BEARISH": 2, "BEARISH": 1,
    "VERY_SIGNIFICANT": 2, "SIGNIFICANT": 1, "TRENDING": 1, "NEUTRAL": 0,
}


def _explain(signals: list, bias: str, limit: int = 3) -> list[str]:
    """Pick the strongest signal descriptions matching the net bias.

    Keeps signals whose strength matches the net bias, falling back to all
    signals if none match (e.g. mixed/neutral confluence).
    """
    if bias == "bullish":
        matched = [s for s in signals if "BULLISH" in s.strength]
    elif bias == "bearish":
        matched = [s for s in signals if "BEARISH" in s.strength]
    else:
        matched = list(signals)
    pool = matched or list(signals)
    pool = sorted(pool, key=lambda s: _STRENGTH_RANK.get(s.strength, 0), reverse=True)
    seen = set()
    out = []
    for s in pool:
        if s.description in seen:
            continue
        seen.add(s.description)
        out.append(s.description)
        if len(out) >= limit:
            break
    return out


def score_one(ticker: str, period: str, settings) -> dict | None:
    try:
        fetcher = DataFetcher(settings=settings)
        ohlcv = fetcher.fetch(ticker, period)
        df = ohlcv.df
        if len(df) < 20:
            return None
        df = compute_indicators(df)
        signal_list = detect_all_signals(df)

        swing_signals = [s for s in signal_list if s.category in SWING_CATEGORIES]
        lt_signals = [s for s in signal_list if s.category in LONG_TERM_CATEGORIES]

        swing_conf = ConfluenceRanker().rank_signals(swing_signals)
        lt_conf = ConfluenceRanker().rank_signals(lt_signals)

        closes = df["Close"]
        if len(closes) > TWO_WEEK_TRADING_DAYS:
            two_wk_return = float(closes.iloc[-1] / closes.iloc[-1 - TWO_WEEK_TRADING_DAYS] - 1) * 100
        else:
            two_wk_return = float(closes.iloc[-1] / closes.iloc[0] - 1) * 100

        return {
            "ticker": ticker,
            "two_week_return_pct": round(two_wk_return, 2),
            "swing_score": round(swing_conf.score, 4),
            "swing_bias": swing_conf.bias,
            "swing_bull_count": swing_conf.bull_count,
            "swing_bear_count": swing_conf.bear_count,
            "swing_total": len(swing_signals),
            "swing_explain": _explain(swing_signals, swing_conf.bias),
            "long_term_score": round(lt_conf.score, 4),
            "long_term_bias": lt_conf.bias,
            "long_term_bull_count": lt_conf.bull_count,
            "long_term_bear_count": lt_conf.bear_count,
            "long_term_total": len(lt_signals),
            "long_term_explain": _explain(lt_signals, lt_conf.bias),
        }
    except Exception as exc:  # noqa: BLE001 — per-symbol isolation
        logger.warning("%s: failed: %s", ticker, exc)
        return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("symbols", nargs="*")
    parser.add_argument("--seed")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--period", default=DEFAULT_PERIOD)
    parser.add_argument("--max-concurrent", type=int, default=6)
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
    fail = 0

    with ThreadPoolExecutor(max_workers=args.max_concurrent) as pool:
        futures = {pool.submit(score_one, t, args.period, settings): t for t in symbols}
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                row = future.result()
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.warning("%s: unhandled %s", ticker, exc)
                continue
            if row is None:
                fail += 1
                continue
            rows.append(row)

    elapsed = time.time() - t0
    out = {
        "meta": {
            "universe_count": len(symbols),
            "scored_count": len(rows),
            "failed_count": fail,
            "elapsed_seconds": round(elapsed, 1),
            "two_week_trading_days": TWO_WEEK_TRADING_DAYS,
        },
        "rows": rows,
    }
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(f"Scored {len(rows)}/{len(symbols)} in {elapsed:.1f}s -> {args.out}")


if __name__ == "__main__":
    main()
