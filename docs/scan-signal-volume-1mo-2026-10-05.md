# Why no ticker had more than 50 signals in the 1-month scan, and how many to expect

*2026-10-05 · default universe (`seed/universe_symbols.csv`, 954 tickers) · `--period 1mo` · dry run, read-only*

## What was measured

One read-only pass over the universe (949 scored, 5 failed to fetch):

| Per-ticker signals | Value |
|---|---|
| Total across universe | 9,377 |
| Mean / median | 9.9 / 10 |
| Maximum | 21 (PTC); next are CHRW, CTVA, XP at 20 |
| Minimum | 1 |
| Tickers with 14 or more | 45 |
| Tickers with 22 or more | 0 |

No ticker came close to 50. The sections below suggest why. The first two are verified in the code
or output. The third is a comparison against the architecture doc and was not tested.

## Why the count stops around 10 to 21

### 1. A detector only fires if its condition is true on the latest bar

The scan runs 18 detectors (`get_default_detectors()` in `detection/orchestrator.py`) against the
indicator frame and keeps what is true now. A ticker is not credited with every crossover or
threshold that ever happened in the window. Looking at the highest tickers, each detector family
contributes a few signals at most:

| Ticker | Total | Where they came from |
|---|---|---|
| PTC | 21 | Volume 5, Ichimoku 3, MA cross 2, BB breakout 2, RSI 2, OBV/CMF 2, and one each from Bollinger, Range, MA distance, Price action, Stochastic |
| CHRW | 20 | Volume 6, MACD 3, MA cross 2, Ichimoku 2, OBV/CMF 2, and one each from Bollinger, BB breakout, MA distance, Price action, RSI |
| SNDK | 8 | Ichimoku 2, OBV/CMF 2, and one each from MA cross, MA trend, MA distance, RSI |

Reaching 50 would need most detectors to emit several signals each on the same bar. The most any
single family emitted here was 6 (Volume).

### 2. The detector set is small and its families are few

18 detectors cover 11 or so families (MA, Ichimoku, Bollinger, RSI, MACD, Stochastic, Volume,
OBV/CMF, price action and range). Even if every family fired its observed maximum together, the
total lands in the low 20s, which matches the ceiling seen.

### 3. The scan uses far fewer variants than the original design (not tested)

`signals-app-architecture.md` describes the source engine as about 466 signals per bar from
parameter grids (many MA pairs, RSI periods, MACD settings, Bollinger widths). This app ships
18 detectors with `MultiRSI` and `MultiMACD` as the only obvious multi-parameter ones. I did not
compare the two grids line by line, so treat the 466 vs about 21 gap as a likely explanation, not a
confirmed one. If more signals per ticker are wanted, widening `indicators/grids.py` and the
multi-variant detectors is the place to look.

### 4. Not a cause: the 1-month window

`--period 1mo` did not shrink the data. A quick fetch returned 251 bars for a 1mo request, so the
scanner pulls about a year of history. Indicators with 200-bar lookbacks need that. The "1 month"
label therefore describes the request, not the data window, and cannot be the reason counts are low.

## Estimate: signals available in a monthly scan of this universe

| Quantity | Estimate | Basis |
|---|---|---|
| Raw signals, full universe | 9,000 to 10,000 | measured 9,377 |
| Per ticker | about 10 typical, 21 observed max | measured |
| Practical ceiling | about 20,000 | 954 tickers at the observed max of 21; not reachable, since only 1 ticker hit 21 |
| Tickers clearing the publication gate | about 260 (28%) | measured 263 dry run; replaying the gate on the counts gave 262 |
| Signals on those gated tickers | about 2,600 | measured 2,624 |
| Bullish / bearish / neutral mix | 47% / 49% / 4% | 4,412 / 4,596 / 369 |

The gate needs data quality of 0.7 or more, at least 3 signals, and |confluence score| of 0.35 or more
(`config.py`). The 3-signal floor almost never binds, since the median ticker has about 10.

If the detector set were widened to the original grid, the raw total would scale roughly with the
number of added variants, but I have no measurement to put a number on it.

## Caveats

- One measured pass. Counts shift with each day's data.
- The first dry run of the same command published 77 tickers and the second 263. The 263 matches the
  threshold replay. The 77 is unexplained. `TrendSignalDetector` logged NoneType errors in that run,
  which is a possible cause that I did not test.
- Silent detector failures are not counted. If one failed on some tickers, true availability is higher.
- Per-family counts above come from three tickers (PTC, CHRW, SNDK), not the whole universe.
