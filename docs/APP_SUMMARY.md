# signals-app — Summary, Features, TODOs

**Written:** 2026-09-26 · **Against:** `main` at `e56f603` (#35) · Built from the wiki
(`wiki/`), `docs/app-overview.md`, `docs/TODO.md`, the workflows, and live checks on
2026-09-25/26. Where an older doc disagrees with the code, this page follows the code.

## 1. What it is

A technical-analysis signal engine for equities. Every weekday after the US close it
scans a **954-ticker universe**, runs **18 detectors** per ticker, scores how many
independent signal *families* agree, **rejects most tickers**, and only then pays an
LLM to write up the survivors. Results land in Supabase and are read by a static
Next.js dashboard. Single-user, local-first: browser IndexedDB (Dexie) holds personal
state, Supabase holds the shared signal data.

The idea everything else follows from: **the publication gate runs before LLM
synthesis.** ~58 % of tickers exit at the gate having cost nothing in LLM spend.

| | |
|---|---|
| Universe | 954 tickers — equities, ETFs, leveraged/inverse, a little crypto (`seed/universe_symbols.csv`) |
| Cadence | Scan weekdays 21:25 UTC · calibrate Sat 06:00 UTC · retrain scorer Sat 07:00 UTC |
| Publication rate | ~42 % of scanned tickers (403 of 954 on the 2026-08-20 dry run) |
| Backend | Python 3.12, FastAPI, `src/signals_app/` |
| Frontend | Next.js 15 / React 19, `web/`, static export |
| Storage | Supabase Postgres (RLS on user data); local SQLite + IndexedDB |
| LLM | OpenRouter (Gemini Flash) → Gemini → rule-based fallback |
| Hosting | GitHub Pages (live) · Vercel (PR #37, not yet in production) |

## 2. Pipeline

```text
L1 fetch       yfinance OHLCV (<20 bars → tallied as insufficient_bars)
L2 indicators  RSI, MACD, ADX, ATR, Bollinger, Ichimoku, Stochastic, OBV/CMF, pivots + data-quality score
L3 detect      18 detectors, each isolated — one failure sets a degraded flag, never a crash
L4 score       family confluence (+ optional learned scorer: rank_pct, p_outperform)
   ── PUBLICATION GATE ──  data quality ≥ 0.7, ≥ 3 signals, confluence threshold, EV gate
L5 synthesize  LLM writes direction, confidence, evidence + counter-evidence
L6 persist     signals, detector_hits (all tickers), engine_runs
```

Failure isolation applies twice: detectors within a ticker, tickers within a run.

## 3. Features

### Engine
- **18 detectors** in 4 categories — trend (9), momentum (6), volume (3) — several sweeping
  parameter grids, so up to ~166 distinct firings per ticker. Catalog:
  `wiki/entities/detector-catalog.md`.
- **Family confluence** — signals grouped into 5 families; the score counts agreeing
  *families*, and bearish "overbought/extended" votes are zeroed in an uptrend regime.
- **Learned scorer (P2–P7)** — logistic model, purged walk-forward CV, isotonic
  calibration, `rank_pct` and `p_outperform` on every scored signal, EV gate, weekly
  retrain + drift alert. **Opt-in by artifact:** with no active model the scan runs the
  legacy path unchanged.
- **Weekly calibration** — hit rate per strength label feeds back into vote weights.
- **Multi-timeframe matrix** (1D/5D/1M/3M/6M) — opt-in `--matrix`, pilot only (up to 5× cost).
- **LLM synthesis** with circuit breaker (5 failures / 60 s → open 300 s) and 15 s timeout.

### Dashboard (`web/`)
Routes: `/` landing + dashboard, `/signal` detail, `/universe`, `/backtest`, `/admin`, `/settings`.
- **Live landing page** — top signals, featured deep dive, pipeline funnel, heatmap
  preview, track record, plain-English explainer for all 18 detectors.
- **Signal detail** — signal card, confluence bar, evidence list, fixed-slot timeframe
  matrix, data-quality meter, freshness badge, provenance chips, signal history, lineage tree.
- **Local universes** — named device-local ticker baskets: auto-seeded 954-ticker default
  (pinned first), summary strip, grouped heatmap, filterable table, drift view, run
  timeline, universe backtest (Supabase RPCs, Wilson bounds, 1,000-ticker cap),
  coverage requests, cross-device sync when signed in.
- **Backtest Lab** — engine replay of every detector × every daily bar, engine-suggested
  hypotheses (cluster / single / conflict / category / strength), verdicts
  supported / contradicted / inconclusive against a mix-weighted chance baseline.
  **Needs the local backend** — it does not work on the static site.
- **Admin** — device-local backtest run history, no account needed.
- **Auth + sync** — Supabase Auth, watchlist, "forget me" clears cloud data.

### Automation (GitHub Actions)
`signals-scan` (sharded ×4, pilot job available) · `calibrate` · `retrain` · `backfill`
(dispatch only) · `ci` (pytest, tsc, static build, Playwright E2E) · `deploy-pages`.

### Tooling
`signals` CLI and `service.py` seam · `scripts/scan_universe.py` (`--dry-run`, `--shard`,
`--matrix`, `--seed`) · `scan_universe_report.py` · `generate_signal_report.py` ·
`train_scorer.py` · `check_scorer_drift.py` · `run_local.sh`.

## 4. Current state (verified 2026-09-25/26)

| Check | Result |
|---|---|
| GitHub Pages `/` and `/universe/` | HTTP 200 |
| Last Pages deploy | success, 2026-09-25 21:24 UTC |
| Supabase config baked into the Pages bundle | yes (repo variables set) |
| Newest signal in `latest_signals` | 2026-09-26 00:00 UTC |
| Last scan runs | success daily; `engine_runs.llm_provider = none` |
| Frontend unit tests | 83 passing |
| Vercel | preview deploys fine; **production not deployed** until PR #37 merges |

`llm_provider = none` confirms the P0 below: no OpenRouter key, so every published
signal carries the flat rule-based 55 % confidence and no narrative.

## 5. TODOs

Order is cheapest-first; P0 blocks the LLM output being real.

### P0 — LLM synthesis is off in production

- [ ] **Put `OPENROUTER_API_KEY` in the repo secrets** (it exists in the portal's env file,
      not in this repo's `.env`). Copies file-to-file; the value is never printed.

  Step 1 — preflight. Expect `1`:
  ```bash
  grep -cE '^OPENROUTER_API_KEY=.+' ~/code/nuwrrrld-portal/.env.local
  ```
  Step 2 — push it. Expect `set OPENROUTER_API_KEY`:
  ```bash
  cd ~/code/signals-app && awk -F= '$1=="OPENROUTER_API_KEY"{sub(/^[^=]*=/,""); gsub(/^"|"$/,""); print; exit}' ~/code/nuwrrrld-portal/.env.local | tr -d '\n' | gh secret set OPENROUTER_API_KEY && echo "set OPENROUTER_API_KEY"
  ```
  Step 3 — verify. Expect 3 rows:
  ```bash
  cd ~/code/signals-app && gh secret list
  ```
- [ ] **Staged live run.** Pilot first (5 tickers, cents):
  ```bash
  cd ~/code/signals-app && gh workflow run signals-scan.yml -f dry_run=false
  ```
  Then check the newest `engine_runs` row reads `openrouter`, not `none`:
  ```bash
  cd ~/code/signals-app && URL=$(gh variable get NEXT_PUBLIC_SUPABASE_URL) && KEY=$(gh variable get NEXT_PUBLIC_SUPABASE_ANON_KEY) && curl -s "$URL/rest/v1/engine_runs?select=status,llm_provider,started_at&order=started_at.desc&limit=1" -H "apikey: $KEY" -H "Authorization: Bearer $KEY"
  ```
- [ ] Record real per-call token cost from that pilot, and per-shard wall time against the
      90-minute cap. If any shard exceeds 60 minutes, go to 8 shards.

### P1 — Deploy and hosting

- [ ] **Merge PR #37** (Vercel deploy) — this triggers the first working production build.
  https://github.com/adamaslan/signals-app/pull/37
- [ ] 🖱 **Decide: keep both GitHub Pages and Vercel deploying on every push to `main`?**
      If Vercel wins, retire `.github/workflows/deploy-pages.yml`.
- [ ] Remove unused FastAPI-era env vars from the Vercel project (includes a service-role
      key; the static site never reads them):
  ```bash
  cd ~/code/signals-app && for k in SUPABASE_SERVICE_ROLE_KEY SUPABASE_URL LOG_LEVEL; do for e in production preview; do vercel env rm "$k" "$e" --yes --scope adam-aslans-projects; done; done
  ```
- [ ] Merge PR #36 (`fix/time-dependent-tests`) — the two clock-flaky calibration tests.
      Do not widen `DATA_QUALITY_STALE_HOURS` to make a test pass.
- [ ] GitHub Pages "not seeing it": reported 2026-09-26; server-side checks above all pass,
      so it needs a description of what the browser actually shows.

### P2 — Scoring and product

- [ ] **Validate the learned scorer on the full universe.** Nothing is validated yet; the
      ship bar (IC ≥ 0.02 at 20d, t ≥ 2, non-negative per regime, reliability ±5 pp) is
      enforced in code and smoke runs on a small sample did not clear it.
- [ ] Apply migration `20260923000001` **before** activating any model.
- [ ] Tune the family thresholds and `PUBLISH_MIN_FAMILIES` / `EST_ROUND_TRIP_COST`
      (untuned starting values in `scoring/confluence.py`, `scanner.py`).
- [ ] P6 stacking is offline only — no per-interval models are persisted or scored live.
- [ ] LightGBM tree rung from `docs/scoring-2x-plan.md` §5b is not built.
- [ ] `SUPPORT_RESISTANCE` detector (largest signal-coverage gap vs the `boll-4` reference
      script: ~38 % of its signals) — reuse `indicators/pivots.py`; takes 18 → 19 detectors.
- [ ] Historical bar-by-bar scanning behind a `--historical` flag (backtesting, not the daily scan).
- [ ] Decide whether `--matrix` should ever run at full-universe scale (~2,000 extra LLM calls).
- [ ] **Backtest Lab has no hosted backend.** It only works against a local FastAPI; the
      deployed site cannot run it. Either host the backend or label it local-only in the UI.

### P3 — Robustness and cleanup

- [ ] **Landing read caps at 1,000 rows with no `order()`** (`fetchLandingSignals`).
      Harmless at 954 tickers; a second universe (see `docs/2000ticker.md`) would make it
      aggregate an arbitrary subset silently. Fix before scaling the seed.
- [ ] `web/src/lib/types.ts` is a hand-kept mirror of the Pydantic schema with no codegen
      or contract test.
- [ ] Add `data-testid` hooks (0 in `web/src`): `TickerSearch`, `SignalCard`,
      `SignalMatrixRow`, `ConfluenceBar`, `AuthPanel`, `WatchlistButton`.
- [ ] Lint/type cleanup as its own PR, then flip ruff and mypy from advisory to blocking in
      `ci.yml`. Counts (121 ruff, 38 mypy) are from 2026-08-20 — re-measure first:
  ```bash
  cd ~/code/signals-app && ruff check src scripts tests --statistics | tail -12; mypy src 2>&1 | tail -1
  ```
- [ ] `npm audit` advisories that remain after Next 15.3.9 only clear with Next 16 — a
      deliberate major upgrade, not a drive-by.
- [ ] `dev.sh` breaks when run from outside the repo root; port `:8000` is hard-coded.

### Docs to reconcile
- `docs/COMPLETE_FEATURES_GUIDE.md` lists detectors the code does not return; the
  wiki catalog and `web/src/lib/signalGlossary.ts` follow the code.
- `wiki/ops/known-issues.md` is partly stale: `web/.nvmrc` now pins Node 22, `aiosqlite`
  is now in `environment.yml`, and the "`SignalOutput.matrix` unused" entry predates the
  timeframe-matrix work (#28).
- `docs/app-overview.md` and `docs/TODO.md` were last written 2026-08-20 (before the
  learned scorer, Backtest Lab, landing page and Vercel work).

## 6. Where to look

| For | Read |
|---|---|
| Architecture and concepts | `wiki/index.md` |
| Detector list | `wiki/entities/detector-catalog.md` |
| Scoring plan and status | `docs/scoring-2x-plan.md`, `wiki/decisions/2026-09-23-learned-scorer-p2-p7.md` |
| Backtest Lab | `wiki/concepts/backtest-lab.md` |
| Vercel + Pages hosting | `wiki/decisions/2026-09-25-vercel-deploy.md` (after #37 merges) |
| Universe scan measurements | `docs/universe-scan-findings.md` |
| Running locally | `wiki/ops/local-dev.md`, `docs/app-overview.md` §10 |
