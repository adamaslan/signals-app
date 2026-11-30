# Issue: `--period 1mo` does not scan the last month

*2026-10-06 · found while running the default-universe scan and ranking best/worst signals*

## Summary

Running `signals scan --period 1mo` gives a result that is **not** "what the last month's signals
look like." The label says one month, but the scan evaluates a single moment (the latest bar) using
about a year of history. The code already has the pieces to do a true one-month scan, but the
`scan` path does not use them.

## What the code does today

1. **The fetch is widened.** `data/fetcher.py` has `_WARMUP_PERIOD_OVERRIDE`, which maps `1d`, `5d`,
   `1mo`, `3mo` and `6mo` to `1y`. A `1mo` request returns about 251 daily bars (confirmed: 251 rows
   for PTC, CHRW and SNDK). The returned result still reports `period="1mo"`, so the widening is
   invisible to callers. This was added deliberately (PR #24, "stop fabricating 100/200SMA signals
   when history is short") because the indicators use 200-bar SMAs and need warm-up data.
2. **Detection looks at one bar.** `score_symbol` in `scanner.py` runs `detect_all_signals(df)` on
   the indicator frame and reads the latest bar's state. Nothing in the scan path looks at what
   happened across the last 21 trading days.
3. **The period label then flows downstream** as if it described the data: it is written to the
   signal row (`"period": period`), used for the data-quality bar minimum (`MIN_BARS_BY_PERIOD["1mo"] = 20`),
   and mapped to the `1M` timeframe in the matrix code. All of those treat the data as a 1-month window.

So the output is "technical state as of today, computed from a year of data," presented as
"1-month signals."

## Why it matters

- **Misleading label.** Anyone reading `period=1mo` on a stored signal will assume a one-month view.
- **No month-level result exists.** A ticker that flashed several strong signals mid-month and
  faded would score neutral today. The scan cannot tell that apart from a ticker that was always flat.
- **Mixed windows in my own analysis.** The best/worst ranking compared a score built from year-long
  indicators against a 21-bar price change. Those are different windows, so the comparison
  (best 50 averaged +4.6%, worst 50 averaged −6.6%) is a loose check, not a like-for-like one.
- **Detector counts are single-bar.** The "about 10 signals per ticker, max 21" finding is the count
  firing on one bar, not over a month. A month-wide count would be higher.
- **Possible earlier misread.** I wrote earlier that the unexplained 77 vs 263 gated count might
  trace to a detector error. That is still unverified and unrelated to this issue.

## What already exists to fix it

The repo already scans history bar by bar:

- `detection/historical.py` has `scan_historical(df)`, which runs all 18 detectors on every bar from
  `MIN_HISTORICAL_LOOKBACK` (200) onward. It is lookahead-safe by its own docstring.
- `service.py` (around line 579), `scripts/backfill_history.py`, `scripts/calibrate.py` and
  `scripts/scan_optimal_monthly.py` already call it.
- `scripts/scan_optimal_monthly.py` is described as an "optimal one-month candidate scanner" with
  rolling-window confluence, and writes top-50 bullish and bearish reports. That is close to what
  was asked for. I did not run it, and I did not check whether its window is truly one month (it
  uses a `WINDOW_SIZE` constant and keeps the last N bars that have signals, which may not equal
  21 trading days).

## Options

| Option | What changes | Tradeoff |
|---|---|---|
| A. Keep warm-up fetch, score a true 21-bar window | After fetching about 251 bars, run `scan_historical` and aggregate confluence over only the last 21 bars | Matches the label. Costs about 21 detector passes per ticker instead of 1. |
| B. Run `scan_optimal_monthly.py` | Use the existing script | No new code. Need to confirm `WINDOW_SIZE` and what "monthly" means there. |
| C. Relabel instead of change | Store the effective fetch period (`1y`) or a field like `signal_as_of` / `warmup_bars` | Cheapest and honest, but still no month-level view. |
| D. A and C | True window plus honest metadata | Most complete. |

My suggestion is B first (check `WINDOW_SIZE`), then D if it falls short. This needs your call.

## Checks to run before fixing

1. Read `WINDOW_SIZE` and the aggregation in `scan_optimal_monthly.py` and confirm it equals 21 trading days.
2. Confirm that `service.py` line 579 is the single-symbol path, and whether `scan` should share it.
3. Decide whether `period` on the stored signal row should record the requested or the effective period.
4. After a fix, rerun the best/worst ranking so score and price change use the same 21-bar window.

## Status

Documented only. No code was changed, and the earlier HTML pages are unchanged. They still say the
scanner fetches about a year of bars, which matches this document, but they do not claim a true
one-month window.
