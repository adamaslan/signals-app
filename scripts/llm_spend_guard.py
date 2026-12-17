#!/usr/bin/env python3
"""LLM spend guard: how many LLM calls would a live scan make, before it makes them?

Proposal #19 from docs/nwf-25-provocative-scripts-2026-12-17.md (homebase PR #227).

In signals_engine_single.scan_symbol, a live (non-dry) run calls the LLM once for
every name that passes the publication gate. --max-llm-candidates only clears the
results afterwards, so it does not limit the calls. This script counts the calls a
live run would make and exits 1 if that exceeds --cap. It never calls the LLM.

It reads the per-symbol gate inputs written by gate_selectivity.py --csv, so
nothing is fetched twice:

    python scripts/gate_selectivity.py --seed seed/universe_symbols.csv --csv /tmp/gate.csv
    python scripts/llm_spend_guard.py /tmp/gate.csv --cap 200
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import signals_engine_single as eng  # noqa: E402

from gate_selectivity import GateInputs, passes  # noqa: E402


@dataclass(frozen=True)
class SpendReport:
    universe: int
    gated: int        # calls a live run would make (no cap applied)
    cap: int
    calls_within_cap: int

    @property
    def over_cap(self) -> int:
        return max(0, self.gated - self.cap)


def read_gate_csv(path: Path) -> list[GateInputs]:
    with open(path, newline="") as fh:
        return [
            GateInputs(r["ticker"], float(r["data_quality"]), int(r["total_signals"]), float(r["score"]))
            for r in csv.DictReader(fh)
        ]


def spend_report(rows: list[GateInputs], cap: int, score_threshold: float) -> SpendReport:
    """Count gated names, i.e. LLM calls a live run makes before any cap is applied."""
    gated = sum(1 for r in rows if passes(r, score_threshold))
    return SpendReport(
        universe=len(rows),
        gated=gated,
        cap=cap,
        calls_within_cap=min(gated, cap),
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("gate_csv", type=Path, help="Output of gate_selectivity.py --csv")
    p.add_argument("--cap", type=int, default=eng.MAX_LLM_CANDIDATES,
                   help=f"Calls you are willing to make (default {eng.MAX_LLM_CANDIDATES})")
    p.add_argument("--score-threshold", type=float, default=eng.PUBLISH_MIN_CONFLUENCE_SCORE)
    args = p.parse_args()

    if not args.gate_csv.exists():
        raise SystemExit(f"No such file: {args.gate_csv}. Run gate_selectivity.py --csv first.")
    rep = spend_report(read_gate_csv(args.gate_csv), args.cap, args.score_threshold)

    print(f"universe={rep.universe}  live-run LLM calls={rep.gated}  cap={rep.cap}")
    if rep.over_cap:
        print(f"OVER CAP by {rep.over_cap}: the engine's --max-llm-candidates does not stop these calls.")
        print("Run with --dry-run, or narrow the universe, or raise the gate, before a live run.")
        sys.exit(1)
    print("within cap")


if __name__ == "__main__":
    main()
