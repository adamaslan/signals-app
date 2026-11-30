---
date: 2026-10-03
scope: signals-app PR queue (#43, #44, #45) + feat/eval-detector
---

# Session Summary — 2026-10-03

## Features shipped / in flight

| Item | Status | Notes |
|---|---|---|
| **#43** — data(universe): add 37 tickers to scan universe | Open, MERGEABLE, all checks green | No bot findings to fix. |
| **#44** — fix(trend): single 50/200 cross, tie-safe crosses, TK graded BULLISH/BEARISH | Open, MERGEABLE, all checks green | Base: `main`. One flagged review comment turned out to be a CodeRabbit badge/image link, not a real finding — nothing to fix. |
| **#45** — feat(ichimoku): cloud states out of the vote (spec §8 row 2) | Open, MERGEABLE, all checks green | Base: `fix/trend-row1-correctness` (#44) — **stacked**, not on `main`. CodeRabbit review skipped (disabled for this base branch). |
| `feat/eval-detector` (local branch) | Pushed, **no PR yet** | Depends on `Ichimoku_CloudPos`, which only exists after #45 merges. Adds `scripts/eval_detector.py`, 4 hypothesis reports (H1/H3/H4 run, H2 not implemented), `tests/test_eval_detector.py` (18 passing). |
| Live engine pass (production) | Ran successfully | written=975, skipped=58, failed=0, hits=95. Verified only via public API for one ticker — not yet confirmed by a direct Neon query. |
| mcp-finance1 #48 | Open | Chikou look-ahead guard + import fix. Tests local-only. |
| holdemfoldem #18 | Open, mergeable at last check | Fib dedup/ATR/enum fix. API not redeployed. |

## PR merge order (dependency-driven)

Stack is `main → #44 → #45 → feat/eval-detector`. Correct merge order:
1. **#43** (independent, no shared files) — merge any time.
2. **#44** first among the stack (base of #45).
3. **#45** next — rebase onto post-#44 `main` before merging.
4. **feat/eval-detector** — open PR only after #45 merges (needs `Ichimoku_CloudPos` in `main`); currently blocked by the 3-PR cap anyway.

## TODOs

### Blocked / parked
- **Open the eval PR** — blocked on a free PR slot (cap is 3; #43/#44/#45 occupy it) *and* on #45 merging first (hard dependency on `Ichimoku_CloudPos`).
  ```bash
  cd ~/code/signals-app-evaldet && gh pr create --base main --head feat/eval-detector \
    --title "feat(eval): generalized detector evaluator + H1/H3/H4 reports" \
    --body "Adds scripts/eval_detector.py and four pre-registered hypothesis reports under docs/. H1, H3, H4 are KILL on full history with wide intervals; H2 not run."
  ```
- **H2 hypothesis** — not implemented; the §6.2 level field doesn't exist yet.
- **holdemfoldem-api redeploy** — blocked on #18 merging plus an explicit go-ahead (production deploy).

### Needs verification
- **Engine pass in Neon** (read-only):
  ```sql
  SELECT mode, count(*) AS runs, max(started_at) AS latest FROM engine_runs GROUP BY mode;
  ```
  Expect a `live` row dated 2026-10-03.
- **CI on #48 (mcp-finance1) / #18 (holdemfoldem) / #45** — none of these fixes have been observed passing in CI yet, only locally (for #48/#18) or via `gh pr checks` (for #45, which is green).
- **`signals_engine_single.py`** still emits the old kumo-states-in-vote signals — the #45 change hasn't been ported there.

### Known caveats (full detail in `docs/caveats/2026-10-03-ichimoku-fib-eval-engine-pass.md`)
- H1/H3/H4 are KILL on point estimates, but 95% CIs are wider than the goal-to-kill gap — could be discarding a real edge or trusting a null one.
- Eval used laptop-cached yfinance data (940/954 tickers) — not CI-grade, missing 14 tickers.
- H3 tests a column rule on `Ichimoku_CloudPos`, not the original kumo-breakdown detector (accepted, won't fix).
- mcp-finance1 main checkout has unrelated foreign uncommitted WIP (not part of any of these PRs).

## This turn's open question (unresolved)

User said "fix bugs merge prs" then "continue" before any merge happened. Per `wait-merge1`/`bugmerge1` discipline: **no bot-flagged defects were found to fix** on #43/#44/#45 (the one flagged item on #44 was a false positive). So "fix bugs" has nothing to do — the queue is clean. "Merge PRs" is still open: ready to merge #44 → rebase #45 → merge #45, then rebase `main` into #43 if needed and merge, **pending your go-ahead** since merges weren't yet confirmed before the request pivoted to this summary.
