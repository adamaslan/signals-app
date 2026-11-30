"""Flag-only Fibonacci and Ichimoku *events* for the optimal-window scans.

Not part of get_default_detectors(); only scripts/scan_optimal_*.py run these.
Every rule follows the canonical specs in homebase/harness:

- FIBONACCI.md §2, §3, §7: confirmed-pivot legs >= 3 x ATR, direction-aware
  levels, the 7-ratio set, events never proximity. This module reuses the
  canonical math and the canonical FibonacciDetector's event rules unchanged.
  The only addition is §11.3's multi-scale pivots: the same detector run on
  legs built from pivot windows k in FIB_PIVOT_SCALES. Each scale is a new
  variant, so every signal here is flag-only (experimental) and labelled with
  its scale.
- FIB-ICHIMOKU-MA.md §5.2, §5.4, §9: Ichimoku fixed at 9/26/52, events only
  (Kumo breakout/breakdown, Kumo twist on the leading cloud, causal Chikou
  cross), the sign-flip cross rule so ties never re-fire, graded
  BULLISH/BEARISH (not STRONG), and no negative shifts. Cloud position,
  colour, thickness and distance are states: they are returned by
  ichimoku_state() as features and never emitted as signals.

The base IchimokuDetector's TK cross is not repeated here (one emission per
event, invariant T3).
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
import pandas as pd

from signals_app.config import SignalCategory, SignalStrength
from signals_app.detection.base import MutableSignal
from signals_app.detection.fibonacci import (
    MAX_SIGNALS_PER_BAR,
    TOLERANCE_ATR,
    FibonacciDetector,
)
from signals_app.detection.fibonacci import (
    MIN_BARS as FIB_MIN_BARS,
)
from signals_app.indicators.fibonacci import (
    GOLDEN_POCKET,
    MAX_LEGS,
    MIN_LEG_ATR,
    FibLeg,
    _alternating_pivots,
)
from signals_app.indicators.pivots import precompute_pivots

FIB_PIVOT_SCALES: Final[tuple[int, ...]] = (3, 5, 10, 21)
_PIVOT_POOL: Final[int] = 60

ICHIMOKU_DISPLACEMENT: Final[int] = 26
ICHIMOKU_MIN_BARS: Final[int] = 78  # 52 + 26: first bar with a current cloud
_FIB_REQUIRED: Final[tuple[str, ...]] = (
    "High",
    "Low",
    "Open",
    "Close",
    "ATR",
    "Volume",
    "Volume_MA_20",
)

# Sign-flip series added by add_extended_indicators(): (column, bull label, bear label).
_ICHIMOKU_EVENTS: Final[tuple[tuple[str, str, str], ...]] = (
    ("Ichi_CloudTop_Sign", "ICHIMOKU KUMO BREAKOUT", ""),
    ("Ichi_CloudBot_Sign", "", "ICHIMOKU KUMO BREAKDOWN"),
    ("Ichi_Twist_Sign", "ICHIMOKU KUMO TWIST BULL", "ICHIMOKU KUMO TWIST BEAR"),
    ("Ichi_Chikou_Sign", "ICHIMOKU CHIKOU CROSS UP", "ICHIMOKU CHIKOU CROSS DOWN"),
)


def _sf(val: object) -> float | None:
    """Safe float conversion — returns None on NaN/Inf/None."""
    try:
        v = float(val)  # type: ignore[arg-type]
        return None if (math.isnan(v) or math.isinf(v)) else v
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Indicator columns
# ---------------------------------------------------------------------------
def carried_sign(diff: pd.Series) -> pd.Series:
    """sign(diff) with zeros replaced by the last non-zero sign (sign-flip rule).

    A cross is a change between consecutive values of this series, so a tie
    that resolves back to the side it came from never fires (FIB-ICHIMOKU-MA
    §5.1, defect D4). Forward-fill only looks backward, so it stays causal.
    """
    sign = np.sign(diff).replace(0.0, np.nan)
    return sign.ffill()


def add_extended_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Append the leading cloud, causal Chikou and sign-flip columns.

    Needs compute_indicators() output (Ichimoku_Tenkan/Kijun/SpanA/SpanB).
    Every column uses only bars 0..i (no negative shift, invariant T1).
    """
    close = df["Close"]
    lead_a = (df["Ichimoku_Tenkan"] + df["Ichimoku_Kijun"]) / 2.0
    # The unshifted Senkou B is the 52-bar midpoint; the current SpanB is it
    # shifted forward by 26, so undo that shift by recomputing it directly.
    lead_b = (df["High"].rolling(52).max() + df["Low"].rolling(52).min()) / 2.0
    cloud_top = df[["Ichimoku_SpanA", "Ichimoku_SpanB"]].max(axis=1, skipna=False)
    cloud_bot = df[["Ichimoku_SpanA", "Ichimoku_SpanB"]].min(axis=1, skipna=False)
    chikou_diff = close - close.shift(ICHIMOKU_DISPLACEMENT)
    cols = {
        "Ichimoku_LeadA": lead_a,
        "Ichimoku_LeadB": lead_b,
        "Chikou_Diff": chikou_diff,
        "Ichi_CloudTop_Sign": carried_sign(close - cloud_top),
        "Ichi_CloudBot_Sign": carried_sign(close - cloud_bot),
        "Ichi_Twist_Sign": carried_sign(lead_a - lead_b),
        "Ichi_Chikou_Sign": carried_sign(chikou_diff),
    }
    return pd.concat([df, pd.DataFrame(cols, index=df.index)], axis=1)


# ---------------------------------------------------------------------------
# Fibonacci: canonical events on multi-scale legs
# ---------------------------------------------------------------------------
def recent_legs_at_scale(
    df: pd.DataFrame, atr: float, pivot_window: int, max_legs: int = MAX_LEGS
) -> list[FibLeg]:
    """indicators.fibonacci.recent_legs, with the pivot window as a parameter.

    Same alternation, outside-bar and MIN_LEG_ATR rules. A pivot at bar j with
    window k is only found once bar j + k exists, so this stays causal.
    """
    if atr <= 0:
        return []
    pivots = _alternating_pivots(precompute_pivots(df, window=pivot_window, max_levels=_PIVOT_POOL))
    legs: list[FibLeg] = []
    for earlier, later in zip(reversed(pivots[:-1]), reversed(pivots[1:]), strict=True):
        if earlier.bar_index == later.bar_index:
            continue
        is_up = later.kind == "resistance"
        low, high = (earlier.price, later.price) if is_up else (later.price, earlier.price)
        if high - low < MIN_LEG_ATR * atr:
            continue
        legs.append(FibLeg(low=low, high=high, is_up=is_up, end_index=later.bar_index))
        if len(legs) == max_legs:
            break
    return legs


class MultiScaleFibonacciDetector(FibonacciDetector):
    """The canonical experimental fib events (hold, confluence hold, 0.786
    break, 1.618 target) on legs from one pivot scale, labelled ``[k=N]``.
    """

    def __init__(self, pivot_window: int) -> None:
        super().__init__(experimental=True)
        self._pivot_window = pivot_window

    def detect(self, df: pd.DataFrame) -> list[MutableSignal]:
        if len(df) < FIB_MIN_BARS or any(c not in df.columns for c in _FIB_REQUIRED):
            return []
        bar, prev = df.iloc[-1], df.iloc[-2]
        atr = _sf(bar["ATR"])
        values = [_sf(bar[c]) for c in ("High", "Low", "Open", "Close")]
        prev_close, prev_high, prev_low = _sf(prev["Close"]), _sf(prev["High"]), _sf(prev["Low"])
        if not atr or None in values or None in (prev_close, prev_high, prev_low):
            return []
        high, low, open_, close = values  # type: ignore[misc]
        legs = recent_legs_at_scale(df, atr, self._pivot_window)
        if not legs:
            return []

        leg = legs[0]
        tol = TOLERANCE_ATR * atr
        heavy = self._above_average_volume(bar)
        signals: list[MutableSignal] = []
        hold = self._confluence_hold(legs, leg, atr, tol, low, high, open_, close, heavy)
        hold = hold or self._golden_pocket_hold(leg, tol, low, high, open_, close, heavy)
        for event in (
            hold,
            self._break(leg, close, prev_close),
            self._target(leg, high, low, prev_high, prev_low),
        ):
            if event is not None:
                signals.append(event)
        for sig in signals:
            sig.signal = f"{sig.signal} [k={self._pivot_window}]"
        return signals[:MAX_SIGNALS_PER_BAR]


# ---------------------------------------------------------------------------
# Ichimoku: 9/26/52 events
# ---------------------------------------------------------------------------
class IchimokuEventDetector:
    """Kumo breakout/breakdown, Kumo twist and Chikou cross on the last bar."""

    def detect(self, df: pd.DataFrame) -> list[MutableSignal]:
        if len(df) < ICHIMOKU_MIN_BARS + 1 or "Ichi_Twist_Sign" not in df.columns:
            return []
        current, prev = df.iloc[-1], df.iloc[-2]
        signals: list[MutableSignal] = []
        for column, bull_label, bear_label in _ICHIMOKU_EVENTS:
            now, before = _sf(current[column]), _sf(prev[column])
            if now is None or before is None or now == before:
                continue
            crossed_up = before < 0 < now
            label = bull_label if crossed_up else bear_label
            if not label:
                continue
            signals.append(
                MutableSignal(
                    signal=label,
                    description=f"{label.title()} (9/26/52, sign-flip; flag-only, unproven edge)",
                    strength=(
                        SignalStrength.BULLISH if crossed_up else SignalStrength.BEARISH
                    ).value,
                    category=SignalCategory.ICHIMOKU.value,
                )
            )
        return signals


def get_extended_detectors() -> list[MultiScaleFibonacciDetector | IchimokuEventDetector]:
    """Flag-only event detectors the optimal scans run beside the default set."""
    return [*(MultiScaleFibonacciDetector(k) for k in FIB_PIVOT_SCALES), IchimokuEventDetector()]


# ---------------------------------------------------------------------------
# States (features for the report; never signals, never votes)
# ---------------------------------------------------------------------------
def fib_state(df: pd.DataFrame) -> dict[str, float | str | bool | None]:
    """Latest-bar fib context from the canonical (k=3) leg.

    ``running_depth`` is FIBONACCI.md §11.5's causal depth: how far price has
    retraced the leg since its end, as a fraction of the leg range.
    """
    empty = {"leg": None, "running_depth": None, "in_golden_pocket": False}
    if len(df) < FIB_MIN_BARS:
        return empty
    atr = _sf(df["ATR"].iloc[-1])
    if not atr:
        return empty
    legs = recent_legs_at_scale(df, atr, pivot_window=3)
    if not legs:
        return empty
    leg = legs[0]
    since_end = df.iloc[leg.end_index :]
    if leg.is_up:
        depth = (leg.high - float(since_end["Low"].min())) / leg.range
    else:
        depth = (float(since_end["High"].max()) - leg.low) / leg.range
    close = float(df["Close"].iloc[-1])
    pocket = sorted(leg.retracement(r) for r in GOLDEN_POCKET)
    return {
        "leg": "up" if leg.is_up else "down",
        "running_depth": round(depth, 3),
        "in_golden_pocket": pocket[0] - TOLERANCE_ATR * atr
        <= close
        <= pocket[1] + TOLERANCE_ATR * atr,
    }


def ichimoku_state(df: pd.DataFrame) -> dict[str, float | str | None]:
    """Latest-bar Ichimoku and SMA-200 regime context (FIB-ICHIMOKU-MA §5.4, §6.1)."""
    row = df.iloc[-1]
    atr = _sf(row.get("ATR"))
    close = _sf(row.get("Close"))
    span_a, span_b = _sf(row.get("Ichimoku_SpanA")), _sf(row.get("Ichimoku_SpanB"))
    lead_a, lead_b = _sf(row.get("Ichimoku_LeadA")), _sf(row.get("Ichimoku_LeadB"))
    sma200 = _sf(row.get("SMA_200"))
    state: dict[str, float | str | None] = {
        "cloud_position": None,
        "cloud_dist_atr": None,
        "cloud_thickness_atr": None,
        "cloud_colour_now": None,
        "cloud_colour_lead": None,
        "close_vs_sma200_atr": None,
    }
    if not atr or close is None:
        return state
    if span_a is not None and span_b is not None:
        top, bot = max(span_a, span_b), min(span_a, span_b)
        if close > top:
            state["cloud_position"], dist = "above", close - top
        elif close < bot:
            state["cloud_position"], dist = "below", close - bot
        else:
            state["cloud_position"], dist = "inside", 0.0
        state["cloud_dist_atr"] = round(dist / atr, 2)
        state["cloud_thickness_atr"] = round((top - bot) / atr, 2)
        state["cloud_colour_now"] = "green" if span_a >= span_b else "red"
    if lead_a is not None and lead_b is not None:
        state["cloud_colour_lead"] = "green" if lead_a >= lead_b else "red"
    if sma200 is not None:
        state["close_vs_sma200_atr"] = round((close - sma200) / atr, 2)
    return state
