---
Date: 2026-09-23
Plan: docs/frontend-robustness-large-universe.md
---

# Session summary: frontend robustness, 3 phases

## PRs (stacked; retarget each to `main` as the one below merges)

| Phase | PR | Base | Scope |
|---|---|---|---|
| 1 | [#26](https://github.com/adamaslan/signals-app/pull/26) `fix/universe-dev-robustness` | `main` | F11 StrictMode auto-run, F12 15s chunk timeout + abort + progress, stuck-run sweep, error boundaries, dev perf footer |
| 2 | [#27](https://github.com/adamaslan/signals-app/pull/27) `feat/universe-view-at-scale` | #26 | A1 summary strip, A2 grouped/collapsed/density heatmap, A3 filter + windowed table, `universeView.ts` (16 tests) |
| 3 | [#28](https://github.com/adamaslan/signals-app/pull/28) `feat/deep-dive-8-slot-matrix` | #27 | B1 fixed-slot timeframe matrix, B2 top-line bar + computed dates |

Merge order: #26, then #27, then #28.

## Verification

- Ran on every phase: `tsc --noEmit`, Vitest (56/56), `next build`. All clean.
- Not run: browser checks, Playwright, `e2e/scale.spec.ts` (plan §5 step 7 not added). F11 is fixed by code reasoning, not reproduced.

## Failure modes (plan §0)

Fixed: F1, F2, F3, F6, F8, F11, F12 = 7 of 12 (target was 6).
Open: F4 (timeline summaries-only load), F5 (timeline dates), F7 (absolute bar times in table), F9 (per-timeframe windows), F10 (gated/uncovered/failed reasons).

## Not done

- B2 per-timeframe window context: needs backend fields `bars`, `window_start`, `window_end`.
- B1 renders 6 slots, not 8. The 5Y/MAX expansion is only in uncommitted work on `feat/trigger-universe-scan`. The matrix reads `TIMEFRAMES.length`, so it becomes 8 automatically once that lands.
- A4, A5, B3, B4, B5, Dexie summary table, run pruning.

## Caveats

- Heatmap density thresholds (60 / 400) are the plan's untested guesses.
- The summary-strip segment filter and the table's own filter bar are separate states, not one shared filter.
- `tests/test_scan_universe_report.py::TestRenderers::test_markdown_has_sections_and_symbols` was failing before this work (confirmed on `6c91a62`).
- Phase 1 carries the cherry-picked `feat: trigger real universe scans` commit because `main` lacks it.
- PR #25 overlaps #26 on `web/src/lib/universe.ts`; expect a rebase after one merges.
- The original `signals-app` checkout still holds uncommitted work from several sessions (8-timeframe expansion, older TODO.md edits). It was left untouched.

## Next steps

1. Run the app under `next dev` and tick the manual boxes in each PR (F11 repro, 954-name heatmap height, deep-dive slots).
2. Add `web/e2e/scale.spec.ts`.
3. Decide what to do with the uncommitted work on `feat/trigger-universe-scan`.
