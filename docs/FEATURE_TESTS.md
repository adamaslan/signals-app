# Feature tests

Three tests for each of the 25 features on the landing page's feature guide
(*On your device*, *In the cloud*, *Local dev machine*). Each test checks a
promise the guide makes, such as "Wilson intervals", "sharded 4 ways" or
"also wipes cloud copies", so an edit that breaks one fails here rather than
in production.

| File | Runner | Features | Tests |
|---|---|---|---|
| [web/src/lib/features.test.ts](../web/src/lib/features.test.ts) | Vitest | 9 device features + account sync | 30 |
| [tests/test_features_cloud.py](../tests/test_features_cloud.py) | pytest | 8 cloud features | 24 |
| [tests/test_features_local.py](../tests/test_features_local.py) | pytest | 7 local-machine features | 21 + 1 known-gap |

Every test runs offline:

- **Web.** Dexie runs on `fake-indexeddb`. Supabase is replaced by a
  scripted in-memory client that records every `.from().eq()…` chain. The
  universe batch reads are mocked at the `./api` layer.
- **Python.** yfinance, the LLM providers, Supabase and the pipeline are
  stubbed. Workflow tests parse the real YAML in `.github/workflows/`, and
  schema tests parse the real SQL in `supabase/migrations/`.

## Running them

Web (from the repo root):

```bash
cd web && npx vitest run src/lib/features.test.ts
```

Expect: `30 passed`.

Python, in the `signals-app` mamba env:

```bash
mamba run -n signals-app python -m pytest tests/test_features_cloud.py tests/test_features_local.py -q -rxs
```

Expect: `49 passed, 3 skipped, 2 xfailed`. The 3 skips are the research
scripts (see below). Pytest reports 54 cases for 46 test functions, because 3
of them are parametrized.

Both suites also run inside the normal `npm test` / `pytest -q` and in CI.

---

## Known gaps these tests found

Three tests describe behavior the feature guide promises but the code doesn't
deliver yet. Each is marked as an expected failure, so the suites stay green.
The marker is strict: once the bug is fixed, the test fails and tells you to
remove the marker.

| Feature | Test | What's wrong | Fix |
|---|---|---|---|
| Universes | `auto-seeds 'All Symbols (954)' exactly once and always lists it first` (`it.fails`) | `listUniverses()` sorts with `Number(b.isDefault) - Number(a.isDefault)`. User-made universes have `isDefault === undefined`, so `Number()` returns `NaN` and the comparator is inconsistent. Any universe updated after the default sorts above it, so "pinned first" breaks as soon as you edit a basket. Introduced in #25. | `Number(!!b.isDefault) - Number(!!a.isDefault)` in [universe.ts](../web/src/lib/universe.ts) |
| CLI universes | `test_imports_the_json_the_browser_actually_exports` (`xfail strict`) | The guide says CLI universes use "the same JSON format as the browser's export". But the browser's `exportUniverse()` nests the basket under `universe.tickers`, and `from_export_json()` only reads top-level `tickers`/`symbols`. A real browser export raises `UniverseError: JSON contains no 'tickers' list`. | Also read `data["universe"]["tickers"]` / `["name"]` in [universes.py](../src/signals_app/universes.py) |
| MCP server | `test_disclaimer_is_the_compliance_short_form_verbatim` (`xfail strict`, an extra test beyond the three) | `server.py` calls COMPLIANCE.md "the source of truth for this wording. Do not paraphrase it", but `DISCLAIMER` leaves out *"We are not a registered investment adviser or broker-dealer."* and *"You are solely responsible for your decisions."* | Sync the constant in [mcp/server.py](../src/signals_app/mcp/server.py) with COMPLIANCE.md §6 |

## Skipped until a branch lands

**Research scripts.** `scripts/rank_next2000_prototype.py` exists only on
`feat/landing-signal-guide`. Its three tests skip until that branch merges.
They pass against the script as it stands on that branch.

To run them before the merge:

```bash
git show feat/landing-signal-guide:scripts/rank_next2000_prototype.py > scripts/rank_next2000_prototype.py \
  && mamba run -n signals-app python -m pytest tests/test_features_local.py -q -k Research; \
  rm -f scripts/rank_next2000_prototype.py
```

Expect: `3 passed`.

---

## On your device

All of these live in `web/src/lib/features.test.ts`.

### Landing showcase: `/`

1. **The featured deep dive is the highest-confidence non-hold signal, and it
   also tops its direction's list.** The hero, the top-signals list and the
   featured card are built from the same row, never from a `hold`.
2. **The pipeline funnel never shows more published than scanned, and gated
   is scanned minus published.** A stale count (for example, rows from two
   runs) is clamped to the run size.
3. **The AI-degraded banner trips above the 20% share, and the heatmap orders
   strong_buy, buy, hold, then bearish.** Within each direction, higher
   confidence comes first.

### Ticker deep dive: `/signal/?symbol=…`

1. **The query uses the uppercased ticker, and evidence and counter-evidence
   are merged.** `aapl` becomes `AAPL`, `3mo` maps to the `3M` timeframe, and
   counter-evidence is kept, not dropped.
2. **"Not scanned yet" is distinguished from a real failure.** A missing row
   gives `SignalNotFoundError`. A query error gives `ApiError(500)`. A null
   confidence falls back to 0.5, and `no_llm` rows report
   `feature_unavailable: ["llm_synthesis"]`.
3. **Freshness badge boundaries.** Under 1 day old is `fresh`, 1–3 days is
   `stale`, over 3 days is `very-stale`, and a missing or invalid `bar_ts` is
   `unknown`. These are calendar days, not trading days.

### Profile & run history: `profile` · `history`

1. **The profile is created once.** Later visits keep the original name and
   `firstSeen`, and only advance `lastSeen`.
2. **`recordRun` appends to history and updates `lastTicker`, `lastSignal`
   and `totalRuns`.**
3. **History is append-only and read newest first,** both per ticker (the
   sparkline) and overall (the recent-runs table), with the limit honored.

### Watchlist & alerts: `watchlist` · `alerts`

1. **Starring is idempotent.** Starring again keeps the note and target
   price, and a fresh run updates the starred row's `lastSignal` and
   `lastCheckedAt`.
2. **An alert fires for a signal on the same side that is at least as
   strong,** for example a `buy` rule and a `strong_buy` result. The rule's
   `lastFiredAt` is set.
3. **An alert stays quiet** for the opposite side, for a weaker signal on the
   same side, below `minConfidence`, and when disabled.

### Period presets: `savedConfigs`

1. **Period and the rules-only flag are saved together under a name.**
2. **Deleting one preset leaves the others,** listed oldest first.
3. **Clearing run history doesn't touch saved presets.**

### Universes: `universes` · `universeRuns` · `/universe`

1. **"All Symbols (954)" is auto-seeded exactly once and always listed first,**
   with 954 unique tickers. *Currently `it.fails`; see Known gaps.*
2. **A batched refresh records uncovered tickers as `uncovered`, never as
   `hold` or a failure.** It makes one batched read, gives status `partial`,
   and the summary counts them separately.
3. **Drift between runs** classifies each ticker as `upgraded`, `downgraded`
   or `new`, and sets `revisionMismatch` when the membership changed between
   runs.

### Universe backtests: `universeBacktests`

1. **Buckets report the Wilson 95% lower bound, not the raw hit rate.** A 3/3
   bucket reads about 0.44, not 1.0.
2. **Repeating a backtest for the same revision and horizon hits the cache.**
   No new calls are made, and a different horizon is a separate cache entry.
3. **A membership edit invalidates the cache,** and `force` recomputes and
   replaces the cached row rather than adding a duplicate.

### Admin run history: `/admin`

1. **Every universe's scans appear in one newest-first table,** labeled with
   the universe name.
2. **The table can be scoped to one universe** (scans and backtests), and the
   row limit is honored.
3. **Runs whose universe no longer exists are labeled `(deleted universe)`,**
   not dropped.

### Your data controls: `/settings`

1. **Export covers every Dexie table and survives a JSON round trip.** The
   test is driven by `db.tables`, so a table added later that export misses
   fails here.
2. **"Forget me" empties every local table.**
3. **"Forget me" also deletes the signed-in user's cloud rows** in
   `profiles`, `universes` and `watchlist`, each scoped to that user ID.

---

## In the cloud

`tests/test_features_cloud.py`, except account sync, which is in the web
file.

### Static site hosting: `deploy-pages.yml`

1. **`next.config.ts` is a static export under `/signals-app`,** with
   trailing slashes and unoptimized images, which GitHub Pages needs.
2. **Deploys run on pushes to `main` that touch `web/**` and publish
   `web/out`.** The deploy job waits for the build job.
3. **The build ships the SPA `404.html` fallback, and only repo variables
   reach the bundle.** `vars.*` appear in the build env, never `secrets.*`.

### Daily universe scan: `signals-scan.yml` · cron `25 21 * * 1-5`

1. **The schedule is weekdays at 21:25 UTC,** and overlapping scans queue
   rather than cancel each other.
2. **The scheduled job scans the full seed in 4 shards,** with
   `fail-fast: false` and `--trigger cron`.
3. **The 4 shards exactly partition the 954-ticker seed.** Together they
   cover every ticker, no ticker appears twice, and shard sizes differ by at
   most 1.

### LLM synthesis: `synthesis/*`

1. **An OpenRouter failure falls through to Gemini.**
2. **An OpenRouter success never calls Gemini.**
3. **With no keys, the result is a labeled rule-based signal:**
   `ai_degraded`, `prompt_version: fallback_v1`, `source: rule_based`, and
   buy, sell or hold depending on the confluence score. This test is
   parametrized over those 3 cases.

### Signal database: 8 tables · RLS on user tables

1. **The initial migration creates exactly the 8 core tables.**
2. **Every table created in any migration has row-level security enabled,**
   including later ones such as `universes`, `coverage_requests` and
   `scorer_*`.
3. **Engine output is read-only for clients, and user rows are owner-only.**
   Every policy on `signals`, `symbols`, `engine_runs` and `calibration` is
   `for select`. `detector_hits` and `forward_returns` have no policy, so
   only the service role can use them. `profiles`, `watchlist` and
   `universes` are scoped to `auth.uid()`.

### Weekly calibration: `calibrate.yml` · Sat 06:00 UTC

1. **It runs Saturday at 06:00 UTC and calls `calibrate_supabase.py`.**
2. **Forward returns match bars across timezone offsets.** A `-05:00` bar
   timestamp matches the same instant stored in UTC, and the return is
   computed correctly.
3. **Already-resolved hits are never re-fetched,** and bars without enough
   future bars are skipped instead of producing a partial return.

### Weekly scorer retrain: `retrain.yml` · Sat 07:00 UTC

1. **It runs after calibration on the same day,** and exit code 3 (the ship
   bar was missed) is treated as success. The workflow's check and
   `EXIT_NOT_PUBLISHED = 3` in `train_scorer.py` must agree, and the drift
   check must run after training.
2. **The drift alert needs 4 straight weeks with live IC below half the
   backtest IC.** One healthy week, fewer than 4 weeks, or a week with no
   measurable IC clears it.
3. **Weekly live IC is the mean of the daily rank ICs in that ISO week,**
   and days with too few names are ignored.

### Backfill: `backfill.yml` · dispatch

1. **It is dispatch-only and never scheduled,** and overlapping runs queue.
2. **Hits are written only for bars that have signals,** and the symbol is
   registered first.
3. **One bad ticker is reported, not raised.** A fetch error becomes
   `ok=False` with its reason, and too little history becomes
   `insufficient_bars`.

### CI: `ci.yml`

1. **It runs on every PR and on pushes to `main`,** and a new push cancels
   the superseded run.
2. **The backend job runs ruff, mypy and pytest, and pytest is a hard gate:**
   `pytest -q` has no `|| echo` escape (ruff and mypy are advisory).
3. **The frontend job runs `tsc`, then the static build, then Playwright,**
   in that order, with Playwright served from the static export.

### Optional account sync: `lib/sync.ts`

These tests are in the web file.

1. **The first sign-in pushes the local profile up** (insert into
   `profiles`).
2. **An existing cloud profile wins:** this device adopts its name, period
   and theme, and nothing is inserted.
3. **Watchlists union-merge both ways.** Local-only tickers are pushed up,
   and cloud-only tickers are pulled down with their note. Universe names are
   pushed lowercased.

---

## Local dev machine

All of these live in `tests/test_features_local.py`.

### Universe scan CLI: `scripts/scan_universe.py`

1. **It refuses to run with no symbols** (exit 2, "no symbols given").
2. **It rejects a malformed or out-of-range `--shard`** (exit 2).
   Parametrized: `4/4`, `-1/4`, `one/four`, `2`.
3. **`--dry-run` never opens a Supabase writer,** and symbols are sorted,
   de-duplicated, sharded, then limited, in that order.

### Single-ticker engine: `scripts/signals_engine_single.py`

1. **The publication gate needs all three thresholds:** data quality, signal
   count and confluence, with optional bullish-only or bearish-only gating.
2. **`TRENDING` signals take their direction from the name**
   (`UPTREND` / `DOWNTREND`).
3. **Confluence rewards diverse categories and transitions.** Fewer than 4
   categories is penalized, and the adjustment is symmetric for bearish
   scores.

### Local API: `src/signals_app/api`

1. **`/health` returns ok, and CORS is open for `next dev`.**
2. **`/signals/{symbol}` maps domain errors to HTTP status codes:** 404, 400,
   400, 503. Parametrized over the 4 error types.
3. **`/history` returns the browser's `HistoryEntry` shape** (camelCase) and
   rejects `limit` values outside 1–200 with a 422.

### SQLite cache: `signals_local.db`

1. **Without `DATABASE_URL` it defaults to a local SQLite file,** and
   `postgres://` URLs are upgraded to `postgresql+asyncpg://`.
2. **Runs persist to disk and read back newest first,** with tickers stored
   uppercased and limit/offset paging.
3. **Using the cache before `init_db()` raises a clear error.**

### MCP server: `src/signals_app/mcp`

1. **`list_universe` reports the 954-ticker scanned seed.**
2. **`get_signal_history` uppercases the ticker and passes the limit
   through.**
3. **The write tool is opt-in and defaults to a dry run.** `run_scan` only
   exists when `SIGNALS_MCP_ALLOW_WRITES=1`, and `dry_run` defaults to true.

A known-gap test for the disclaimer wording sits alongside these; see Known
gaps.

### CLI universes: `~/.signals/universes/*.csv`

1. **Create writes a plain `ticker` CSV that loads back normalized:**
   uppercased, trimmed and de-duplicated, with `SIGNALS_UNIVERSE_DIR`
   honored.
2. **Unsafe names are refused** (including path-escape attempts), creating
   over an existing universe fails without `overwrite`, and delete works.
3. **The JSON the browser actually exports can be imported.** *Currently
   `xfail`; see Known gaps.*

### Research scripts: `scripts/rank_next2000_prototype.py`

These tests skip until the script lands; see above.

1. **The pool excludes ETFs, test issues, deficient Nasdaq listings,
   warrants, `$` preferreds and tickers already in the seed,** and `BRK.B`
   becomes `BRK-B`.
2. **Tickers are ranked by 20-day median dollar volume,** and the ranking is
   written to `liquidity_ranked.csv` with the expected columns.
3. **A ticker with less than 10 bars of history is counted as failed, not
   ranked** (`pool=4 ok=3 failed=1`).
