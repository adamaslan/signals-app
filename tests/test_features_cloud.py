"""Feature tests for the "In the cloud" half of the app — three per feature.

Covers the static site, the scheduled workflows (scan, calibration, retrain,
backfill, CI), LLM synthesis, and the Supabase schema. Workflow tests parse
the real YAML under .github/workflows so a schedule or flag edit that breaks
the documented contract fails here, not silently in Actions. No network: LLM
providers, yfinance and Supabase are stubbed.

See docs/FEATURE_TESTS.md for the catalogue.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
MIGRATIONS = ROOT / "supabase" / "migrations"
SEED_CSV = ROOT / "seed" / "universe_symbols.csv"


def _workflow(name: str) -> dict[str, Any]:
    """Load a workflow file. PyYAML (YAML 1.1) parses the bare key ``on`` as
    boolean True, so normalise it back to the string key."""
    data = yaml.safe_load((WORKFLOWS / name).read_text())
    if True in data:
        data["on"] = data.pop(True)
    return data


def _run_scripts(job: dict[str, Any]) -> str:
    return "\n".join(step.get("run", "") for step in job["steps"])


def _crons(workflow: dict[str, Any]) -> list[str]:
    return [entry["cron"] for entry in workflow["on"].get("schedule", [])]


def _all_sql() -> str:
    return "\n".join(p.read_text() for p in sorted(MIGRATIONS.glob("*.sql")))


# ═══════════════════════════════════════════════════════════════════════════
# Static site hosting — Next.js static export on GitHub Pages
# ═══════════════════════════════════════════════════════════════════════════


class TestStaticSiteHosting:
    def test_next_config_is_a_static_export_under_the_repo_subpath(self) -> None:
        config = (ROOT / "web" / "next.config.ts").read_text()
        assert re.search(r'output:\s*"export"', config)
        assert re.search(r'basePath:\s*"/signals-app"', config)
        assert re.search(r"trailingSlash:\s*true", config)
        assert re.search(r"unoptimized:\s*true", config)

    def test_deploy_runs_on_pushes_that_touch_web_and_publishes_the_export(self) -> None:
        wf = _workflow("deploy-pages.yml")
        push = wf["on"]["push"]
        assert push["branches"] == ["main"]
        assert "web/**" in push["paths"]
        upload = next(
            s for s in wf["jobs"]["build"]["steps"] if "upload-pages-artifact" in s.get("uses", "")
        )
        assert upload["with"]["path"] == "web/out"
        assert wf["jobs"]["deploy"]["needs"] == "build"

    def test_build_ships_the_spa_404_fallback_and_public_supabase_vars_only(self) -> None:
        package = json.loads((ROOT / "web" / "package.json").read_text())
        assert "cp public/404.html out/404.html" in package["scripts"]["build"]
        assert (ROOT / "web" / "public" / "404.html").is_file()

        build_env = next(
            s["env"]
            for s in _workflow("deploy-pages.yml")["jobs"]["build"]["steps"]
            if s.get("name") == "Build static export"
        )
        # Only repo *variables* (public by design, RLS is the control) reach the
        # client bundle — never a secret.
        assert all("vars." in v and "secrets." not in v for v in build_env.values())


# ═══════════════════════════════════════════════════════════════════════════
# Daily universe scan — full seed, sharded 4 ways, weekdays after the close
# ═══════════════════════════════════════════════════════════════════════════


class TestDailyUniverseScan:
    def test_schedule_is_weekdays_shortly_after_the_us_close(self) -> None:
        wf = _workflow("signals-scan.yml")
        assert _crons(wf) == ["25 21 * * 1-5"]
        assert wf["concurrency"]["cancel-in-progress"] is False

    def test_scheduled_job_scans_the_full_seed_in_four_shards(self) -> None:
        job = _workflow("signals-scan.yml")["jobs"]["scan-full"]
        assert job["strategy"]["matrix"]["shard"] == [0, 1, 2, 3]
        assert job["strategy"]["fail-fast"] is False
        assert "github.event_name == 'schedule'" in job["if"]
        script = _run_scripts(job)
        assert "--seed seed/universe_symbols.csv" in script
        assert '--shard "${{ matrix.shard }}/4"' in script
        assert 'TRIGGER="cron"' in script

    def test_four_shards_partition_the_954_ticker_seed_exactly(self) -> None:
        from signals_app.scanner import apply_shard, load_symbols_from_csv

        symbols = sorted(set(load_symbols_from_csv(str(SEED_CSV))))
        shards = [apply_shard(symbols, i, 4) for i in range(4)]

        assert len(symbols) == 954
        assert sorted(t for shard in shards for t in shard) == symbols
        assert sum(len(s) for s in shards) == len(symbols)  # disjoint
        sizes = [len(s) for s in shards]
        assert max(sizes) - min(sizes) <= 1


# ═══════════════════════════════════════════════════════════════════════════
# LLM synthesis — OpenRouter, then Gemini, then a rule-based fallback
# ═══════════════════════════════════════════════════════════════════════════


class TestLlmSynthesis:
    @pytest.fixture
    def mtf(self):
        from signals_app.synthesis import mtf_llm

        return mtf_llm

    async def test_openrouter_failure_falls_through_to_gemini(
        self, mtf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app.config import Settings

        calls: list[str] = []

        async def openrouter(prompt: str, settings: Settings) -> None:
            calls.append("openrouter")
            return None

        async def gemini(prompt: str, settings: Settings) -> dict[str, Any]:
            calls.append("gemini")
            return {"direction": "buy"}

        monkeypatch.setattr(mtf, "_call_openrouter", openrouter)
        monkeypatch.setattr(mtf, "_call_gemini", gemini)
        settings = Settings(openrouter_api_key="or-key", gemini_api_key="g-key")

        assert settings.llm_provider == "openrouter"
        assert await mtf._call_llm("prompt", settings) == {"direction": "buy"}
        assert calls == ["openrouter", "gemini"]

    async def test_openrouter_success_never_calls_gemini(
        self, mtf, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app.config import Settings

        async def openrouter(prompt: str, settings: Settings) -> dict[str, Any]:
            return {"direction": "sell"}

        async def gemini(prompt: str, settings: Settings) -> None:
            raise AssertionError("gemini must not be called when OpenRouter answers")

        monkeypatch.setattr(mtf, "_call_openrouter", openrouter)
        monkeypatch.setattr(mtf, "_call_gemini", gemini)

        result = await mtf._call_llm("prompt", Settings(openrouter_api_key="k", gemini_api_key="g"))
        assert result == {"direction": "sell"}

    @pytest.mark.parametrize(
        ("features", "direction"),
        [
            ({"confluence_score": 0.5}, "buy"),
            ({"confluence_score": -0.5}, "sell"),
            ({"confluence_score": 0.1, "change_pct": 0.5}, "hold"),
        ],
    )
    def test_no_keys_yields_a_labelled_rule_based_signal(
        self, mtf, features: dict[str, float], direction: str
    ) -> None:
        from signals_app.config import Settings

        settings = Settings(openrouter_api_key=None, gemini_api_key=None)
        signal = mtf.synthesize_single("AAPL", "3M", features, settings=settings)

        assert settings.llm_provider == "none"
        assert signal.direction.value == direction
        assert signal.ai_degraded is True
        assert signal.prompt_version == "fallback_v1"
        assert signal.evidence.items[0].source == "rule_based"


# ═══════════════════════════════════════════════════════════════════════════
# Signal database — Supabase Postgres, 8 tables, RLS on user tables
# ═══════════════════════════════════════════════════════════════════════════

CORE_TABLES = {
    "symbols",
    "signals",
    "detector_hits",
    "engine_runs",
    "forward_returns",
    "calibration",
    "profiles",
    "watchlist",
}


class TestSignalDatabase:
    def test_initial_schema_creates_the_eight_core_tables(self) -> None:
        sql = (MIGRATIONS / "20260819000000_initial_schema.sql").read_text()
        created = set(re.findall(r"create table (?:if not exists )?(\w+)", sql, re.I))
        assert created == CORE_TABLES

    def test_every_table_in_every_migration_has_row_level_security(self) -> None:
        sql = _all_sql()
        created = set(re.findall(r"create table (?:if not exists )?(\w+)", sql, re.I))
        with_rls = set(re.findall(r"alter table\s+(\w+)\s+enable row level security", sql, re.I))
        assert created, "no tables found — migration path moved?"
        assert created - with_rls == set()

    def test_engine_output_is_read_only_and_user_rows_are_owner_only(self) -> None:
        sql = _all_sql()
        policies = re.findall(r"create policy \"[^\"]+\" on (\w+)\s+(.*?);", sql, re.I | re.S)
        by_table: dict[str, list[str]] = {}
        for table, body in policies:
            by_table.setdefault(table, []).append(" ".join(body.split()).lower())

        # Anonymous clients may read engine output but never write it: every
        # policy on these tables is SELECT-only.
        for table in ("signals", "symbols", "engine_runs", "calibration"):
            assert by_table[table], f"{table} has no read policy"
            assert all(b.startswith("for select") for b in by_table[table]), table
        # Internal tables get no policy at all → service-role only.
        assert "detector_hits" not in by_table
        assert "forward_returns" not in by_table
        # Per-user tables are scoped to the caller's auth.uid().
        assert "auth.uid() = id" in by_table["profiles"][0]
        assert "auth.uid() = user_id" in by_table["watchlist"][0]
        assert "auth.uid() = user_id" in by_table["universes"][0]


# ═══════════════════════════════════════════════════════════════════════════
# Weekly calibration — realised forward returns joined to past signals
# ═══════════════════════════════════════════════════════════════════════════


@dataclass
class _FakeCalibrationStore:
    hits: list[Any]
    resolved: list[Any] = field(default_factory=list)
    written: list[Any] = field(default_factory=list)

    def fetch_unresolved_detector_hits(self, horizon: int, cutoff: str, limit: int = 0):
        return self.hits

    def fetch_forward_returns(self, horizon: int):
        return self.resolved

    def write_forward_returns(self, rows):
        self.written.extend(rows)


def _price_frame(closes: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2026-01-05 20:00", periods=len(closes), freq="B", tz="UTC")
    return pd.DataFrame({"Close": closes}, index=idx)


def _fetcher_returning(df: pd.DataFrame) -> type:
    """A DataFetcher stand-in whose fetch() always returns ``df``."""

    class _Fetcher:
        def __init__(self, settings: Any = None) -> None:
            pass

        def fetch(self, ticker: str, period: str) -> Any:
            return type("OHLCV", (), {"df": df})()

    return _Fetcher


class TestWeeklyCalibration:
    def test_runs_saturday_morning_and_calls_the_supabase_calibrator(self) -> None:
        wf = _workflow("calibrate.yml")
        assert _crons(wf) == ["0 6 * * 6"]
        assert "scripts/calibrate_supabase.py --horizon-days" in _run_scripts(
            wf["jobs"]["calibrate"]
        )

    def test_forward_return_matches_bars_across_timezone_offsets(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import scripts.calibrate_supabase as cal
        from signals_app.db.calibration_store import DetectorHitRow

        frame = _price_frame([100.0, 101.0, 102.0, 110.0, 111.0])
        monkeypatch.setattr(cal, "DataFetcher", _fetcher_returning(frame))
        # Same instant as the first bar, but written with a -05:00 offset —
        # Postgres hands it back normalised, and the match must still hold.
        bar_ts = "2026-01-05T15:00:00-05:00"
        store = _FakeCalibrationStore(hits=[DetectorHitRow("AAPL", bar_ts, "BULLISH", "MOMENTUM")])

        returns = cal.compute_and_write_forward_returns(store, horizon_days=3)

        assert returns[("AAPL", bar_ts)] == pytest.approx(0.10)
        assert len(store.written) == 1

    def test_skips_already_resolved_and_bars_without_enough_future(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import scripts.calibrate_supabase as cal
        from signals_app.db.calibration_store import DetectorHitRow, ForwardReturnRow

        fetched: list[str] = []
        frame = _price_frame([100.0, 101.0, 102.0, 103.0])

        class Fetcher:
            def __init__(self, settings: Any) -> None:
                pass

            def fetch(self, ticker: str, period: str):
                fetched.append(ticker)
                return type("R", (), {"df": frame})()

        monkeypatch.setattr(cal, "DataFetcher", Fetcher)
        late_bar = frame.index[-1].isoformat()  # no bar 3 days after it
        store = _FakeCalibrationStore(
            hits=[
                DetectorHitRow("DONE", "2026-01-05T20:00:00+00:00", "BULLISH", "TREND"),
                DetectorHitRow("MSFT", late_bar, "BULLISH", "TREND"),
            ],
            resolved=[ForwardReturnRow("DONE", "2026-01-05T20:00:00+00:00", 3, 0.02)],
        )

        returns = cal.compute_and_write_forward_returns(store, horizon_days=3)

        assert fetched == ["MSFT"]  # DONE is never re-fetched
        assert store.written == []
        assert returns == {("DONE", "2026-01-05T20:00:00+00:00"): 0.02}


# ═══════════════════════════════════════════════════════════════════════════
# Weekly scorer retrain — after calibration, with a drift check
# ═══════════════════════════════════════════════════════════════════════════


class TestWeeklyScorerRetrain:
    def test_runs_after_calibration_and_treats_a_missed_ship_bar_as_success(self) -> None:
        retrain, calibrate = _workflow("retrain.yml"), _workflow("calibrate.yml")
        (retrain_cron,) = _crons(retrain)
        (calibrate_cron,) = _crons(calibrate)
        r_min, r_hour, *_, r_dow = retrain_cron.split()
        c_min, c_hour, *_, c_dow = calibrate_cron.split()
        assert r_dow == c_dow
        assert (int(r_hour), int(r_min)) > (int(c_hour), int(c_min))

        script = _run_scripts(retrain["jobs"]["retrain"])
        assert '[ "$rc" -ne 3 ]' in script
        train_source = (ROOT / "scripts" / "train_scorer.py").read_text()
        assert re.search(r"^EXIT_NOT_PUBLISHED = 3\b", train_source, re.M)
        step_names = [s.get("name") for s in retrain["jobs"]["retrain"]["steps"]]
        assert step_names.index("Drift check") > step_names.index("Train and publish")

    def test_drift_alert_needs_four_straight_weeks_below_half_the_backtest_ic(self) -> None:
        from signals_app.scoring.drift import drift_alert

        decayed = [{"live_ic": 0.01, "backtest_ic": 0.08}] * 4
        assert drift_alert(decayed) is True
        # One healthy week in the window clears the alarm.
        assert drift_alert(decayed[:3] + [{"live_ic": 0.05, "backtest_ic": 0.08}]) is False
        # Fewer than four weeks of history is not enough evidence.
        assert drift_alert(decayed[:3]) is False
        # A week with no measurable IC is absence of data, not decay.
        assert drift_alert(decayed[:3] + [{"live_ic": float("nan"), "backtest_ic": 0.08}]) is False

    def test_weekly_live_ic_is_the_mean_daily_rank_ic_per_week(self) -> None:
        from signals_app.scoring.drift import MIN_NAMES_PER_DAY, weekly_live_ic

        rows = []
        for day in ("2026-09-14", "2026-09-15"):  # same ISO week (Mon, Tue)
            for i in range(MIN_NAMES_PER_DAY):
                rows.append({"bar_ts": f"{day}T20:00:00Z", "p_outperform": i, "realized_excess": i})
        # A day with too few names contributes nothing.
        rows.append({"bar_ts": "2026-09-16T20:00:00Z", "p_outperform": 1, "realized_excess": 1})

        weekly = weekly_live_ic(pd.DataFrame(rows))

        assert len(weekly) == 1
        assert weekly.iloc[0]["live_ic"] == pytest.approx(1.0)
        assert weekly.iloc[0]["n_dates"] == 2
        assert str(weekly.iloc[0]["week_start"].date()) == "2026-09-14"


# ═══════════════════════════════════════════════════════════════════════════
# Backfill — historical signals for a ticker list, on demand
# ═══════════════════════════════════════════════════════════════════════════


@dataclass
class _Bar:
    date: pd.Timestamp
    signals: list[Any]


class _RecordingWriter:
    def __init__(self) -> None:
        self.symbols: list[str] = []
        self.hits: list[tuple[str, str, int]] = []

    def ensure_symbol(self, ticker: str) -> None:
        self.symbols.append(ticker)

    def write_detector_hits(self, ticker: str, bar_ts: str, signals: list[Any]) -> None:
        self.hits.append((ticker, bar_ts, len(signals)))


class TestBackfill:
    def test_is_dispatch_only_and_never_scheduled(self) -> None:
        wf = _workflow("backfill.yml")
        assert set(wf["on"]) == {"workflow_dispatch"}
        assert wf["concurrency"]["cancel-in-progress"] is False
        assert "scripts/backfill_history.py $SYMBOLS" in _run_scripts(wf["jobs"]["backfill"])

    def test_writes_hits_only_for_bars_that_have_signals(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import scripts.backfill_history as bf

        bars = [
            _Bar(pd.Timestamp("2026-01-05"), ["a", "b"]),
            _Bar(pd.Timestamp("2026-01-06"), []),
            _Bar(pd.Timestamp("2026-01-07"), ["c"]),
        ]
        frame = pd.DataFrame({"Close": np.arange(300.0)})
        monkeypatch.setattr(bf, "DataFetcher", _fetcher_returning(frame))
        monkeypatch.setattr(bf, "compute_indicators", lambda df: df)
        monkeypatch.setattr(bf, "scan_historical", lambda df: bars)
        writer = _RecordingWriter()

        result = bf.backfill_one_symbol("AAPL", "5y", writer, settings=None)

        assert result.ok and result.bars_scanned == 3 and result.hits_written == 3
        assert writer.symbols == ["AAPL"]
        assert [(t, n) for t, _, n in writer.hits] == [("AAPL", 2), ("AAPL", 1)]

    def test_one_bad_ticker_is_reported_not_raised(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import scripts.backfill_history as bf

        class Fetcher:
            def __init__(self, settings: Any) -> None:
                pass

            def fetch(self, ticker: str, period: str):
                if ticker == "BAD":
                    raise ConnectionError("yfinance hiccup")
                return type("R", (), {"df": pd.DataFrame({"Close": [1.0] * 5})})()

        monkeypatch.setattr(bf, "DataFetcher", Fetcher)
        monkeypatch.setattr(bf, "get_settings", lambda: None)

        results = {r.ticker: r for r in bf.backfill_history(["BAD", "TINY"], writer=None)}

        assert results["BAD"].ok is False and "hiccup" in (results["BAD"].reason or "")
        assert results["TINY"].reason == "insufficient_bars"


# ═══════════════════════════════════════════════════════════════════════════
# CI — ruff, mypy, pytest; tsc, static build and Playwright
# ═══════════════════════════════════════════════════════════════════════════


class TestContinuousIntegration:
    def test_runs_on_every_pull_request_and_on_main(self) -> None:
        wf = _workflow("ci.yml")
        assert "pull_request" in wf["on"]
        assert wf["on"]["push"]["branches"] == ["main"]
        assert wf["concurrency"]["cancel-in-progress"] is True

    def test_backend_job_lints_type_checks_and_runs_pytest_as_a_hard_gate(self) -> None:
        steps = {s.get("name"): s.get("run", "") for s in _workflow("ci.yml")["jobs"]["backend"]["steps"]}
        assert "ruff check" in steps["Ruff check"]
        assert "mypy src/signals_app" in steps["Mypy"]
        assert steps["Pytest"].strip() == "pytest -q"  # no `|| echo` escape hatch

    def test_frontend_job_type_checks_builds_then_runs_playwright_against_it(self) -> None:
        steps = [s.get("run", "") for s in _workflow("ci.yml")["jobs"]["frontend"]["steps"]]
        order = [
            next(i for i, run in enumerate(steps) if needle in run)
            for needle in ("npx tsc --noEmit", "npm run build", "npm run test:e2e")
        ]
        assert order == sorted(order)
        config = (ROOT / "web" / "playwright.config.ts").read_text()
        assert "start:static" in config or "serve-static" in config
