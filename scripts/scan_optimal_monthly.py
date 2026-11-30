#!/usr/bin/env python3
"""Optimal one-month candidate scanner — rolling-window confluence over the
default detectors, plus flag-only Fibonacci and Ichimoku events and their
state context.

Every scanned ticker is tiered instead of dropped:

    A STRONG    |window score| >= 1.5, >= 4 categories, data quality >= 0.6, >= 5 signals on latest bar
    B MODERATE  |window score| >= 0.75, >= 3 categories, data quality >= 0.6
    C WEAK      |window score| >= 0.35 (the old single pass/fail gate)
    D WATCH     any signal fired inside the window

The window score comes from the default detectors only (production
ConfluenceRanker semantics). Window scores run roughly 0-3 because
enhance_confluence adds a category bonus per signal. The A/B cutoffs were set
from the full-universe distribution on 2026-10-06.

Fibonacci and Ichimoku follow the canonical specs in homebase/harness
(FIBONACCI.md, FIB-ICHIMOKU-MA.md): events only, causal, sign-flip crosses,
Ichimoku fixed at 9/26/52. The only earned fib signal (the volume-confirmed
golden-pocket hold) is already in the default set. The extra events here
(multi-scale fib holds/breaks/targets, Kumo breakout/breakdown/twist, Chikou
cross) are flag-only. They are counted and flagged but carry zero score weight
unless --extended-weight is set. Cloud position, colour and SMA-200 regime are
reported as context, never as signals.

Signal volume is counted across every bar of the window (a signal that fires
on 15 of 21 bars counts 15 times).

Writes docs/optimal_<label>_candidates_YYYYMMDD.{md,json}. The 5- and 10-day
variants (scan_optimal_5day.py, scan_optimal_10day.py) call run() with a
shorter horizon.

Usage:
    python scripts/scan_optimal_monthly.py                       # both directions, top 50 each
    python scripts/scan_optimal_monthly.py --dry-run             # no LLM/writes, fast preview
    python scripts/scan_optimal_monthly.py --direction bullish   # bullish only
    python scripts/scan_optimal_monthly.py --write-supabase      # persist to Supabase
    python scripts/scan_optimal_monthly.py --matrix              # enable MTF matrix for top candidates
    python scripts/scan_optimal_monthly.py --shard 0/4           # shard across workers
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging
import statistics
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_script_dir = Path(__file__).resolve().parent
_project_root = _script_dir.parent
sys.path.insert(0, str(_project_root / "src"))
sys.path.insert(0, str(_project_root))

from scripts.calibrate import run_calibration
from scripts.scan_universe import (
    apply_shard,
    build_matrix_for_symbol,
    load_symbols_from_csv,
    parse_shard_spec,
)
from signals_app.config import MIN_HISTORICAL_LOOKBACK, SignalCategory, get_settings
from signals_app.data.fetcher import DataFetcher
from signals_app.db.supabase import (
    EngineRun,
    SignalWriter,
    SupabaseWriter,
    confluence_result_to_signal_record,
)
from signals_app.detection.base import MutableSignal
from signals_app.detection.extended import (
    add_extended_indicators,
    fib_state,
    get_extended_detectors,
    ichimoku_state,
)
from signals_app.detection.historical import scan_historical
from signals_app.detection.orchestrator import get_default_detectors
from signals_app.indicators.compute import compute_indicators
from signals_app.indicators.data_quality import score_data_quality
from signals_app.scoring.calibration import load_strength_hit_rates
from signals_app.scoring.confluence import ConfluenceRanker
from signals_app.synthesis.mtf_llm import synthesize_single

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CALIBRATION_DIR = _project_root / "calibration"
OUTPUT_DIR = _project_root / "docs"
DEFAULT_SCAN_PERIOD = "1y"
DEFAULT_CALIBRATION_PERIOD = "5y"
MAX_CONCURRENT_FETCHES = 4
DEFAULT_TOP_N = 50
MIN_FETCH_BARS = 20
MIN_CATEGORIES = 4  # categories required for tier A
MAX_LLM_CANDIDATES = 200  # cap on LLM synthesis per run
LLM_TIERS = frozenset({"A", "B"})  # only these tiers get LLM synthesis
MATRIX_TOP_N = 10
TRANSITION_BONUS = 0.2  # added to score per transition signal
LOW_DIVERSITY_DAMPING = 0.7
BAR_DIRECTION_THRESHOLD = 0.35  # per-bar score that counts as a bull/bear bar
TREND_WEIGHT = 0.5
TRANSITION_RATE_WEIGHT = 0.1
CATEGORY_BONUS = {
    "MA_CROSS": 0.5,
    "MACD": 0.5,
    "STOCHASTIC": 0.3,
    "ICHIMOKU": 0.3,
    "OBV_CMF": 0.3,
}

# Flag-only events have no measured edge (FIBONACCI.md §4, FIB-ICHIMOKU-MA.md
# §4.2), so by default they don't move the score. With a non-zero weight each
# family adds weight * (bull - bear) / (bull + bear + pseudo-count).
DEFAULT_EXTENDED_WEIGHT = 0.0
EXTENDED_BIAS_PSEUDO_COUNT = 4.0

TIER_ORDER = ("A", "B", "C", "D")
TIER_NAMES = {"A": "STRONG", "B": "MODERATE", "C": "WEAK", "D": "WATCH"}
TIER_A_MIN_SCORE = 1.5
TIER_B_MIN_SCORE = 0.75
TIER_C_MIN_SCORE = 0.35
TIER_B_MIN_CATEGORIES = 3
MIN_DATA_QUALITY = 0.6
TIER_A_MIN_LATEST_SIGNALS = 5

SIGNAL_VOLUME_MARKS = (100, 250, 500)
TREND_ACCEL_MIN = 0.15
TRANSITION_ACTIVE_PER_BAR = 3
FIB_MULTI_SCALE_MIN = 2
DEFAULT_FIB_HOLD = "FIB GOLDEN POCKET HOLD"  # the one earned fib signal (default detector)
TRANSITION_MARKERS = ("CROSS", "BREAK", "TWIST", "DIVERGENCE", "SPIKE", "TK ")
_ICHIMOKU_EVENT_FLAGS = (
    ("KUMO BREAKOUT", "ICHI_KUMO_BREAKOUT"),
    ("KUMO BREAKDOWN", "ICHI_KUMO_BREAKDOWN"),
    ("KUMO TWIST", "ICHI_KUMO_TWIST"),
    ("CHIKOU CROSS", "ICHI_CHIKOU_CROSS"),
    ("TK BULL CROSS", "ICHI_TK_CROSS"),
    ("TK BEAR CROSS", "ICHI_TK_CROSS"),
)

_PERIOD_TO_TIMEFRAME = {
    "1d": "1D",
    "5d": "5D",
    "1mo": "1M",
    "3mo": "3M",
    "6mo": "6M",
    "1y": "1Y",
}


@dataclass(frozen=True)
class HorizonSpec:
    """Window length and naming for one scan horizon."""

    days: int
    label: str  # used in output filenames: optimal_<label>_candidates_*
    title: str  # used in report headings

    @property
    def calibration_path(self) -> Path:
        return CALIBRATION_DIR / f"strength_hit_rates_{self.days}d.json"


MONTHLY = HorizonSpec(days=21, label="monthly", title="One-Month")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class WindowMetrics:
    """Aggregated confluence metrics and signal counts over the last N bars."""

    avg_score: float
    trend_score: float  # mean of second half minus mean of first half
    bull_bars: int
    bear_bars: int
    total_bars: int
    category_diversity: int
    transition_count: int
    final_score: float  # combined deterministic score for ranking
    window_signal_events: int  # every signal (default + flag-only) on every bar
    window_unique_signals: int  # distinct signal labels fired in the window
    flag_only_events: int  # extended-detector events in the window
    fib_events: int  # FIBONACCI hits: default hold + multi-scale events
    ichimoku_events: int  # Ichimoku events: TK crosses + Kumo/Chikou events
    ichimoku_state_hits: int  # base IchimokuDetector every-bar states (defect D2)
    fib_scales: tuple[str, ...]  # pivot scales with a fib event, e.g. ("k=3", "k=10")
    category_events: dict[str, int] = field(default_factory=dict)
    window_signal_names: frozenset[str] = frozenset()


@dataclass
class Candidate:
    """A scanned symbol with its window metrics, tier and context."""

    ticker: str
    window: WindowMetrics
    confluence_score: float
    bull_count: int
    bear_count: int
    total_signals: int  # default-detector signals on the latest bar
    data_quality_score: float | None
    latest_signals: Any  # default-detector signals, kept for LLM / Supabase
    bar_ts: str
    context: dict[str, Any] = field(default_factory=dict)
    tier: str = "D"
    thresholds: tuple[str, ...] = ()
    confidence: float | None = None
    direction: str | None = None
    record: Any = None  # SignalRecord for Supabase write

    @property
    def rank_score(self) -> float:
        return self.confidence if self.confidence is not None else self.window.final_score

    @property
    def sort_key(self) -> tuple[int, float]:
        return TIER_ORDER.index(self.tier), -abs(self.rank_score)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=_project_root, text=True
        ).strip()
    except (subprocess.CalledProcessError, OSError):
        return "unknown"


def load_sector_mapping() -> dict[str, str]:
    import csv

    sector_map: dict[str, str] = {}
    seed_path = _project_root / "seed" / "universe_symbols.csv"
    if not seed_path.exists():
        return sector_map
    with open(seed_path, newline="") as f:
        for row in csv.DictReader(f):
            ticker = row.get("ticker", "").strip().upper()
            if ticker:
                sector_map[ticker] = row.get("sector_group", "N/A").strip()
    return sector_map


def _ensure_calibration(spec: HorizonSpec, symbols, period=DEFAULT_CALIBRATION_PERIOD, skip=False):
    cal_path = spec.calibration_path
    if cal_path.exists():
        logger.info("Using existing %dd calibration at %s", spec.days, cal_path)
        return load_strength_hit_rates(path=str(cal_path))
    if skip:
        logger.warning(
            "--skip-calibration set but no %dd calibration file at %s", spec.days, cal_path
        )
        return None
    logger.info(
        "No %dd calibration found — running calibration on %d symbols", spec.days, len(symbols)
    )
    cal_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return run_calibration(
            symbols=symbols,
            period=period,
            horizon_days=spec.days,
            output_path=str(cal_path),
        )
    except RuntimeError as e:
        logger.error("Calibration failed: %s", e)
        return None


def is_transition_signal(signal_name: str) -> bool:
    """Heuristic: transition signals mark a change of state on this bar."""
    upper = signal_name.upper()
    return any(marker in upper for marker in TRANSITION_MARKERS)


def _direction_of(sig: MutableSignal) -> int:
    if "BULLISH" in sig.strength:
        return 1
    if "BEARISH" in sig.strength:
        return -1
    return 0


def extended_bias(signals: list[MutableSignal]) -> float:
    """Net direction of a signal family in [-1, 1], damped for small counts."""
    directions = [_direction_of(s) for s in signals]
    bull = directions.count(1)
    bear = directions.count(-1)
    return (bull - bear) / (bull + bear + EXTENDED_BIAS_PSEUDO_COUNT)


def _is_ichimoku_state(sig: MutableSignal) -> bool:
    """Base IchimokuDetector's every-bar cloud states (defect D2), not events."""
    if sig.category != SignalCategory.ICHIMOKU.value or "KUMO" not in sig.signal:
        return False
    return not any(marker in sig.signal for marker in ("BREAK", "TWIST"))


def enhance_confluence(confluence, signals: list) -> float:
    """Adjust base confluence score with category and transition bonuses."""
    base = confluence.score
    if base == 0:
        return 0.0
    sign = 1 if base > 0 else -1
    categories = set()
    transition_count = 0
    for sig in signals:
        cat = getattr(sig, "category", None)
        if cat:
            categories.add(cat)
            base += sign * CATEGORY_BONUS.get(cat, 0.0)
        if is_transition_signal(sig.signal):
            transition_count += 1
    base += sign * TRANSITION_BONUS * transition_count
    if len(categories) < MIN_CATEGORIES:
        base *= LOW_DIVERSITY_DAMPING
    return base


@dataclass(frozen=True)
class BarScore:
    score: float
    transitions: int


def score_bar(
    base: list[MutableSignal],
    extended: list[MutableSignal],
    ranker: ConfluenceRanker,
    strength_hit_rates: dict[str, float] | None,
    extended_weight: float,
) -> tuple[BarScore, Any]:
    """Score one bar from the default detectors, plus an optional bounded
    term from the flag-only events (zero by default)."""
    confluence = ranker.rank_signals(base, strength_hit_rates=strength_hit_rates)
    score = enhance_confluence(confluence, base)
    if extended_weight:
        fib = [s for s in extended if s.category == SignalCategory.FIBONACCI.value]
        ichi = [s for s in extended if s.category == SignalCategory.ICHIMOKU.value]
        score += extended_weight * (extended_bias(fib) + extended_bias(ichi))
    transitions = sum(1 for s in base if is_transition_signal(s.signal))
    return BarScore(score, transitions), confluence


def compute_window_metrics(
    df: Any,
    period: str,
    window_size: int,
    strength_hit_rates: dict[str, float] | None,
    extended_weight: float = DEFAULT_EXTENDED_WEIGHT,
) -> tuple[WindowMetrics | None, Any, float | None, int, int, int, dict[str, Any]]:
    """Scan the last `window_size` bars with both detector sets and aggregate.

    Returns:
        (WindowMetrics or None, latest default signals, data_quality_score,
         latest bull count, latest bear count, latest default signal total,
         latest-bar fib + Ichimoku state context)
    """
    data_quality = score_data_quality(df, period)
    frame = add_extended_indicators(compute_indicators(df))
    # Only the final window_size bars feed the metrics, so skip scanning
    # earlier ones; warmup floor keeps detectors off NaN-laden indicator rows.
    scan_start = max(MIN_HISTORICAL_LOOKBACK, len(frame) - window_size)
    base_bars = scan_historical(frame, detectors=get_default_detectors(), min_lookback=scan_start)
    ext_bars = scan_historical(frame, detectors=get_extended_detectors(), min_lookback=scan_start)
    context = {**fib_state(frame), **ichimoku_state(frame)}

    # Last window_size consecutive trading bars; quiet bars stay in so the
    # window is a true calendar-bounded span rather than "last N busy bars".
    base_bars, ext_bars = base_bars[-window_size:], ext_bars[-window_size:]
    if len(base_bars) < window_size or len(ext_bars) < window_size:
        return None, None, data_quality.score, 0, 0, 0, context

    ranker = ConfluenceRanker()
    bar_scores: list[BarScore] = []
    category_events: Counter[str] = Counter()
    signal_names: set[str] = set()
    fib_scales: set[str] = set()
    flag_only = fib_events = ichimoku_events = ichimoku_states = 0
    latest_base: list[MutableSignal] = []
    latest_confluence = None

    for base_bar, ext_bar in zip(base_bars, ext_bars, strict=True):
        base, extended = list(base_bar.signals), list(ext_bar.signals)
        bar_score, confluence = score_bar(
            base, extended, ranker, strength_hit_rates, extended_weight
        )
        bar_scores.append(bar_score)
        flag_only += len(extended)
        for s in base + extended:
            category_events[s.category] += 1
            signal_names.add(s.signal)
            if s.category == SignalCategory.FIBONACCI.value:
                fib_events += 1
                if "[k=" in s.signal:
                    fib_scales.add(s.signal.rsplit("[", 1)[1].rstrip("]"))
            elif s.category == SignalCategory.ICHIMOKU.value:
                if _is_ichimoku_state(s):
                    ichimoku_states += 1
                else:
                    ichimoku_events += 1
        latest_base, latest_confluence = base, confluence

    scores = [b.score for b in bar_scores]
    avg_score = sum(scores) / len(scores)
    half = len(scores) // 2
    trend_score = (
        sum(scores[half:]) / len(scores[half:]) - sum(scores[:half]) / half if half > 0 else 0.0
    )
    transition_total = sum(b.transitions for b in bar_scores)
    final_score = (
        avg_score
        + TREND_WEIGHT * trend_score
        + TRANSITION_RATE_WEIGHT * (transition_total / len(scores))
    )

    metrics = WindowMetrics(
        avg_score=avg_score,
        trend_score=trend_score,
        bull_bars=sum(1 for s in scores if s > BAR_DIRECTION_THRESHOLD),
        bear_bars=sum(1 for s in scores if s < -BAR_DIRECTION_THRESHOLD),
        total_bars=len(scores),
        category_diversity=len(category_events),
        transition_count=transition_total,
        final_score=final_score,
        window_signal_events=sum(category_events.values()),
        window_unique_signals=len(signal_names),
        flag_only_events=flag_only,
        fib_events=fib_events,
        ichimoku_events=ichimoku_events,
        ichimoku_state_hits=ichimoku_states,
        fib_scales=tuple(sorted(fib_scales, key=lambda k: int(k[2:]))),
        category_events=dict(category_events),
        window_signal_names=frozenset(signal_names),
    )
    return (
        metrics,
        latest_base,
        data_quality.score,
        latest_confluence.bull_count,
        latest_confluence.bear_count,
        len(latest_base),
        context,
    )


def assign_tier(metrics: WindowMetrics, dq_score: float | None, latest_total: int) -> str:
    """Tier a ticker from its window score, diversity, and data quality."""
    strength = abs(metrics.final_score)
    quality_ok = dq_score is not None and dq_score >= MIN_DATA_QUALITY
    if (
        quality_ok
        and strength >= TIER_A_MIN_SCORE
        and metrics.category_diversity >= MIN_CATEGORIES
        and latest_total >= TIER_A_MIN_LATEST_SIGNALS
    ):
        return "A"
    if (
        quality_ok
        and strength >= TIER_B_MIN_SCORE
        and metrics.category_diversity >= TIER_B_MIN_CATEGORIES
    ):
        return "B"
    if strength >= TIER_C_MIN_SCORE:
        return "C"
    return "D"


def thresholds_crossed(metrics: WindowMetrics, context: dict[str, Any]) -> tuple[str, ...]:
    """Named thresholds this ticker cleared, independent of its tier.

    Event flags look across the window (events are rare, so a window is the
    natural unit). State flags read the latest bar and describe context.
    """
    crossed = [
        f"VOLUME_{mark}" for mark in SIGNAL_VOLUME_MARKS if metrics.window_signal_events >= mark
    ]
    names = metrics.window_signal_names
    if DEFAULT_FIB_HOLD in names:
        crossed.append("FIB_DEFAULT_HOLD")
    if metrics.fib_scales:
        crossed.append("FIB_EVENT")
    if len(metrics.fib_scales) >= FIB_MULTI_SCALE_MIN:
        crossed.append("FIB_MULTI_SCALE")
    for marker, flag in _ICHIMOKU_EVENT_FLAGS:
        if flag not in crossed and any(marker in n for n in names):
            crossed.append(flag)
    if metrics.transition_count >= TRANSITION_ACTIVE_PER_BAR * metrics.total_bars:
        crossed.append("TRANSITION_ACTIVE")
    if (
        abs(metrics.trend_score) >= TREND_ACCEL_MIN
        and metrics.trend_score * metrics.final_score > 0
    ):
        crossed.append("TREND_ACCELERATING")
    if context.get("in_golden_pocket"):
        crossed.append("IN_GOLDEN_POCKET")
    sma200 = context.get("close_vs_sma200_atr")
    if sma200 is not None and sma200 < 0:
        # Risk context, not direction (FIB-ICHIMOKU-MA.md §4.3).
        crossed.append("RISK_BELOW_SMA200")
    return tuple(crossed)


# ---------------------------------------------------------------------------
# Per-symbol scanning
# ---------------------------------------------------------------------------
def scan_symbol(
    ticker: str,
    period: str,
    window_size: int,
    settings: Any,
    strength_hit_rates: dict[str, float] | None,
    extended_weight: float = DEFAULT_EXTENDED_WEIGHT,
) -> Candidate | None:
    """Fetch, compute window metrics, and tier. Returns None only on failure."""
    try:
        ohlcv = DataFetcher(settings=settings).fetch(ticker, period)
        if len(ohlcv.df) < MIN_FETCH_BARS:
            return None
        metrics, latest_base, dq_score, bull, bear, total, context = compute_window_metrics(
            ohlcv.df, period, window_size, strength_hit_rates, extended_weight
        )
        if metrics is None or metrics.window_signal_events == 0:
            return None
        return Candidate(
            ticker=ticker,
            window=metrics,
            confluence_score=metrics.avg_score,
            bull_count=bull,
            bear_count=bear,
            total_signals=total,
            data_quality_score=dq_score,
            latest_signals=latest_base,
            bar_ts=ohlcv.df.index[-1].isoformat(),
            context=context,
            tier=assign_tier(metrics, dq_score, total),
            thresholds=thresholds_crossed(metrics, context),
            direction="bullish" if metrics.final_score >= 0 else "bearish",
        )
    except Exception as exc:  # one bad ticker must not sink a 950-symbol scan
        logger.warning("optimal_scan: %s failed: %s", ticker, exc)
        return None


# ---------------------------------------------------------------------------
# Main scan orchestration
# ---------------------------------------------------------------------------
def _synthesize(cand: Candidate, period: str, settings: Any, strength_hit_rates) -> None:
    df = compute_indicators(DataFetcher(settings=settings).fetch(cand.ticker, period).df)
    current = df.iloc[-1]
    bullish = cand.window.final_score > 0
    features = {
        "symbol": cand.ticker,
        "period": period,
        "confluence_score": cand.confluence_score,
        "bias": "bullish" if bullish else "bearish",
        "action": "BUY" if bullish else "SELL",
        "bull_count": cand.bull_count,
        "bear_count": cand.bear_count,
        "total_signals": cand.total_signals,
    }
    for col in ["RSI", "MACD", "ADX", "Close", "ATR", "Price_Change"]:
        try:
            v = float(current[col])
        except (KeyError, TypeError, ValueError):
            continue
        if v == v and abs(v) != float("inf"):
            features[col.lower()] = round(v, 4)
    signal = synthesize_single(
        ticker=cand.ticker,
        timeframe=_PERIOD_TO_TIMEFRAME.get(period, "1D"),
        features=features,
        settings=settings,
    )
    cand.confidence = signal.confidence
    cand.direction = signal.direction.value
    cand.record = confluence_result_to_signal_record(
        ticker=cand.ticker,
        period=period,
        bar_ts=cand.bar_ts,
        confluence=ConfluenceRanker().rank_signals(
            list(cand.latest_signals), strength_hit_rates=strength_hit_rates
        ),
        data_quality_score=cand.data_quality_score,
        data_quality_reasons=[],
        direction=cand.direction,
        confidence=cand.confidence,
        evidence=[e.model_dump(mode="json") for e in signal.evidence.items if not e.is_counter],
        counter_evidence=[e.model_dump(mode="json") for e in signal.evidence.items if e.is_counter],
        matrix=None,
        ai_degraded=signal.ai_degraded,
        no_llm=False,
        prompt_version=signal.prompt_version,
    )


def scan_optimal_universe(
    symbols: list[str],
    spec: HorizonSpec = MONTHLY,
    period: str = DEFAULT_SCAN_PERIOD,
    writer: SignalWriter | None = None,
    trigger: str = "manual",
    dry_run: bool = False,
    max_concurrent: int = MAX_CONCURRENT_FETCHES,
    compute_matrix: bool = False,
    direction_gate: str | None = None,  # "bullish", "bearish", or None for both
    strength_hit_rates: dict[str, float] | None = None,
    max_llm_candidates: int = MAX_LLM_CANDIDATES,
    extended_weight: float = DEFAULT_EXTENDED_WEIGHT,
) -> tuple[list[Candidate], dict[str, Any]]:
    settings = get_settings()
    run: EngineRun | None = None
    if writer is not None and not dry_run:
        run = writer.start_run(trigger=trigger, git_sha=_git_sha())

    candidates: list[Candidate] = []
    started = time.perf_counter()
    scanned = 0

    with ThreadPoolExecutor(max_workers=max_concurrent) as pool:
        futures = {
            pool.submit(
                scan_symbol, t, period, spec.days, settings, strength_hit_rates, extended_weight
            ): t
            for t in symbols
        }
        for future in as_completed(futures):
            cand = future.result()
            if cand is None:
                continue
            scanned += 1
            if direction_gate == "bullish" and cand.window.final_score < 0:
                continue
            if direction_gate == "bearish" and cand.window.final_score > 0:
                continue
            candidates.append(cand)

    candidates.sort(key=lambda c: c.sort_key)
    failed = len(symbols) - scanned
    elapsed = time.perf_counter() - started
    tier_counts = Counter(c.tier for c in candidates)
    logger.info(
        "optimal_scan[%s]: %d symbols, %d scanned, tiers %s, %.1fs",
        spec.label,
        len(symbols),
        scanned,
        dict(sorted(tier_counts.items())),
        elapsed,
    )

    llm_applied = 0
    if not dry_run and candidates:
        top_for_llm = [c for c in candidates if c.tier in LLM_TIERS][:max_llm_candidates]
        for cand in top_for_llm:
            try:
                _synthesize(cand, period, settings, strength_hit_rates)
                if writer is not None and run is not None:
                    writer.ensure_symbol(cand.ticker)
                    writer.write_signal(run, cand.record)
                llm_applied += 1
            except Exception as exc:  # LLM/network failures are per-ticker
                logger.warning("LLM synthesis failed for %s: %s", cand.ticker, exc)

        if compute_matrix:
            for cand in candidates[:MATRIX_TOP_N]:
                try:
                    matrix = build_matrix_for_symbol(cand.ticker, settings)
                    if cand.record and matrix:
                        cand.record.matrix = matrix
                        if writer is not None and run is not None:
                            writer.write_signal(run, cand.record)
                except Exception as exc:
                    logger.warning("matrix: %s failed: %s", cand.ticker, exc)

        candidates.sort(key=lambda c: c.sort_key)

    if writer is not None and run is not None:
        writer.finish_run(
            run,
            symbols_total=len(symbols),
            symbols_ok=scanned,
            symbols_failed=failed,
            llm_provider=settings.llm_provider,
            status="ok" if failed == 0 else "partial",
        )

    stats = {
        "ok": scanned,
        "failed": failed,
        "elapsed": elapsed,
        "llm_applied": llm_applied,
        "tiers": dict(tier_counts),
        "extended_weight": extended_weight,
    }
    return candidates, stats


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def _output_path(spec: HorizonSpec, suffix: str) -> Path:
    stamp = datetime.date.today().strftime("%Y%m%d")
    return OUTPUT_DIR / f"optimal_{spec.label}_candidates_{stamp}.{suffix}"


def volume_summary(candidates: list[Candidate]) -> dict[str, Any]:
    events = sorted((c.window.window_signal_events for c in candidates), reverse=True)
    if not events:
        return {}
    top = max(candidates, key=lambda c: c.window.window_signal_events)
    return {
        "total": sum(events),
        "max": events[0],
        "max_ticker": top.ticker,
        "p90": events[len(events) // 10],
        "median": statistics.median(events),
        "min": events[-1],
        "flag_only_total": sum(c.window.flag_only_events for c in candidates),
        "fib_total": sum(c.window.fib_events for c in candidates),
        "ichimoku_event_total": sum(c.window.ichimoku_events for c in candidates),
        "ichimoku_state_total": sum(c.window.ichimoku_state_hits for c in candidates),
        **{f"at_least_{m}": sum(1 for e in events if e >= m) for m in SIGNAL_VOLUME_MARKS},
    }


def _fmt_context(c: Candidate) -> str:
    ctx = c.context
    parts = []
    if ctx.get("leg"):
        parts.append(f"{ctx['leg']}-leg depth {ctx['running_depth']:.2f}")
    if ctx.get("cloud_position"):
        parts.append(f"{ctx['cloud_position']} cloud")
    if ctx.get("close_vs_sma200_atr") is not None:
        parts.append(f"SMA200 {ctx['close_vs_sma200_atr']:+.1f} ATR")
    return "; ".join(parts) or "-"


def write_markdown_report(spec: HorizonSpec, bullish, bearish, top_n: int, stats: dict) -> Path:
    output_file = _output_path(spec, "md")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    sector_map = load_sector_mapping()
    everyone = sorted(bullish + bearish, key=lambda c: c.sort_key)
    vol = volume_summary(everyone)
    tiers = Counter(c.tier for c in everyone)
    threshold_counts = Counter(t for c in everyone for t in c.thresholds)

    with open(output_file, "w") as f:
        f.write(f"# Optimal {spec.title} Candidate Report\n\n")
        f.write(f"**Scanned:** {datetime.datetime.now().isoformat()}  \n")
        f.write(f"**Window:** last {spec.days} trading bars  \n")
        f.write(
            f"**Tickers tiered:** {len(everyone)} ({stats['failed']} failed to fetch or had no window)  \n"
        )
        f.write(f"**Bullish / bearish:** {len(bullish)} / {len(bearish)}  \n")
        f.write(f"**Flag-only score weight:** {stats['extended_weight']}\n\n")
        f.write(
            "Scores come from the default detectors. Fibonacci and Ichimoku events beyond the "
            "default golden-pocket hold are flag-only (no measured edge; see "
            "homebase/harness/FIBONACCI.md §4 and FIB-ICHIMOKU-MA.md §4.2). They are counted and "
            "flagged below, not scored. Cloud position and SMA-200 are risk context, not direction.\n\n"
        )

        f.write("## Tiers\n\n| Tier | Meaning | Tickers |\n|---|---|---|\n")
        for t in TIER_ORDER:
            f.write(f"| {t} | {TIER_NAMES[t]} | {tiers.get(t, 0)} |\n")

        if vol:
            f.write("\n## Window signal volume\n\n")
            f.write("Every signal on every bar of the window counts once.\n\n")
            f.write("| Measure | Value |\n|---|---|\n")
            f.write(f"| Total across universe | {vol['total']:,} |\n")
            f.write(f"| Max | {vol['max']} ({vol['max_ticker']}) |\n")
            f.write(f"| 90th percentile | {vol['p90']} |\n")
            f.write(f"| Median | {vol['median']:.0f} |\n")
            f.write(f"| Min | {vol['min']} |\n")
            for m in SIGNAL_VOLUME_MARKS:
                f.write(f"| Tickers with {m}+ | {vol[f'at_least_{m}']} |\n")
            f.write(f"| Flag-only events | {vol['flag_only_total']:,} |\n")
            f.write(f"| Fibonacci events | {vol['fib_total']:,} |\n")
            f.write(f"| Ichimoku events | {vol['ichimoku_event_total']:,} |\n")
            f.write(
                f"| Ichimoku every-bar states (default detector, defect D2) | {vol['ichimoku_state_total']:,} |\n"
            )

        f.write("\n## Thresholds crossed\n\n| Threshold | Tickers |\n|---|---|\n")
        for name, count in threshold_counts.most_common():
            f.write(f"| {name} | {count} |\n")

        def write_section(title, rows):
            f.write(f"\n## {title}\n\n")
            f.write(
                "| Rank | Ticker | Tier | Confidence | Window Score | Window Signals | Fib | Ichi "
                "| Latest | Transitions | Thresholds | Context | Sector |\n"
            )
            f.write("|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
            for i, c in enumerate(rows, 1):
                conf = f"{c.confidence * 100:.1f}%" if c.confidence is not None else "N/A"
                w = c.window
                f.write(
                    f"| {i} | {c.ticker} | {c.tier} | {conf} | {w.final_score:.3f} "
                    f"| {w.window_signal_events} | {w.fib_events} | {w.ichimoku_events} "
                    f"| {c.total_signals} | {w.transition_count} "
                    f"| {', '.join(t for t in c.thresholds if not t.startswith('VOLUME_')) or '-'} "
                    f"| {_fmt_context(c)} | {sector_map.get(c.ticker, 'N/A')} |\n"
                )

        write_section(f"Top {top_n} bullish", bullish[:top_n])
        write_section(f"Top {top_n} bearish", bearish[:top_n])

        f.write("\n## Every ticker by tier\n\n")
        for t in TIER_ORDER:
            members = [c for c in everyone if c.tier == t]
            if not members:
                continue
            f.write(f"### Tier {t} — {TIER_NAMES[t]} ({len(members)})\n\n")
            f.write(
                ", ".join(
                    f"{c.ticker} ({'+' if c.window.final_score >= 0 else '-'}{abs(c.window.final_score):.2f}"
                    f"/{c.window.window_signal_events})"
                    for c in members
                )
            )
            f.write("\n\n")

    logger.info("Wrote optimal report to %s", output_file)
    return output_file


def write_json_report(spec: HorizonSpec, bullish, bearish, stats: dict) -> Path:
    sector_map = load_sector_mapping()

    def row(c: Candidate) -> dict[str, Any]:
        w = c.window
        return {
            "ticker": c.ticker,
            "sector": sector_map.get(c.ticker, "N/A"),
            "tier": c.tier,
            "direction": c.direction,
            "thresholds": list(c.thresholds),
            "context": c.context,
            "final_score": round(w.final_score, 4),
            "avg_score": round(w.avg_score, 4),
            "trend_score": round(w.trend_score, 4),
            "bull_bars": w.bull_bars,
            "bear_bars": w.bear_bars,
            "total_bars": w.total_bars,
            "categories": w.category_diversity,
            "transitions": w.transition_count,
            "window_signal_events": w.window_signal_events,
            "window_unique_signals": w.window_unique_signals,
            "flag_only_events": w.flag_only_events,
            "fib_events": w.fib_events,
            "fib_scales": list(w.fib_scales),
            "ichimoku_events": w.ichimoku_events,
            "ichimoku_state_hits": w.ichimoku_state_hits,
            "category_events": w.category_events,
            "fib_ichimoku_signals": sorted(
                n for n in w.window_signal_names if n.startswith(("FIB", "ICHIMOKU"))
            ),
            "bull_count": c.bull_count,
            "bear_count": c.bear_count,
            "signals": c.total_signals,
            "data_quality": c.data_quality_score,
            "confidence": c.confidence,
            "latest_signal_names": sorted({s.signal for s in c.latest_signals})[:12],
            "bar_ts": c.bar_ts,
        }

    out = _output_path(spec, "json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "horizon_days": spec.days,
        "window_bars": spec.days,
        "stats": {k: v for k, v in stats.items() if k != "elapsed"}
        | {"elapsed": round(stats["elapsed"], 1)},
        "volume": volume_summary(bullish + bearish),
        "bullish": [row(c) for c in bullish],
        "bearish": [row(c) for c in bearish],
    }
    out.write_text(json.dumps(payload, indent=1, default=str))
    return out


def print_summary(spec: HorizonSpec, bullish, bearish, top_n):
    print(f"\n📅 Optimal {spec.title} Candidates (top {top_n} each side)\n")
    header = "| Rank | Ticker | Tier | Confidence | Window Score | Win Sig | Fib | Ichi |"
    rule = "|------|--------|------|------------|--------------|---------|-----|------|"
    for title, rows in (("Bullish", bullish), ("Bearish", bearish)):
        print(f"## {title}\n")
        print(header)
        print(rule)
        for i, c in enumerate(rows[:top_n], 1):
            conf = f"{c.confidence * 100:.1f}%" if c.confidence else "N/A"
            w = c.window
            print(
                f"| {i:2d} | {c.ticker:6s} | {c.tier:4s} | {conf:>10s} | {w.final_score:>12.3f} | "
                f"{w.window_signal_events:7d} | {w.fib_events:3d} | {w.ichimoku_events:4d} |"
            )
        print()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def build_parser(spec: HorizonSpec) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=f"Optimal {spec.title} candidate scanner ({spec.days}-bar window).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--seed", default="seed/universe_symbols.csv")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP_N)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--direction", choices=["bullish", "bearish", "both"], default="both")
    parser.add_argument("--skip-calibration", action="store_true")
    parser.add_argument("--calibration-symbols", nargs="+", default=None)
    parser.add_argument("--calibration-period", default=DEFAULT_CALIBRATION_PERIOD)
    parser.add_argument("--period", default=DEFAULT_SCAN_PERIOD)
    parser.add_argument("--write-supabase", action="store_true")
    parser.add_argument("--trigger", default="manual", choices=["cron", "manual", "backfill"])
    parser.add_argument("--max-concurrent", type=int, default=MAX_CONCURRENT_FETCHES)
    parser.add_argument("--matrix", action="store_true")
    parser.add_argument("--shard", metavar="INDEX/TOTAL")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--symbols", nargs="+", default=None, help="scan these tickers instead of --seed"
    )
    parser.add_argument("--max-llm-candidates", type=int, default=MAX_LLM_CANDIDATES)
    parser.add_argument(
        "--extended-weight",
        type=float,
        default=DEFAULT_EXTENDED_WEIGHT,
        help="score weight for the flag-only Fib/Ichimoku events (default 0: counted, not scored)",
    )
    return parser


def run(spec: HorizonSpec, argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser(spec).parse_args(argv)

    symbols = sorted(set(args.symbols or load_symbols_from_csv(args.seed)))
    if args.shard:
        shard_index, shard_total = parse_shard_spec(args.shard)
        symbols = apply_shard(symbols, shard_index, shard_total)
    if args.limit:
        symbols = symbols[: args.limit]
    logger.info("Loaded %d symbols for %d-bar window", len(symbols), spec.days)

    cal_symbols = args.calibration_symbols or symbols
    strength_hit_rates = _ensure_calibration(
        spec, cal_symbols, args.calibration_period, skip=args.skip_calibration
    )
    if strength_hit_rates is None:
        logger.warning("Proceeding without calibration weights")

    gate_direction = None if args.direction == "both" else args.direction
    writer = SupabaseWriter() if args.write_supabase and not args.dry_run else None

    try:
        candidates, stats = scan_optimal_universe(
            symbols=symbols,
            spec=spec,
            period=args.period,
            writer=writer,
            trigger=args.trigger,
            dry_run=args.dry_run,
            max_concurrent=args.max_concurrent,
            compute_matrix=args.matrix,
            direction_gate=gate_direction,
            strength_hit_rates=strength_hit_rates,
            max_llm_candidates=args.max_llm_candidates,
            extended_weight=args.extended_weight,
        )
    finally:
        if writer:
            writer.close()

    bullish = sorted((c for c in candidates if c.window.final_score >= 0), key=lambda c: c.sort_key)
    bearish = sorted((c for c in candidates if c.window.final_score < 0), key=lambda c: c.sort_key)

    output_path = write_markdown_report(spec, bullish, bearish, args.top, stats)
    write_json_report(spec, bullish, bearish, stats)
    print_summary(spec, bullish, bearish, args.top)

    vol = volume_summary(candidates)
    print(
        f"Stats: {stats['ok']} tiered {dict(sorted(stats['tiers'].items()))}, "
        f"{stats['llm_applied']} LLM synth, {stats['failed']} failed, {stats['elapsed']:.1f}s"
    )
    if vol:
        print(
            f"Window signals: max {vol['max']} ({vol['max_ticker']}), p90 {vol['p90']}, "
            f"median {vol['median']:.0f}, total {vol['total']:,} "
            f"(flag-only {vol['flag_only_total']:,}, fib {vol['fib_total']:,}, "
            f"ichimoku events {vol['ichimoku_event_total']:,}, states {vol['ichimoku_state_total']:,})"
        )
    print(f"Report: {output_path}")


def main(argv: list[str] | None = None) -> None:
    run(MONTHLY, argv)


if __name__ == "__main__":
    main()
