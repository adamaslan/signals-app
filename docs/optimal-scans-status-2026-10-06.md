# Optimal Scans (5-day / 10-day / monthly): Results, Suggestions, What's Left

*2026-10-06 · worktree `~/code/signals-app-optimal-scans` · branch `feat/optimal-scans-fib-ichimoku` (from `origin/main` `db05386`) · nothing committed yet · every run below is a read-only dry run (no LLM, no Supabase), universe `seed/universe_symbols.csv` (954 tickers)*

## Contents

1. [The goal](#1-the-goal)
2. [Short answer](#2-short-answer)
3. [How signals are counted](#3-how-signals-are-counted)
4. [v1 vs v2: why the count fell](#4-v1-vs-v2-why-the-count-fell)
5. [v2 results in detail](#5-v2-results-in-detail)
6. [Suggestions: getting to ~500 signals without breaking the specs](#6-suggestions-getting-to-500-signals-without-breaking-the-specs)
7. [What's done](#7-whats-done)
8. [What's left (copy-paste)](#8-whats-left-copy-paste)
9. [Known gaps and caveats](#9-known-gaps-and-caveats)
10. [Sources checked](#10-sources-checked)

---

## 1. The goal

| # | Goal | Status in v2 |
|---|---|---|
| G1 | Nearly all ~950 tickers cross some signal threshold | **Met.** 897 of 901 (monthly), 915 of 940 (10-day) and 891 of 941 (5-day) cross at least one named flag beyond pure volume. Every tiered ticker has a tier. |
| G2 | The most active tickers have about 500 signals | **Not met.** Monthly max is 310, 10-day 168, 5-day 88. See §6. |
| G3 | A 5-day and a 10-day version of the monthly scan | **Met.** `scripts/scan_optimal_5day.py`, `scripts/scan_optimal_10day.py` |
| G4 | More Fibonacci and Ichimoku signals | **Met for events.** Before this work the scan had only the default golden-pocket hold and the base Ichimoku detector. v2 adds 4 Fib event types at 4 pivot scales and 4 Ichimoku event types. They're rare by design (§5.4–5.5). |

---

## 2. Short answer

- v1 hit the volume target (monthly median 1,228) by emitting about 70 extra signals per bar. Most were states and "near a level" readings that the canonical specs in `homebase/harness` rule out as signals.
- v2 follows the specs and lands at a monthly median of 223.
- The specs forbid states from **voting**. They don't forbid **counting** them. A `CONTEXT` signal layer that counts toward volume and flags, but carries zero score weight, gets back to roughly 400–550 monthly (more with the optional extras) without changing any ticker's score or tier. That's suggestion S1 (§6).

---

## 3. How signals are counted

- **Window signal count** = every signal on every bar of the window. A signal that holds for 15 of 21 bars counts 15 times. Before this work the scan counted the **latest bar only**, which is why no ticker had more than 21 (`docs/scan-signal-volume-1mo-2026-10-05.md`).
- **The window** is the last 21, 10 or 5 trading bars. Quiet bars stay in.
- **Two detector sets** run over the same bars:
  - **Default** (`get_default_detectors()`, 19 detectors, unchanged): the production set. Only these produce the **score**.
  - **Flag-only** (`detection/extended.py`, scan-only): multi-scale Fib events and Ichimoku events. They're **counted** and **flagged**, and carry 0 score weight unless `--extended-weight` is set.
- **Score** = the existing per-bar `ConfluenceRanker` score plus `enhance_confluence` bonuses, averaged over the window, plus trend and transition terms. Scores run about 0–5 because `enhance_confluence` adds a category bonus per signal.
- **Tiers:**

  | Tier | Rule |
  |---|---|
  | A strong | \|score\| ≥ 1.5, ≥ 4 categories, data quality ≥ 0.6, ≥ 5 signals on the latest bar |
  | B moderate | \|score\| ≥ 0.75, ≥ 3 categories, data quality ≥ 0.6 |
  | C weak | \|score\| ≥ 0.35 (the old pass/fail gate) |
  | D watch | any signal in the window |

---

## 4. v1 vs v2: why the count fell

### 4.1 Totals

| Horizon | Before (latest bar only) | v1: median / max | v2: median / max |
|---|---|---|---|
| Monthly (21 bars) | 10 / 21 | 1,228 / 1,796 | **223 / 310** |
| 10-day | — | 576 / 836 | **103 / 168** |
| 5-day | — | 290 / 436 | **51 / 88** |

### 4.2 Where v1's extra signals came from (per bar, typical ticker)

| Source | v1 per bar | v2 per bar | Why it was removed |
|---|---|---|---|
| Default 19 detectors | ~10 | ~10 | kept unchanged |
| Fib "price within 0.5/1/2% of a level", 7 rolling-window lookbacks × 5 ratios | ~15–45 | 0 | FIBONACCI.md invariant 3: "Events, not proximity". It also used window highs and lows as anchors, which §2.1 rules out (anchors must be confirmed pivots). |
| Ichimoku states (cloud side, cloud colour, Tenkan vs Kijun, price vs Kijun and Tenkan, Chikou side, forward cloud) | ~30 | 0 | FIB-ICHIMOKU-MA.md §5.4: "States are features … they never vote." Its pilot (§4.2) measured these states slightly **below** baseline: "PRICE ABOVE KUMO" −0.6 pts, "PRICE BELOW KUMO" −1.0 pts. |
| 4 extra Ichimoku parameter sets (5/13/26, 7/22/44, 10/30/60, 20/60/120) | multiplied the above ×5 | 0 | FIB-ICHIMOKU-MA.md §5.2: fixed at 9/26/52; tuning periods on the same data is multiple testing |
| Fib *events* (holds, breaks, targets) on confirmed-pivot legs, 4 scales | 0 | ~0.5 | added in v2 |
| Ichimoku *events* (Kumo breakout/breakdown, Kumo twist, Chikou cross) | 0 | ~0.2 | added in v2 |

### 4.3 Other v1 problems v2 fixed

- **Scores were inflated.** Every v1 ticker in the first 6-ticker sample scored 1.7–3.3 because Fib and Ichimoku crosses entered the transition bonus. v2 scores from the default detectors only.
- **v1 flags were near-universal.** `ICHI_FULL_ALIGNMENT` fired for 940/940 tickers before it was tightened. The "full stack" alignment also measured −2.4 pts in the pilot, so v2 drops it.
- **v1's Fib signals weren't the canonical Fib.** The canonical code (`indicators/fibonacci.py`, `detection/fibonacci.py`, PRs #38/#41) is on `origin/main`. The old checkout v1 was built in (`feat/admin-run-history`) is 10 commits behind and doesn't have it.

---

## 5. v2 results in detail

### 5.1 Coverage and tiers

| | Monthly | 10-day | 5-day |
|---|---|---|---|
| Tickers tiered (of 954) | 901 | 940 | 941 |
| With ≥ 1 non-volume flag | 897 (99.6%) | 915 (97.3%) | 891 (94.7%) |
| Bullish / bearish | 331 / 570 | 380 / 560 | 457 / 484 |
| Tier A / B / C / D | 361 / 294 / 133 / 113 | 477 / 258 / 104 / 101 | 582 / 169 / 83 / 107 |
| Tier A share | 40% | 51% | 62% |
| Runtime | 287 s | 76 s | 57 s |

- **Monthly tiered fewer tickers** because yfinance throttled that run (it took 287 s against about 60–100 s normally). About 40 tickers came back empty. The 10-day and 5-day runs lost only the usual ~14 (FM and MIDZ have no data; the rest have too little history for the 200-bar warm-up plus the window).
- **Tier A is too wide, and widens as the window shrinks.** Short windows average fewer bars, so per-bar spikes survive the average and |score| rises:

  | \|score\| percentile | p10 | p25 | p50 | p75 | p90 |
  |---|---|---|---|---|---|
  | Monthly | 0.30 | 0.69 | 1.33 | 1.77 | 2.12 |
  | 10-day | 0.32 | 0.83 | 1.52 | 1.91 | 2.36 |
  | 5-day | 0.29 | 0.99 | 1.70 | 2.21 | 3.03 |

  A single cutoff of 1.5 lands near the monthly p60 but near the 5-day p38. Suggestion S3 sets cutoffs per horizon.
- **Bearish outnumbers bullish**, most at monthly (570 vs 331). That matches the context data in §5.6: most tickers sit below the cloud and on down-legs right now. It describes the market on 2026-10-06, not a scanner bias.

### 5.2 Signal volume

| | Monthly | 10-day | 5-day |
|---|---|---|---|
| p10 / median / p90 / max | 193 / 223 / 254 / 310 | 84 / 103 / 123 / 168 | 40 / 51 / 63 / 88 |
| Median from default detectors | 211 | 98 | 49 |
| Median / max flag-only events | 11 / 39 | 4 / 25 | 1 / 13 |
| Universe total | 201,744 | 97,507 | 48,688 |
| Most signals | ACA 310, REBN 304, MRP 294, ROL 293, GPCR 293 | REBN 168, MRP 161, QSI 151, WBD 148, ILMN 145 | QSI 88, ITUB 84, CCL 81, MRP 80, CTVA 80 |

- **Volume is tight.** Monthly p10 to p90 is 193–254. Every ticker gets about 10 default signals a bar, so the count mostly measures window length, not how active a ticker is.
- **Flag-only events are about 5% of volume** (monthly median 11 of 223). They add information, but they can't move the total much.

### 5.3 Signals by category (monthly, universe total)

| Category | Events | Notes |
|---|---|---|
| ICHIMOKU | 41,425 | **37,842 are the default `IchimokuDetector`'s every-bar states** (defect D2 in FIB-ICHIMOKU-MA.md). Only 3,583 are events. Open PR #45 removes these states from the default detector; after it merges this row drops by about 90%. |
| OBV_CMF | 19,055 | |
| MA_DISTANCE | 18,397 | |
| VOLUME | 18,322 | |
| RANGE | 16,847 | |
| RSI | 15,082 | |
| MA_TREND | 12,706 | |
| BB_BREAKOUT | 12,593 | |
| STOCHASTIC | 11,258 | |
| MA_CROSS | 8,841 | |
| **FIBONACCI** | **7,591** | default hold + multi-scale events |
| MACD | 7,365 | |
| TREND | 6,106 | |
| BOLLINGER | 4,984 | |
| PRICE_ACTION | 1,172 | |

**Heads-up:** about 19% of today's monthly volume (37,842 of 201,744) comes from Ichimoku states that PR #45 will remove. If that PR merges, monthly volume falls to about a median of 180 unless S1 is adopted.

### 5.4 Fibonacci in detail

All Fib signals use the canonical math: confirmed pivots, legs ≥ 3 × ATR, direction-aware levels, golden pocket 0.618–0.65, tolerance 0.25 × ATR.

| Signal (monthly) | Ticker–scale occurrences | Status per FIBONACCI.md §3–4 |
|---|---|---|
| FIB CONFLUENCE HOLD | 1,450 | flag-only, no edge measured |
| FIB 0.786 BREAK | 1,441 | flag-only, at or below baseline |
| FIB GOLDEN POCKET HOLD (all scales, any volume) | 1,226 | flag-only, except the k=3 version on above-average volume |
| FIB 1.618 TARGET | 469 | flag-only |
| **Default hold** (the one earned signal, +1.2 pts, z = 1.8) | **88 tickers** (`FIB_DEFAULT_HOLD`) | default |

"Ticker–scale occurrences" counts a type once per ticker per pivot scale where it fired in the window.

| Pivot scale | Tickers with a Fib event (monthly / 10-day / 5-day) |
|---|---|
| k = 3 (canonical) | 741 / 492 / 316 |
| k = 5 | 716 / 476 / 292 |
| k = 10 | 647 / 463 / 295 |
| k = 21 | 546 / 385 / 260 |

- **The larger scales add events on different tickers and bars.** At monthly, 774 tickers have events on 2+ scales (`FIB_MULTI_SCALE`). The extra scales find swings the k=3 pivots miss.
- **Breaks nearly equal holds** (1,441 vs 1,450). That fits the context data: 643 of 901 tickers are on **down-legs**, so prices are slicing through 0.786 levels more often than bouncing.
- **Only 58–65 tickers sit in a golden pocket now** (`IN_GOLDEN_POCKET`, latest bar). This is a state, reported as context.

### 5.5 Ichimoku in detail

All events use 9/26/52, the leading (unshifted) cloud for twists, the causal Chikou (`Close[i]` vs `Close[i−26]`), and the sign-flip rule so ties never re-fire. All are graded BULLISH/BEARISH, never STRONG.

| Event | Monthly tickers | 10-day | 5-day | Pilot edge (FIB-ICHIMOKU-MA §4.2) |
|---|---|---|---|---|
| Chikou cross down | 545 | 227 | 85 | not measured |
| TK bear cross (default detector) | 443 | 131 | 53 | +1.2 pts, z 1.4 |
| Chikou cross up | 423 | 255 | 142 | −0.3 pts |
| **Kumo breakdown** | **394** | 192 | 75 | **+2.4 pts, z 2.8: the best in the pilot, hypothesis H3** |
| Kumo twist bear | 302 | 136 | 62 | not measured |
| TK bull cross (default detector) | 274 | 172 | 63 | −0.5 pts |
| Kumo breakout | 245 | 114 | 80 | −0.0 pts |
| Kumo twist bull | 110 | 51 | 25 | −0.3 pts |

- **Bear events dominate at monthly** (breakdowns 394 vs breakouts 245; twist bear 302 vs bull 110). The 5-day window flips slightly bullish (Chikou up 142 vs down 85). That suggests a bounce in the last week inside a down-month.
- **`ICHI_KUMO_BREAKDOWN` is the flag to watch.** It's the one Ichimoku event with a positive pilot result, though still unproven (H3 needs ≥ +2.0 pts on the full universe).

### 5.6 Context (latest bar, not signals)

| | Monthly | 10-day | 5-day |
|---|---|---|---|
| Above / inside / below the cloud | 244 / 130 / 527 | 263 / 135 / 542 | 262 / 135 / 544 |
| Close below SMA-200 (`RISK_BELOW_SMA200`) | 474 (53%) | 497 (53%) | 499 (53%) |
| Latest Fib leg up / down | 256 / 643 | 272 / 666 | 272 / 667 |

- **About 58% of the universe is below the cloud and 53% below its 200-day average.** FIB-ICHIMOKU-MA §4.3 found that below-trend bars carry about 20% more volatility and 1.5× the odds of a >10% drawdown. `RISK_BELOW_SMA200` is there to size positions down, not to call direction.

### 5.7 Named flags (tickers crossing each)

| Flag | Monthly | 10-day | 5-day | Kind |
|---|---|---|---|---|
| VOLUME_100 | 901 | 574 | 0 | volume |
| VOLUME_250 | 120 | 0 | 0 | volume |
| VOLUME_500 | 0 | 0 | 0 | volume |
| FIB_EVENT | 845 | 725 | 566 | event, window |
| FIB_MULTI_SCALE | 774 | 561 | 348 | event, window |
| ICHI_CHIKOU_CROSS | 604 | 318 | 165 | event, window |
| ICHI_TK_CROSS | 581 | 273 | 105 | event, window |
| TREND_ACCELERATING | 507 | 487 | 553 | score trend |
| RISK_BELOW_SMA200 | 474 | 497 | 499 | state, latest bar |
| ICHI_KUMO_BREAKDOWN | 394 | 192 | 75 | event, window |
| ICHI_KUMO_TWIST | 372 | 172 | 83 | event, window |
| ICHI_KUMO_BREAKOUT | 245 | 114 | 80 | event, window |
| TRANSITION_ACTIVE | 169 | 157 | 219 | default-detector transitions ≥ 3/bar |
| FIB_DEFAULT_HOLD | 88 | 35 | 23 | the one earned signal |
| IN_GOLDEN_POCKET | 58 | 65 | 64 | state, latest bar |

The volume marks (100/250/500) were set for v1 volumes. They don't separate tickers in v2 (S4).

### 5.8 Top candidates

| Horizon | Top bullish (score / signals) | Top bearish (score / signals) |
|---|---|---|
| Monthly | UNG 3.56/261, APH 3.31/240, REBN 3.28/304, WBD 3.28/285, TEL 3.24/241 | ELV −2.62/231, EBAY −2.45/216, ARE −2.29/221, BG −2.27/228, QBTX −2.21/187 |
| 10-day | EDC 4.73/120, UI 4.08/127, TGE 4.05/129, IOT 3.91/108, TRMB 3.78/103 | LLY −3.39/105, QUBT −2.82/95, GRMN −2.81/118, EBAY −2.81/84, ALNY −2.76/102 |
| 5-day | VST 5.78/76, EDC 5.59/72, ECHO 5.36/74, AVGO 5.21/64, SPXL 4.96/53 | SH −4.26/62, ROST −3.94/61, GRRR −3.72/61, GGLS −3.59/65, EEV −3.50/60 |

- **EBAY is bearish at both monthly and 10-day.** EDC is bullish at both 10-day and 5-day. Cross-horizon agreement is a cheap way to shortlist.
- **The 5-day lists are full of leveraged and inverse ETFs** (EDC, SPXL, SH, GGLS, EEV). Their daily moves are 2–3× the underlying, which inflates short-window scores. A separate 5-day ranking for single stocks would be more useful (S6).

---

## 6. Suggestions: getting to ~500 signals without breaking the specs

### S1 (recommended): a `CONTEXT` signal layer

Emit the standing conditions as signals with category `CONTEXT`. They count toward window volume and can drive named flags. They are **excluded from scoring**: never passed to `ConfluenceRanker`, never in the extended bias term. Scores, tiers and rankings stay exactly as in v2. This honors FIB-ICHIMOKU-MA §5.4 ("states never vote") while meeting G2.

| Context source | Signals per bar | Monthly (+21 bars) | 10-day | 5-day |
|---|---|---|---|---|
| a. Ichimoku 9/26/52 states: cloud side, cloud colour now, leading cloud colour, Tenkan vs Kijun, price vs Kijun, price vs Tenkan, Chikou side | 7 (always on) | +147 | +70 | +35 |
| b. Fib zone states: price within 0.25 × ATR of each of the 7 canonical levels (0.382, 0.5, 0.618, 0.65, 0.786, 1.272, 1.618) on up to 3 legs × 4 pivot scales (84 checks per bar), plus "in golden pocket" and running-depth band | ~4–8 (estimate) | +85 to +170 | +40 to +80 | +20 to +40 |
| c. *Optional:* the 4 non-standard Ichimoku sets' states, as context only | 28 | +588 | +280 | +140 |

Projected volume (v2 median plus the estimate; rows b and c are estimates, not measured):

| Option | Monthly median | 10-day median | 5-day median |
|---|---|---|---|
| v2 today | 223 | 103 | 51 |
| S1 a + b | ~455–540 | ~210–250 | ~105–125 |
| S1 a + b + c | ~1,045–1,130 | ~495–535 | ~245–265 |

- **"Most active tickers at ~500"** fits S1 a + b at monthly, or S1 a + b + c at 10-day.
- **Row c is a judgement call.** Ichimoku parameters are fixed at 9/26/52 for *signals* to avoid multiple testing. Counting other sets as non-voting context doesn't run a test, but it adds volume with no evidence behind it, and the four sets are highly correlated with 9/26/52. Recommendation: **a + b now, c behind a `--context-ichimoku-sets` flag.**
- **Cost:** a near-universal volume count. With S1 the count says more about window length than about the ticker. S4 makes the volume flags relative so they still separate tickers.
- **PR #45 compatibility:** #45 moves the 9/26/52 states out of the default detector. S1 row a then becomes the only place they appear, which makes it the right home for them.

### S2: more Fib *events* (FIBONACCI.md §11.14 levers)

| Lever | Effect | Note |
|---|---|---|
| Add pivot scales k = 8, 13, 34 to `FIB_PIVOT_SCALES` | ~+40–60% Fib events (each scale added ~20–25% in §5.4) | Each scale is a new variant: keep flag-only |
| Raise `MAX_SIGNALS_PER_BAR` for the scan detector from 2 to 3 | small; only bars with hold + break + target | canonical default stays 2 |
| Run the canonical evaluator on 10 years (SA12) | more *evidence*, not more scan signals | needed before any Fib event becomes default |

Even doubled, Fib events stay at about 5–10% of volume. S2 is about information, not about reaching 500.

### S3: per-horizon tier cutoffs

Set A at about the p75 of |score| and B at about the p40, computed per horizon from that run's own distribution. This gives roughly 25% A, 35% B, 25% C and 15% D at every horizon. Implement as a percentile mode, with fixed cutoffs as the fallback when fewer than 100 tickers are scanned (e.g. `--symbols`).

### S4: relative volume flags

Replace `VOLUME_100/250/500` with `VOLUME_TOP_10PCT` / `VOLUME_TOP_25PCT` (by universe percentile) and keep one absolute `VOLUME_500` for the G2 check. Absolute marks set for one detector mix stop working as soon as the mix changes, as happened between v1 and v2.

### S5: count Ichimoku states once (pairs with #45)

Until #45 merges, the default `IchimokuDetector` emits cloud states that S1 row a would duplicate. If S1 lands first, S1 should skip row a's cloud-side and cloud-colour states while those base labels are present.

### S6: separate leveraged/inverse ETFs

Tag tickers whose `sector_group` is "Leveraged & Inverse". Rank them in their own section, or exclude them from the 5-day top lists by default (`--include-leveraged` to keep them).

### S7: Alpaca fallback in the fetcher

The monthly run lost about 40 tickers to yfinance throttling. Per the market-data-fallback rule, `src/signals_app/data/fetcher.py` should fall back to Alpaca daily bars (`/v2/stocks/bars`, `adjustment=split`) and record `source`.

### Recommended order

**S1 (a + b, c behind a flag) → S3 → S4 → S6 → S7.** S2 and S5 can ride along with S1. S1, S3, S4 and S6 touch only the scan scripts and `detection/extended.py`. S7 touches the shared fetcher, so it belongs in its own PR.

---

## 7. What's done

| # | Item | Where |
|---|---|---|
| 1 | Window signal count across every bar, not just the latest | `scripts/scan_optimal_monthly.py` |
| 2 | Horizon as a parameter (`HorizonSpec`), with 5-day and 10-day wrappers | `scripts/scan_optimal_5day.py`, `scripts/scan_optimal_10day.py` |
| 3 | Every ticker tiered A/B/C/D instead of dropped | `assign_tier()` |
| 4 | Named threshold flags (§5.7) | `thresholds_crossed()` |
| 5 | Multi-scale canonical Fib events (k = 3/5/10/21), reusing `indicators/fibonacci.py` and `FibonacciDetector` unchanged | `src/signals_app/detection/extended.py` |
| 6 | Ichimoku events per FIB-ICHIMOKU-MA §5.2: leading cloud, causal Chikou, sign-flip ties, BULLISH/BEARISH grades | same |
| 7 | Fib and Ichimoku state context in the report (running depth, golden pocket, cloud position and colour, SMA-200 regime) | `fib_state()`, `ichimoku_state()` |
| 8 | Flag-only events at zero score weight by default (`--extended-weight`) | scan script |
| 9 | Tests: causal columns, tie doesn't re-fire, k=3 equals the canonical experimental detector, Ichimoku emits events only, a constant trend emits no Ichimoku events. 6 new + 22 canonical Fib tests pass. | `tests/test_extended_detection.py` |
| 10 | Full-universe v2 dry runs for all three horizons | `docs/optimal_{monthly,10day,5day}_candidates_20261006.{md,json}` |
| 11 | Main checkout (`~/code/signals-app`, branch `feat/admin-run-history`) restored to its pre-session state; v1 saved in the session scratchpad | — |

---

## 8. What's left (copy-paste)

### 8.1 Decide S1 (owner)

- [ ] Choose: **S1 a + b** (recommended), **a + b + c**, or **no context layer**. No command; this is a design decision. Once decided, S1, S3 and S4 are about one session of work in this worktree.

### 8.2 Re-run the scans after any change

Preflight. Expect the branch `feat/optimal-scans-fib-ichimoku`, then `28 passed`:

```bash
cd ~/code/signals-app-optimal-scans && git branch --show-current && mamba run -n signals-app python -m pytest tests/test_extended_detection.py tests/test_fibonacci.py -q 2>&1 | tail -1
```

Quick sample, 6 tickers (expect 6 scanned, under 10 s):

```bash
cd ~/code/signals-app-optimal-scans && mamba run -n signals-app python scripts/scan_optimal_monthly.py --symbols AAPL NVDA PTC XOM TLT SPY --dry-run --top 3 2>&1 | grep -E "optimal_scan\[|Window signals"
```

Monthly (expect about 940 scanned and 1–5 minutes; fewer means yfinance throttling, so rerun once):

```bash
cd ~/code/signals-app-optimal-scans && mamba run -n signals-app python scripts/scan_optimal_monthly.py --dry-run --top 5 2>&1 | grep -E "optimal_scan\[|Window signals"
```

10-day:

```bash
cd ~/code/signals-app-optimal-scans && mamba run -n signals-app python scripts/scan_optimal_10day.py --dry-run --skip-calibration --top 5 2>&1 | grep -E "optimal_scan\[|Window signals"
```

5-day:

```bash
cd ~/code/signals-app-optimal-scans && mamba run -n signals-app python scripts/scan_optimal_5day.py --dry-run --skip-calibration --top 5 2>&1 | grep -E "optimal_scan\[|Window signals"
```

Verify the score spread per horizon (the input to S3):

```bash
cd ~/code/signals-app-optimal-scans && for h in monthly 10day 5day; do mamba run -n signals-app python -c "
import json; d=json.load(open('docs/optimal_${h}_candidates_$(date +%Y%m%d).json'))
s=sorted(abs(r['final_score']) for r in d['bullish']+d['bearish'])
print('$h', [round(s[int(p*(len(s)-1))],2) for p in (.1,.25,.5,.75,.9)])"; done
```

### 8.3 Build 5-day and 10-day calibration (slow, optional)

There are no `calibration/strength_hit_rates_{5,10}d.json` files, so those runs used `--skip-calibration`. Running without the flag builds the file first: a 5-year backtest over the scanned symbols. `--limit 5` keeps the build to 5 symbols for a smoke test:

```bash
cd ~/code/signals-app-optimal-scans && mamba run -n signals-app python scripts/scan_optimal_5day.py --dry-run --limit 5
```

Verify:

```bash
ls -la ~/code/signals-app-optimal-scans/calibration/
```

Expect `strength_hit_rates_5d.json`. For a full-universe calibration, drop `--limit 5` (expect a long run).

### 8.4 Commit, PR, wiki ingest

Preflight. Expect only this session's files: the 3 scripts, `extended.py`, the test, this doc, and the generated `docs/optimal_*` reports:

```bash
cd ~/code/signals-app-optimal-scans && git branch --show-current && git status --short
```

Commit code and doc by explicit path. The generated reports are left out on purpose; they're dated snapshots.

```bash
cd ~/code/signals-app-optimal-scans && git add scripts/scan_optimal_monthly.py scripts/scan_optimal_5day.py scripts/scan_optimal_10day.py src/signals_app/detection/extended.py tests/test_extended_detection.py docs/optimal-scans-status-2026-10-06.md && git commit -m "feat(scans): 5/10/21-day optimal scans with tiers, window signal counts, flag-only fib + ichimoku events"
```

Push and open the PR:

```bash
cd ~/code/signals-app-optimal-scans && git push -u origin feat/optimal-scans-fib-ichimoku && gh pr create --title "feat(scans): 5/10/21-day optimal scans, tiers, flag-only fib + ichimoku events" --body-file docs/optimal-scans-status-2026-10-06.md
```

Verify:

```bash
cd ~/code/signals-app-optimal-scans && gh pr view --json number,state,url -q '"\(.number) \(.state) \(.url)"'
```

- [ ] Wiki ingest in the same branch before merge: append a line to `wiki/log.md`, and note the scan-only detectors in `wiki/concepts/signal-detectors.md`. Use the `wiki` skill.

---

## 9. Known gaps and caveats

- **No Fib or Ichimoku event here has a proven edge** except the default golden-pocket hold (+1.2 pts, z = 1.8, not significant on its own). Treat every other Fib/Ichimoku flag as a candidate to look at, not a trade signal.
- **One day's data.** Counts and tiers shift daily. The bearish skew in §5.1 and §5.6 describes the market on 2026-10-06.
- **The S1 rows b and c estimates are not measured.** Measure them on the 6-ticker sample before relying on the projections.
- **5-day and 10-day used no calibration weights** (§8.3). Monthly used `strength_hit_rates_21d.json`.
- **Throttling.** The monthly run lost about 40 tickers (S7).
- **Copy of canonical code.** `recent_legs_at_scale()` restates `indicators/fibonacci.recent_legs()` with a pivot-window parameter (FIBONACCI.md invariant 7). If the canonical function changes, this copy must follow. The k=3 equality test catches drift at the default scale only.
- **Open PRs #44 and #45** change the default Ichimoku detector. After #45 merges, monthly volume drops about 19% (§5.3), and S1 row a becomes the only source of those states.
- **The reports are read-only previews.** Supabase writes and LLM synthesis (`--write-supabase`, no `--dry-run`) weren't exercised in this session.

---

## 10. Sources checked

- `homebase/harness/FIBONACCI.md`: canonical Fib definition (§2), signals (§3), evidence (§4), invariants (§7), multi-scale pivots (§11.3), "more events, not more kinds" (§11.14)
- `homebase/harness/FIB-ICHIMOKU-MA.md`: defects D1–D9 (§4.1), pilot hit rates (§4.2), trend as risk (§4.3), Ichimoku spec (§5.2), events vs states (§5.4), hypotheses H1–H7 (§6.4), invariants T1–T8 (§9)
- signals-app `wiki/` on `origin/main` (`concepts/signal-detectors.md`, `entities/detector-catalog.md`, `log.md`). No wiki in portal, mobile, holdfold or gcp3 covers Fib or Ichimoku scan rules.
- signals-app PRs #38 and #41 (merged canonical Fib), #44 and #45 (open Ichimoku fixes)
- `docs/scan-signal-volume-1mo-2026-10-05.md` (the pre-session 10-per-ticker baseline)
