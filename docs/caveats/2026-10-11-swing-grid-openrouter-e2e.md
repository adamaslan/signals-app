---
date: 2026-10-11
session: 2026-10-10 → 2026-10-11
keywords: [swing-grid, thesis-api, openrouter, e2e]
repos: [signals-app, holdemfoldem]
---

## [2026-10-11] swing_grid chain op + holdem /api/thesis swing + OpenRouter e2e — signals-app, holdemfoldem

**Shipped:** signals-app PR #49 (`swing_grid` chain op) and holdemfoldem PR #20 (opt-in `swing` on `/api/thesis`). Both open, stacked, not deployed.

### Current state

| Item | Status |
|---|---|
| signals-app #49 | open, base `feat/thesis-api` (#47); branch also contains #48's commits. 338 tests pass locally, ruff clean on touched files only |
| holdemfoldem #20 | open, base `feat/verdict-params-api` (#19). Backend suite 50 pass locally; ruff not run |
| CI / CodeRabbit on #49, #20 | not checked this session |
| Deploy | none; `HOLDEM_API_URL` / `SIGNALS_API_URL` unset on hosts |
| OpenRouter e2e | one run, `anthropic/claude-haiku-5.5`, local ports 8711/8712, read-only; servers stopped |

### Timeline

| When | What | Outcome |
|---|---|---|
| 1 | Read the 2026-10-10 summary doc; asked what "fully implemented" meant | Chose: close gaps + LLM e2e |
| 2 | Added `swing_grid` op on a branch stacked on #47 + #48 | 5 tests, suite green |
| 3 | Added `fetch_swing_grid` + `swing` to holdem `/api/thesis` with a faked-function test | Tests green, but the client assumed `rows` was a dict |
| 4 | Live call against local servers | Holdem crashed: chain `rows` is a **list**. Fixed; added tests with the real shape |
| 5 | OpenRouter run with `google/gemini-2.0-flash-001` (signals-app's default) | 404, model no longer exists (abandoned) |
| 6 | Run with `gemini-2.5-flash-lite` | Model sent malformed chain steps: my tool schema didn't spell out `{op, params}`; and the number check passed anyway (harness weakness) |
| 7 | Fixed schema, added exact-fact check, used `claude-haiku-5.5` | Numbers all matched; one "miss" was a text-format false negative (`dip(5,5)` vs "5-bar dip of 5%") |
| 8 | Wiki ingest, push, PRs #49/#20, central log lines | Done |

### Unlocking commands

```bash
curl -s https://openrouter.ai/api/v1/models | python3 -c "import sys,json;print([m['id'] for m in json.load(sys.stdin)['data'] if 'tools' in (m.get('supported_parameters') or [])][:20])"   # find a live tool-capable model when a default 404s
HOLDEM_API_URL=http://127.0.0.1:8712 PYTHONPATH=src:. uvicorn signals_app.api.main:app --port 8711   # signals side of the local pair
GCP_PROJECT_ID= SIGNALS_API_URL=http://127.0.0.1:8711 uvicorn main:app --port 8712   # holdem side, Firestore off (read-only)
```

### Wiki candidates — suggested, NOT written

| Target page | Exists? | What it would say | Why it belongs there |
|---|---|---|---|
| `wiki/ops/known-issues.md` (signals-app) | yes | default `OPENROUTER_MODEL` returns 404 | system behavior that broke |

### Caveats — shipped, but
- **"Both apps are tested end to end with OpenRouter"** — one local run of one model on one symbol (SNDK). The checker only confirms a cited number appears *somewhere* in tool output, not that it is attached to the right quantity; the model's prose claims (for example "81% win rate") were not individually traced.
  - *Risk if ignored:* a mislabelled metric passes.
  - *To close:* assert on structured output (JSON-mode answer) per field.
- **Stacked PRs** — #49 includes #47 and #48 commits; #20 includes #19.
  - *Risk if ignored:* merging #49 or #20 first lands the parents' unreviewed code.
  - *To close:* merge #47, #48, then retarget #49 to main; same for #19 then #20.
- **Holdem `swing` needs signals-app #49 live** — against an older signals-app, `/v1/chains/run` returns 400 for the unknown op and holdem reports a `swing_unavailable` warning.
  - *To close:* deploy signals-app first.
- **Swing results inherit the doc's limits** — 416 bars in one bull run, 9–26 trades per best rule, close-only, no fees or slippage, in-sample. Not financial advice.
- **Data source** — the local run used signals-app's fetcher on `main` lineage (yfinance path unless #46's Alpaca change is merged); it will not serve from cloud hosts until #46 merges.

### Undone — in scope, not delivered
- **Fix dead default `OPENROUTER_MODEL`** (`config.py`) — *Why not:* separate unit, not approved · *Blocked on:* a go-ahead.
- **Deploy** of either service — *Blocked on:* host env vars (see manual-todo in the 2026-10-10 summary).
- **Holdem lint/CI and CodeRabbit** on #20 — not run.

### Next steps — resume here

1. **Check CI on both PRs.**
   ```bash
   gh pr checks 49 --repo adamaslan/signals-app; gh pr checks 20 --repo adamaslan/holdemfoldem
   ```
   Expect: signals-app `backend` may fail on the known `greenlet` issue (#46 finding); otherwise green.

2. **Verify the OpenRouter model default is still dead before fixing it.**
   ```bash
   KEY=$(awk -F= '$1=="OPENROUTER_API_KEY"{print $2; exit}' ~/code/nuwrrrld-portal/.env.local | tr -d '"'); curl -s -o /dev/null -w "%{http_code}\n" https://openrouter.ai/api/v1/chat/completions -H "Authorization: Bearer $KEY" -H 'content-type: application/json' -d '{"model":"google/gemini-2.0-flash-001","messages":[{"role":"user","content":"hi"}],"max_tokens":1}'
   ```
   Expect: `404`.

### Unverified assumptions
- **`robust_only` defaults to true in `swing_grid`** — *Would break if:* a caller expects unfiltered rows; the holdem live check used `robust_only:false` once, the LLM run used the default.
- **OpenRouter tool-calling output is stable across runs** — only one run at temperature 0 was done.
