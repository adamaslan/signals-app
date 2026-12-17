"""Offline tests for scripts/gate_selectivity.py and scripts/llm_spend_guard.py.

No network: these exercise the pure gate arithmetic on hand-made rows.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import gate_selectivity as gs  # noqa: E402
import llm_spend_guard as lsg  # noqa: E402
from signals_engine_single import PUBLISH_MIN_CONFLUENCE_SCORE  # noqa: E402


def row(t="X", dq=0.9, n=5, score=0.5):
    return gs.GateInputs(t, dq, n, score)


def test_passes_requires_data_quality_and_signal_count():
    assert gs.passes(row(dq=0.69), PUBLISH_MIN_CONFLUENCE_SCORE) is False
    assert gs.passes(row(n=2), PUBLISH_MIN_CONFLUENCE_SCORE) is False
    assert gs.passes(row(), PUBLISH_MIN_CONFLUENCE_SCORE) is True


def test_passes_uses_absolute_score_when_direction_is_none():
    assert gs.passes(row(score=-0.5), 0.35) is True
    assert gs.passes(row(score=0.2), 0.35) is False


def test_direction_splits_the_sign():
    assert gs.passes(row(score=-0.5), 0.35, direction="bullish") is False
    assert gs.passes(row(score=0.5), 0.35, direction="bullish") is True
    assert gs.passes(row(score=0.5), 0.35, direction="bearish") is False
    assert gs.passes(row(score=-0.5), 0.35, direction="bearish") is True


def test_selectivity_pass_rate_falls_as_threshold_rises():
    rows = [row(score=s) for s in (0.1, 0.4, 0.6, 0.8, 1.2)]
    report = gs.selectivity(rows)
    passed = [r["passed"] for r in report]
    assert passed == sorted(passed, reverse=True)
    assert report[0]["score_threshold"] == PUBLISH_MIN_CONFLUENCE_SCORE
    assert report[0]["passed"] == 4  # everything above 0.35 in absolute value


def test_selectivity_handles_empty_input():
    assert all(r["pass_rate"] == 0.0 for r in gs.selectivity([]))


def test_spend_report_counts_gated_names_not_capped_calls():
    rows = [row(t=str(i), score=0.9) for i in range(300)] + [row(t="low", score=0.1)]
    rep = lsg.spend_report(rows, cap=200, score_threshold=PUBLISH_MIN_CONFLUENCE_SCORE)
    assert rep.gated == 300          # what a live run would call
    assert rep.calls_within_cap == 200
    assert rep.over_cap == 100


def test_spend_report_within_cap():
    rows = [row(score=0.9)] * 3
    rep = lsg.spend_report(rows, cap=200, score_threshold=PUBLISH_MIN_CONFLUENCE_SCORE)
    assert rep.over_cap == 0
    assert rep.calls_within_cap == 3


def test_gate_csv_round_trip(tmp_path):
    p = tmp_path / "gate.csv"
    p.write_text("ticker,data_quality,total_signals,score\nAAA,0.9000,4,0.5000\nBBB,0.5000,4,0.9000\n")
    rows = lsg.read_gate_csv(p)
    assert [r.ticker for r in rows] == ["AAA", "BBB"]
    assert rows[0].score == pytest.approx(0.5)
    rep = lsg.spend_report(rows, cap=10, score_threshold=PUBLISH_MIN_CONFLUENCE_SCORE)
    assert rep.gated == 1            # BBB fails the data-quality floor
