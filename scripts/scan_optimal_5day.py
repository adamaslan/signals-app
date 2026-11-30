#!/usr/bin/env python3
"""Optimal Five-Day candidate scanner — the monthly scanner over a 5-bar window.

Same pipeline, tiers, Fibonacci/Ichimoku detectors and flags as
scan_optimal_monthly.py; only the window and the calibration horizon change
(calibration/strength_hit_rates_5d.json, built on first run unless
--skip-calibration). Writes docs/optimal_5day_candidates_YYYYMMDD.{md,json}.

Usage:
    python scripts/scan_optimal_5day.py --dry-run --skip-calibration
    python scripts/scan_optimal_5day.py --symbols AAPL MSFT NVDA --dry-run
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.scan_optimal_monthly import HorizonSpec, run  # noqa: E402

SPEC = HorizonSpec(days=5, label="5day", title="Five-Day")


def main(argv: list[str] | None = None) -> None:
    run(SPEC, argv)


if __name__ == "__main__":
    main()
