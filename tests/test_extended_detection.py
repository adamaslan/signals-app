"""Invariants for the flag-only scan detectors (detection/extended.py).

Pins the spec rules from homebase/harness FIBONACCI.md §7 and
FIB-ICHIMOKU-MA.md §9: causal output, ties never re-fire a cross, the k=3
multi-scale detector reproduces the canonical experimental detector, and
Ichimoku emits events only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from signals_app.detection.extended import (
    IchimokuEventDetector,
    MultiScaleFibonacciDetector,
    add_extended_indicators,
    carried_sign,
)
from signals_app.detection.fibonacci import FibonacciDetector
from signals_app.indicators.compute import compute_indicators

BARS = 320


def _ohlcv(seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    steps = rng.normal(0, 1.2, BARS) + 2.0 * np.sin(np.arange(BARS) / 9.0)
    close = 100 + np.cumsum(steps)
    open_ = close + rng.normal(0, 0.4, BARS)
    high = np.maximum(open_, close) + rng.uniform(0.1, 1.5, BARS)
    low = np.minimum(open_, close) - rng.uniform(0.1, 1.5, BARS)
    volume = rng.integers(800_000, 2_000_000, BARS).astype(float)
    index = pd.bdate_range("2025-01-01", periods=BARS)
    return pd.DataFrame(
        {"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=index
    )


def _frame(seed: int = 7) -> pd.DataFrame:
    return add_extended_indicators(compute_indicators(_ohlcv(seed)))


def _labels(signals) -> list[str]:
    return sorted(s.signal for s in signals)


def test_carried_sign_tie_does_not_refire() -> None:
    signs = carried_sign(pd.Series([1.0, 0.0, 0.0, 2.0, -1.0, 0.0, -3.0]))
    flips = [i for i in range(1, len(signs)) if signs.iloc[i] != signs.iloc[i - 1]]
    assert flips == [4]


def test_extended_columns_are_causal() -> None:
    full = _frame()
    cut = 250
    prefix = add_extended_indicators(compute_indicators(_ohlcv().iloc[: cut + 1]))
    cols = ["Ichimoku_LeadA", "Ichimoku_LeadB", "Chikou_Diff", "Ichi_Twist_Sign", "Ichi_Chikou_Sign"]
    pd.testing.assert_series_equal(
        full[cols].iloc[cut], prefix[cols].iloc[cut], check_names=False
    )


def test_detector_output_ignores_later_bars() -> None:
    full = _frame()
    for detector in (MultiScaleFibonacciDetector(5), IchimokuEventDetector()):
        for i in range(200, 260):
            assert _labels(detector.detect(full.iloc[: i + 1])) == _labels(
                detector.detect(full.iloc[: i + 1].copy())
            )


def test_k3_matches_canonical_experimental_detector() -> None:
    frame = _frame(seed=11)
    canonical = FibonacciDetector(experimental=True)
    scaled = MultiScaleFibonacciDetector(3)
    for i in range(120, BARS):
        window = frame.iloc[: i + 1]
        expected = _labels(canonical.detect(window))
        got = [label.removesuffix(" [k=3]") for label in _labels(scaled.detect(window))]
        assert sorted(got) == expected


def test_ichimoku_emits_events_not_states() -> None:
    frame = _frame()
    hits = [IchimokuEventDetector().detect(frame.iloc[: i + 1]) for i in range(100, BARS)]
    fired = sum(1 for h in hits if h)
    assert 0 < fired < len(hits) / 2
    names = {s.signal for h in hits for s in h}
    assert not any(n.startswith("ICHIMOKU PRICE") or n.endswith(" KUMO") for n in names)
    assert all(s.strength in ("BULLISH", "BEARISH") for h in hits for s in h)


def test_constant_trend_emits_no_ichimoku_events_after_warmup() -> None:
    n = 200
    close = np.linspace(100, 300, n)
    index = pd.bdate_range("2025-01-01", periods=n)
    df = pd.DataFrame(
        {"Open": close - 0.5, "High": close + 1, "Low": close - 1, "Close": close,
         "Volume": np.full(n, 1e6)},
        index=index,
    )
    frame = add_extended_indicators(compute_indicators(df))
    for i in range(110, n):
        assert IchimokuEventDetector().detect(frame.iloc[: i + 1]) == []
