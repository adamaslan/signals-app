# Database permissions landscape, ranked by security need (2026-10-06)

Companion to `docs/session-summary-graded-confluence-2026-10-06.md` (its "Permissions and approvals" section covers this
branch only; this doc covers every database you push to). Written for you, the owner.

**Goal stated 2026-10-06:** keep the signals app's data and method proprietary, and not get hacked. Sections 7 and 8 are about that; read them first.

**How it was checked.** Items marked **ran** were executed on this machine today (read-only; secret values never printed).
Items marked **code** were read from the repo, not executed. Items marked **not run** are commands I wrote but could not
safely or usefully run (no credential, or they write). Nothing in this doc changed any database.

## 1. Ranking

Ordered by how bad it is if the wrong party reads or writes it. Tier 1 needs the most protection.

| Tier | Database | Repo | What is in it | Why this tier |
|---|---|---|---|---|
| 1 | **MongoDB Atlas** (portfolio) | `schwab-nu1` (writes, local admin), `mongo-pers-fin1` (reads, Vercel) | Brokerage portfolio data: positions, accounts, and (local only) cost basis, tax lots, realized P&L, transactions | Personal financial records. A leak is irreversible and identifies you. The cloud viewer must never receive the gated rows |
| 2 | **Neon Postgres** (portal) | `nuwrrrld-portal` | Consent and legal records, privacy requests, followed tickers, paper-trading state, per-user AI output | Other people's data once users exist, plus compliance records |
| 3 | **Supabase, internal tables** | `signals-app` | `detector_hits`, `forward_returns`, `scorer_models`, `scorer_ic_history`, and new `confluence_shadow` | Your model inputs and the adopted scorer. Wrong writes silently change published scores |
| 4 | **Supabase, user-owned tables** | `signals-app` | `profiles`, `watchlist`, `coverage_requests`, `universes` | Per-user rows, protected by `auth.uid()` policies |
| 5 | **Supabase, public-read tables** | `signals-app` | `signals`, `symbols`, `calibration` (active rows), `engine_runs`, view `latest_signals`, RPCs `universe_hit_rates` / `universe_backtest_meta` | Published on the website by design. Protect writes, not reads |
| 6 | **Firestore** (content) | `gcp3`, `holdemfoldemapp`, `locrun` | Market summaries, morning content, story picks | Public-facing content. Low sensitivity, but a service account is a broad GCP credential |
| 7 | **SQLite `signals_local.db`** | `signals-app-graded` | Local dev/cache (12 KB) | Filesystem permissions only; no network exposure |

## 2. Credential ladder per database

Higher rows can do everything the rows above them can. "Where" is the location by name only.

### 2.1 Supabase `signals` project (tiers 3 to 5)

| Level | Credential | Can do | Where | Status (2026-10-06) |
|---|---|---|---|---|
| 0 | **anon key** `SUPABASE_ANON_KEY` | Whatever RLS and grants allow a public visitor. Shipped to browsers, so treat as public | `~/code/signals-app/.env`, web bundle | **ran:** set and working |
| 1 | **authenticated JWT** (signed-in user) | Own rows in tier 4 tables; insert/update own `coverage_requests` | issued by Supabase Auth | **code** (policies in migrations) |
| 2 | **service-role key** `SUPABASE_SERVICE_ROLE_KEY` | Everything in the data API, **bypasses RLS entirely**. This is the key the scan writes with | `.env`, GitHub secret (set 2026-08-19) | **ran:** works; present in both places |
| 3 | **management token** `SUPABASE_ACCESS_TOKEN` | DDL and project settings through the Management API (`db_tool.py` api route) | `.env` | **ran: 401, expired or revoked** |
| 4 | **`DATABASE_URL`** (Postgres superuser or `postgres` role) | Anything, including dropping the schema | not set | absent, by choice |
| 5 | **Dashboard login** | Everything, plus billing and key rotation | browser | yours only |

Measured exposure of the anon key against the live API (**ran**, status codes and body size only):

| Table | anon rows | service-role rows | Reading |
|---|---|---|---|
| `signals` | 10,122 | 10,122 | Public read, as designed |
| `symbols` | 950 | 950 | Public read, as designed |
| `engine_runs` | 134 | 134 | Public read, as designed |
| `detector_hits` | **0** | 404,635 | RLS on, no policy: correct for tier 3. The anon key sees none of 404k rows |
| `forward_returns`, `scorer_models` | 0 | 0 | Empty for both keys, so this does not prove RLS. `forward_returns` is 0 even for service-role; not investigated why |
| `calibration`, `profiles`, `watchlist`, `coverage_requests`, `universes` | 0 | 0 | Empty for both keys: RLS behavior cannot be confirmed from counts. Use 3.2 for the policy view |
| `confluence_shadow`, `strength_hit_rates` | 404 | 404 | Do not exist yet (migration 2 not applied; `strength_hit_rates` is in no migration file) |

### 2.2 Neon Postgres, portal (tier 2)

| Level | Credential | Can do | Status |
|---|---|---|---|
| 1 | **branch `DATABASE_URL`** (`nuwrrrld-portal/.env.local`) | Full read/write on that branch, including the production branch if the URL points there | name present (**ran**), role not inspected |
| 2 | **`NEON_API_KEY`** | Create/delete branches, roles, projects; reset passwords; restore snapshots | name present (**ran**) |
| 3 | **Neon MCP in this Claude session** (write mode) | The same management surface as level 2, including destructive tools | Active in this session. Destructive tools need your explicit yes each time |

Guard in code: `lib/pipeline-db-guard.ts` refuses a live pipeline run when `DATABASE_URL`'s host equals
`PRODUCTION_DB_HOST`. It is **opt-in and inert while that variable is unset** (**code**; its own header says so). Whether it
is set was not checked (see 3.4).

### 2.3 MongoDB Atlas, portfolio (tier 1)

| Level | Credential | Can do | Status |
|---|---|---|---|
| 1 | **viewer user** in `mongo-pers-fin1` (`MONGODB_URI`, "find-only user" per its README) | Read the published collections only | **code**; its `.env` is not on this machine, so not checked |
| 2 | **`schwab-nu1/.env.local` `MONGODB_URI`** | **ran:** one user, one role: `cloudSnapshotReader` on `admin`. Not a standard `readWrite`. I did not test writes | see 3.5 |
| 3 | Atlas dashboard (project owner) | Users, IP allowlist, backups, delete cluster | yours only |

### 2.4 Firestore and SQLite (tiers 6, 7)

Firestore is written with a service account through Application Default Credentials in `gcp3` and `locrun` (**code**: the
backend imports Firestore; no key file or project was inspected). SQLite has no credential: anyone with filesystem access
to the laptop has it.

## 3. Commands

Run from `~/code/signals-app-graded` unless stated. Every block is paste-ready and prints names or counts, never a secret.
The shared prefix is:

```bash
set -a && . ~/code/signals-app/.env && set +a
```

### 3.1 Supabase: what can the public key see? (read-only, **ran**)

Step 1, row counts visible to anon vs service-role per table (output today is the table in 2.1). Expect `anon=0` for tier 3
tables and `anon` equal to `service` only for `signals`, `symbols`, `engine_runs`:
```bash
set -a && . ~/code/signals-app/.env && set +a
for t in signals symbols calibration engine_runs detector_hits forward_returns scorer_models profiles watchlist coverage_requests universes; do
  a=$(curl -s -H "apikey: $SUPABASE_ANON_KEY" -H "Authorization: Bearer $SUPABASE_ANON_KEY" -H "Prefer: count=exact" -o /dev/null -D - "$SUPABASE_URL/rest/v1/$t?select=*&limit=1" | awk -F/ 'tolower($1) ~ /content-range/ {gsub(/\r/,"",$2); print $2}')
  s=$(curl -s -H "apikey: $SUPABASE_SERVICE_ROLE_KEY" -H "Authorization: Bearer $SUPABASE_SERVICE_ROLE_KEY" -H "Prefer: count=exact" -o /dev/null -D - "$SUPABASE_URL/rest/v1/$t?select=*&limit=1" | awk -F/ 'tolower($1) ~ /content-range/ {gsub(/\r/,"",$2); print $2}')
  echo "$t anon=$a service=$s"
done
```
Step 2, can anon **write**? It should fail with 401/403, never 201. The body is empty JSON, which cannot satisfy the not-null columns, so nothing is stored even
if the write path is open:
```bash
set -a && . ~/code/signals-app/.env && set +a
curl -s -o /dev/null -w "anon POST signals: %{http_code}\n" -X POST -H "apikey: $SUPABASE_ANON_KEY" -H "Authorization: Bearer $SUPABASE_ANON_KEY" -H "Content-Type: application/json" -d '{}' "$SUPABASE_URL/rest/v1/signals"
```
Expect `401` or `403`. A `400`/`409` means the write path was reached and RLS did **not** stop it: treat that as a finding.
*(not run.)*

Step 3, is the management token alive (**ran**: returned 401)?
```bash
set -a && . ~/code/signals-app/.env && set +a
REF=$(python3 -c "import os,urllib.parse;print(urllib.parse.urlparse(os.environ['SUPABASE_URL']).hostname.split('.')[0])")
curl -s -o /dev/null -w "mgmt token: %{http_code}\n" -H "Authorization: Bearer $SUPABASE_ACCESS_TOKEN" "https://api.supabase.com/v1/projects/$REF"
```
Expect `200`. `401` means regenerate (steps in the session summary, "DB commands").

### 3.2 Supabase: RLS and grants from the inside (needs a working token or SQL Editor)

Which public tables have RLS off? Expect zero rows for anything that holds data you care about:
```bash
cd ~/code/signals-app-graded && set -a && . ~/code/signals-app/.env && set +a && PYTHONPATH=src mamba run -n signals-app python scripts/db_tool.py query "select c.relname as table, c.relrowsecurity as rls_on from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relkind = 'r' order by c.relrowsecurity, c.relname"
```
Expect JSON rows; `rls_on: false` is the thing to fix. *(not run: needs the token.)*

Policies per table, and what roles each privilege is granted to:
```bash
cd ~/code/signals-app-graded && set -a && . ~/code/signals-app/.env && set +a && PYTHONPATH=src mamba run -n signals-app python scripts/db_tool.py query "select tablename, policyname, cmd, roles from pg_policies where schemaname = 'public' order by tablename"
```
```bash
cd ~/code/signals-app-graded && set -a && . ~/code/signals-app/.env && set +a && PYTHONPATH=src mamba run -n signals-app python scripts/db_tool.py query "select table_name, grantee, string_agg(privilege_type, ',' order by privilege_type) as privs from information_schema.role_table_grants where table_schema = 'public' and grantee in ('anon','authenticated') group by 1,2 order by 1,2"
```
Expect: `anon` holds only `SELECT` on the public-read tables. Anything with `INSERT/UPDATE/DELETE` for `anon` is a finding.
*(not run: needs the token. Both are single `select` statements, so `db_tool.py query` accepts them.)*

### 3.3 GitHub: who can use the service-role key (**ran**)

```bash
gh secret list --repo adamaslan/signals-app
```
Expect `SUPABASE_SERVICE_ROLE_KEY` and `SUPABASE_URL` (2026-08-19). `OPENROUTER_API_KEY` is referenced by the workflow but is **not** a
repo secret; scheduled runs still succeed (last four: success), so the LLM step is either skipped or falls back. Not investigated further.
```bash
gh api repos/adamaslan/signals-app/actions/permissions --jq .
```
**ran:** `allowed_actions: all`, `enabled: true`, `sha_pinning_required: false` (any action, unpinned, can run in a workflow that holds the key). The service-role key is exposed to any workflow on a branch you can push; do not enable secrets for fork PRs.

### 3.4 Neon (**not run**: no live call made today)

Which branch does the portal's `DATABASE_URL` point at, by host only (no credentials printed)?
```bash
cd ~/code/nuwrrrld-portal && awk -F= '$1=="DATABASE_URL"{sub(/^[^=]*=/,""); gsub(/^"|"$/,""); print}' .env.local | sed -E 's#^[a-z]+://[^@]*@##; s#[/?].*$##'
```
Expect one host like `ep-…neon.tech`. Then check the guard is armed (name only):
```bash
cd ~/code/nuwrrrld-portal && grep -c '^PRODUCTION_DB_HOST=' .env.local
```
Expect `1`. `0` means the guard is inert and a `--no-dry-run` pipeline run would write to whatever branch that URL names.

Roles and branches through the Neon MCP (read-only tools): `list_projects`, then `list_branches` and `list_postgres_roles` for the
project. Ask me to run them; destructive tools (`delete_*`, `reset_*`, `restore_snapshot`) stay behind your explicit yes.

### 3.5 MongoDB (one **ran**, the rest **not run**)

What roles does the local admin credential hold (**ran**; output: user count 1, role `cloudSnapshotReader` on `admin`)?
```bash
cd ~/code/schwab-nu1 && URI=$(awk -F= '$1=="MONGODB_URI"{sub(/^[^=]*=/,""); gsub(/^"|"$/,""); print; exit}' .env.local) && mongosh "$URI" --quiet --eval 'printjson(db.runCommand({connectionStatus:1}).authInfo.authenticatedUserRoles)'
```
Expect the role list. For the cloud viewer, run the same with `~/code/mongo-pers-fin1/.env.local` once it exists; the expected answer is
read-only (`read` on one database, no `readWrite`, no `dbAdmin`).

Which collections hold gated rows, and does the viewer's database contain any of them? *(not run)* After you confirm the viewer URI:
```bash
cd ~/code/mongo-pers-fin1 && URI=$(awk -F= '$1=="MONGODB_URI"{sub(/^[^=]*=/,""); gsub(/^"|"$/,""); print; exit}' .env.local) && mongosh "$URI" --quiet --eval 'db.getCollectionNames().forEach(c => print(c))'
```
Expect only the published collections. `cost_basis`, `tax_lots`, `realized_pnl`, `transactions` or similar appearing here is a boundary
breach (the `datasci-sync` skill defines the gated list).

## 4. Findings to act on, ranked

1. **`confluence_shadow` ships without row-level security (code, not yet live).** Migration `20261006000002` creates the table and
   never runs `enable row level security`. The older internal tables do (`scorer_models`, `detector_hits`, `forward_returns`: "RLS on, no
   policy => only the service role"). On Supabase, new `public` tables are readable and writable through the API with the anon key
   unless RLS is on, and the anon key is public. Add this to the migration, or run it right after applying it:
   ```bash
   cd ~/code/signals-app-graded && set -a && . ~/code/signals-app/.env && set +a && PYTHONPATH=src mamba run -n signals-app python scripts/db_tool.py exec "alter table confluence_shadow enable row level security" --yes
   ```
   Expect a JSON result (an empty list for DDL), then re-run step 2 of 3.1 against `confluence_shadow` and expect `401`/`403`. *(not run: table does not
   exist yet.)* The service-role writer is unaffected, since it bypasses RLS. I have not edited the migration; say the word and I will add the line.
2. **Management token is dead (ran: 401).** It blocks every terminal DDL route. Regenerating gives you `db_tool.py migrate`; skipping it
   means pasting SQL in the dashboard. Either is fine for migrations 1 and 2.
3. **One Supabase project is both prod and dev.** No second project or branch turned up (`SUPABASE_URL` is a single project). Every local
   `--yes` command hits production. That is why the destructive rows in the session summary's ranked table matter.
4. **Neon guard is opt-in and may be inert** (3.4). Set `PRODUCTION_DB_HOST`.
5. **The MongoDB local role is unexpected** (`cloudSnapshotReader`, not `readWrite`). If `schwab-nu1` is meant to write portfolio data, confirm
   how, because this credential may only read. If it only reads, that is good news for tier 1 and the write path is somewhere else.
6. **Service-role key lives in two places** (`.env`, GitHub secret) and bypasses RLS everywhere. It is the right key for the scan, the wrong
   key for anything browser-facing. Rotate it from the Supabase dashboard (Project Settings, API) if either place is ever exposed, then push
   it again with the `secrets-sync` skill.

## 5. Least-privilege recommendations

| Do | Instead of |
|---|---|
| Keep the scan on service-role, the website on anon + RLS | Giving the web app the service-role key |
| Create a **separate Postgres role** for scan writes limited to `signals`, `detector_hits`, `forward_returns`, `confluence_shadow` | Running the scan as service-role forever (bypasses RLS on all tables) |
| Use a **Supabase branch or second project** for experiments | `--yes` commands against the only project |
| Keep the management token short-lived and in `.env` only while migrating, then remove it | Leaving a DDL-capable token on disk indefinitely |
| One viewer user per cloud app on Mongo, `read` on one DB | Reusing the admin user in the Vercel app |
| Set `PRODUCTION_DB_HOST` in every environment that must never take a live local run | Relying on remembering which branch `DATABASE_URL` names |

## 6. Claude Code permissions

What this session can do without asking is set in `.claude/settings.json`. Suggested allowlist additions for the read-only commands in this doc:
`Bash(gh secret list:*)`, `Bash(gh api repos/*:*)`, `Bash(mongosh:*)` is **not** recommended (mongosh can write; allowlist nothing that takes a connection
string). Never allowlist `db_tool.py exec`, `db_tool.py apply`, `db_tool.py migrate --yes`, `db_tool.py purge-shadow`, `gh pr merge`, `gh workflow run`, or any Neon `delete_*`.

## 7. Proprietary data: what is exposed today (ran unless noted)

The honest starting point: the site serves signals to signed-out visitors straight from the browser to Supabase (`web/src/lib/supabase.ts`,
static export, no server layer). So the published output is **public by design today**, and the method is in a **public repo**.

| Asset | Where it lives | Who can get it today | Verdict |
|---|---|---|---|
| Scoring code, K starting values, ranker design, detectors | `adamaslan/signals-app` on GitHub | **Anyone.** Repo is `PUBLIC`, `licenseInfo: null` (no license, so all rights reserved by default, but fully viewable and clonable). 0 forks, 0 stars. `feat/graded-confluence` is already pushed there | **Exposed** |
| Evidence and calibration results | `calibration/evidence/*.json`, `calibration/strength_hit_rates_21d.json`, `calibration/bullish_2wk_candidates_20260820.md` (tracked in git) | Anyone, same repo | **Exposed** |
| Published signals, all 10,122 rows | Supabase `signals`, view `latest_signals` | Anyone with the anon key, which ships in the web bundle. Columns returned: `confluence_score`, `p_outperform`, `expected_excess`, `rank_pct`, `evidence`, `counter_evidence`, `matrix`, `bias`, `direction`, `model_version`, `prompt_version`, `llm_model`, and more. One request returns up to 1,000 rows (`Range` header honored), so the full history is about 11 requests | **Exposed, bulk-scrapable** |
| Backtest hit rates | RPCs `universe_hit_rates`, `universe_backtest_meta` (`security definer`, `execute` granted to `anon`) | Anyone with the anon key | **Exposed by design** (capped at 1,000 tickers per call) |
| Raw detector hits, 404,635 rows | `detector_hits` | Service role only (anon sees 0) | **Protected** |
| Forward returns, scorer models, shadow scores | `forward_returns`, `scorer_models`, `confluence_shadow` | Service role only once RLS is on (3.1; `confluence_shadow` needs the fix in §4.1) | **Protected after fix** |
| Secrets in git | repo history | Searched for JWT-, `sbp_`- and `sk-`-shaped strings in tracked files and in history around `service_role`: **0 matches** | **Clean** |
| Universe list `seed/universe_symbols.csv` | tracked | Anyone | Exposed; low value |

Two inaccuracies in the code comments worth knowing: `web/src/lib/supabase.ts` says the service-role key "lives only in GitHub Actions
secrets"; it is also in `~/code/signals-app/.env`. And `/admin` (`web/src/app/admin/page.tsx`) is part of a static export with only
client-side auth code in `web/src/lib/auth.ts`: **a client-side check is not a security boundary**; anything it displays must also be
protected by RLS.

### 7.1 What "proprietary" can mean here: pick one, then the steps follow

| Posture | What it protects | What it costs | Recommended? |
|---|---|---|---|
| **A. Method private, output public** (private repo, license, ToS) | Code, K values, evidence files, ranker design | GitHub Actions minutes on a private repo (the scan is matrix-sharded 4 ways; check your quota). Already-public history cannot be recalled | **Yes, do first.** Cheapest, biggest effect |
| **B. A plus trim what anon sees** (hide `evidence`, `matrix`, `p_outperform`, `expected_excess`, `confluence_score` from signed-out visitors) | The scoring internals in the data itself | Web changes: the UI reads these columns today | Yes, after A, once you decide which fields the signed-out UI truly needs |
| **C. B plus delay and rate-limit** (anon sees only signals older than N days; fresh ones need sign-in; bulk reads throttled at a proxy) | The freshness edge and scraping | A server layer or Cloudflare in front (Turnstile and Workers skills exist); more moving parts | When you have paying or invited users |
| **D. Fully private** (all reads require auth) | Everything | No public site | Only if the site is not meant to be public |

You do not have to choose C or D to be reasonably safe. A plus the §8 hardening closes the realistic holes.

### 7.2 Steps for posture A (ordered; each is one paste)

1. **Make the repo private.** ⚠️ **This hides the repo from everyone but you and collaborators. It is reversible, but anything already
   cloned stays cloned, and Vercel and Actions need to keep access (check both after).**
   ```bash
   gh repo edit adamaslan/signals-app --visibility private --accept-visibility-change-consequences
   ```
   Verify, expect `PRIVATE`:
   ```bash
   gh repo view adamaslan/signals-app --json visibility --jq .visibility
   ```
   Then confirm the next scheduled scan still runs (it fires weekdays 21:25 UTC) and the Vercel deploy still builds:
   ```bash
   gh run list --repo adamaslan/signals-app --workflow signals-scan.yml --limit 3 --json conclusion,event,createdAt
   ```
2. **Add a proprietary license notice** so the default is explicit (no open-source license to start). Written to the repo, committed on a branch of
   your choice:
   ```bash
   cd ~/code/signals-app-graded && printf 'Copyright (c) 2026 Adam Aslan. All rights reserved.\nProprietary and confidential. No permission is granted to copy, modify, distribute or use this software or its data without written permission.\n' > LICENSE && cat LICENSE
   ```
   Expect the two lines back. This is not legal advice; `COMPLIANCE.md` already says to have an attorney review the data-licensing and ToS side.
3. **Move the evidence and tuned constants out of git history's reach going forward**: keep `calibration/evidence/*.json` out of the repo
   (they are measurements of your edge). The files already pushed stay in history; making the repo private (step 1) is the real protection.
   ```bash
   cd ~/code/signals-app-graded && git ls-files calibration | head
   ```
   Expect the list above. Decide whether to add `calibration/evidence/` to `.gitignore`; I have not changed it.
4. **Measure how scrapable the signals table is today** (read-only; prints a row total, never data):
   ```bash
   set -a && . ~/code/signals-app/.env && set +a; n=0; for i in $(seq 0 12); do c=$(curl -s -H "apikey: $SUPABASE_ANON_KEY" -H "Authorization: Bearer $SUPABASE_ANON_KEY" -H "Range: $((i*1000))-$((i*1000+999))" "$SUPABASE_URL/rest/v1/signals?select=id" | python3 -c "import sys,json;print(len(json.load(sys.stdin)))"); n=$((n+c)); done; echo "anon pulled $n rows in 13 requests"
   ```
   Expect `10122` (or the current count). *(not run in this form; a single 1,000-row page was run.)* That number is what a stranger gets with one public key.

### 7.3 Steps for posture B (design only, not applied)

Today the browser reads `signals` and `latest_signals` with `select *`. To hide fields from anon you cannot just revoke columns without
changing the web code. The shape of the change, to review before anything is pasted:

```sql
-- NOT RUN. Breaks the site until web/src/lib/api.ts reads signals_public instead of signals / latest_signals.
create view signals_public with (security_invoker = on) as
  select id, ticker, period, bar_ts, direction, bias, confidence, created_at   -- choose the columns the signed-out UI needs
  from signals;
revoke select on signals, latest_signals from anon;
grant  select on signals_public to anon;
```
Signed-in users would keep reading `signals` through an `authenticated`-only policy. Decide the column list from what the UI renders; ask me to
audit `web/src` for it and to write the web change and migration as one PR.

## 8. Not getting hacked: ranked hardening checklist

Checked today. Ordered by (likelihood x damage), highest first.

| # | Gap | Evidence | Fix | Status |
|---|---|---|---|---|
| 1 | **Service-role key exposure** bypasses all RLS | In `.env` (mode `-rw-r--r--`, readable by other local users) and a GitHub secret | `chmod 600`, rotate if ever exposed, scope a limited DB role later (§5) | `.env` loose; fix below |
| 2 | **GitHub secret scanning and push protection are off** | API returned `disabled` for both | Enable both (below) | Open |
| 3 | **`main` has no branch protection** | `Branch not protected` (404) | Require PRs, block force-push (below) | Open |
| 4 | **Actions can run any third-party action, unpinned** | `allowed_actions: all`, `sha_pinning_required: false`; the scan step holds the service-role key | Restrict to GitHub-owned plus the two you use (`actions/checkout`, `mamba-org/setup-micromamba`), pin SHAs | Open |
| 5 | **Dependabot alerts and updates off, no `dependabot.yml`** | `disabled`; file absent | Enable (below) | Open |
| 6 | **Public repo with no license** | `licenseInfo: null` | §7.2 steps 1 and 2 | Open |
| 7 | **Full signals history is one public key away** | §7 | Posture B or C | Open, your call |
| 8 | **`confluence_shadow` ships without RLS** | Migration text | §4.1 | Open |
| 9 | **Management token expired, DDL path dead** | 401 | Regenerate when migrating, delete it from `.env` after | Open |
| 10 | Workflow `GITHUB_TOKEN` default | `default_workflow_permissions: read`, `can_approve_pull_request_reviews: false` | none | **Good** |
| 11 | Disk | FileVault is On | none | **Good** |
| 12 | Secrets in git history | 0 matches | none | **Good** |
| 13 | Security headers on the web app | `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` in `web/vercel.json`. **No `Content-Security-Policy`** | Add a CSP | Partial |

### Commands (each its own paste; none run today except the reads above)

Fix `.env` permissions. Expect `-rw-------`:
```bash
chmod 600 ~/code/signals-app/.env ~/code/signals-app-graded/.env 2>/dev/null; stat -f "%Sp %N" ~/code/signals-app/.env
```

Turn on GitHub secret scanning and push protection (may be unavailable on a free private repo; the response will say so). Expect `enabled` twice:
```bash
gh api -X PATCH repos/adamaslan/signals-app -f 'security_and_analysis[secret_scanning][status]=enabled' -f 'security_and_analysis[secret_scanning_push_protection][status]=enabled' --jq '.security_and_analysis | {ss: .secret_scanning.status, pp: .secret_scanning_push_protection.status}'
```

Turn on Dependabot alerts and security updates. Expect no output from the first, then `enabled`:
```bash
gh api -X PUT repos/adamaslan/signals-app/vulnerability-alerts && gh api -X PUT repos/adamaslan/signals-app/automated-security-fixes && gh api repos/adamaslan/signals-app --jq .security_and_analysis.dependabot_security_updates.status
```

Protect `main` (solo repo: require a PR, no force-push, admins not exempt). ⚠️ **After this you cannot push straight to `main`**; every change goes through a PR:
```bash
gh api -X PUT repos/adamaslan/signals-app/branches/main/protection --input - <<'JSON'
{"required_status_checks": null, "enforce_admins": true,
 "required_pull_request_reviews": {"required_approving_review_count": 0},
 "restrictions": null, "allow_force_pushes": false, "allow_deletions": false}
JSON
```
Verify, expect `force: false`:
```bash
gh api repos/adamaslan/signals-app/branches/main/protection --jq '{pr: (.required_pull_request_reviews != null), force: .allow_force_pushes.enabled}'
```

Restrict Actions to GitHub-owned actions plus the two the workflows use, and re-check:
```bash
gh api -X PUT repos/adamaslan/signals-app/actions/permissions -F enabled=true -f allowed_actions=selected && gh api -X PUT repos/adamaslan/signals-app/actions/permissions/selected-actions -F github_owned_allowed=true -f 'patterns_allowed[]=mamba-org/setup-micromamba@*' && gh api repos/adamaslan/signals-app/actions/permissions --jq .
```
Expect `allowed_actions: selected`. Then dispatch a dry-run scan to prove the workflows still start: `gh workflow run signals-scan.yml -f dry_run=true`.

Supabase Auth settings (🖱 **Dashboard:** project, Authentication, then Rate Limits and Attack Protection): turn on CAPTCHA for the magic-link
sign-in (Turnstile is the supported provider; the `turnstile-spin` skill wires it), and confirm the email-OTP rate limit is the default or lower.
No CLI equivalent that I verified.

Rotate the service-role key if you ever suspect exposure (🖱 **Dashboard:** project, Project Settings, API, then regenerate the JWT secret; this
also rotates the anon key and **breaks the live site until the new anon key is redeployed**). Then push the new values to both homes with the
`secrets-sync` skill, never by pasting into chat.

### Order I would do these in

1. §7.2 step 1 (private repo), then the three GitHub toggles (secret scanning, Dependabot, branch protection) and `chmod 600`. All reversible, about five minutes.
2. §4.1 (RLS on `confluence_shadow`) the moment migration 2 is applied.
3. Decide posture B vs C (§7.1) and let me write that as a PR.
4. Actions allow-list and SHA pinning, then the CSP header.
