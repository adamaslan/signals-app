"""Feature tests for the "Local dev machine" half of the app — three per feature.

Covers the universe-scan CLI, the single-ticker engine, the local FastAPI,
the SQLite cache, the MCP server, CLI universes, and the research scripts.
Everything runs offline: yfinance, Supabase and the pipeline are stubbed or
bypassed, and file-writing tests use tmp_path.

See docs/FEATURE_TESTS.md for the catalogue.
"""
from __future__ import annotations

import csv
import importlib
import itertools
import json
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


def _run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, *args], cwd=ROOT, capture_output=True, text=True, timeout=120
    )


# ═══════════════════════════════════════════════════════════════════════════
# Universe scan CLI — scripts/scan_universe.py (--dry-run: gate + log only)
# ═══════════════════════════════════════════════════════════════════════════


class TestUniverseScanCli:
    def test_refuses_to_run_with_no_symbols(self) -> None:
        proc = _run_script("scripts/scan_universe.py", "--dry-run")
        assert proc.returncode == 2
        assert "no symbols given" in proc.stderr

    @pytest.mark.parametrize("spec", ["4/4", "-1/4", "one/four", "2"])
    def test_rejects_a_malformed_or_out_of_range_shard(self, spec: str) -> None:
        proc = _run_script("scripts/scan_universe.py", "AAPL", "--dry-run", f"--shard={spec}")
        assert proc.returncode == 2
        assert "--shard" in proc.stderr

    def test_dry_run_never_opens_a_writer_and_shards_before_limiting(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import scripts.scan_universe as cli
        import signals_app.db.supabase as supabase_mod

        seen: dict[str, Any] = {}

        def fake_scan(symbols: list[str], **kwargs: Any) -> list[Any]:
            seen["symbols"] = symbols
            seen.update(kwargs)
            return []

        def no_writer(*_a: Any, **_k: Any) -> None:
            raise AssertionError("--dry-run must not construct a SupabaseWriter")

        monkeypatch.setattr(cli, "scan_universe", fake_scan)
        monkeypatch.setattr(supabase_mod, "SupabaseWriter", no_writer)
        monkeypatch.setattr(
            sys,
            "argv",
            ["scan_universe.py", "E", "C", "A", "D", "B", "A", "--shard", "0/2", "--limit", "2", "--dry-run"],
        )

        cli.main()

        # Sorted + de-duped → A B C D E; shard 0/2 → A C E; limit 2 → A C.
        assert seen["symbols"] == ["A", "C"]
        assert seen["writer"] is None and seen["dry_run"] is True
        assert "Scanned 0 symbols" in capsys.readouterr().out


# ═══════════════════════════════════════════════════════════════════════════
# Single-ticker engine — scripts/signals_engine_single.py (+ sigloc.py)
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture(scope="module")
def engine():
    return importlib.import_module("scripts.signals_engine_single")


class TestSingleTickerEngine:
    def test_publication_gate_needs_quality_signal_count_and_confluence(self, engine) -> None:
        q, n, c = engine.PUBLISH_MIN_DATA_QUALITY, engine.PUBLISH_MIN_SIGNALS, engine.PUBLISH_MIN_CONFLUENCE_SCORE
        assert engine.passes_gate(q, n, c) is True
        assert engine.passes_gate(q - 0.01, n, c) is False
        assert engine.passes_gate(q, n - 1, c) is False
        assert engine.passes_gate(q, n, c - 0.01) is False
        assert engine.passes_gate(q, n, -c) is True  # either direction by default
        assert engine.passes_gate(q, n, -c, direction="bullish") is False
        assert engine.passes_gate(q, n, c, direction="bearish") is False

    def test_trending_signals_take_their_direction_from_the_name(self, engine) -> None:
        up = engine.Signal("ADX UPTREND", "TRENDING", "TREND")
        down = engine.Signal("ADX DOWNTREND", "TRENDING", "TREND")

        assert engine.rank_signals([up])["bull_count"] == 1
        assert engine.rank_signals([down])["bear_count"] == 1
        assert engine.rank_signals([up, down])["score"] == pytest.approx(0.0)

    def test_confluence_rewards_diverse_categories_and_transitions(self, engine) -> None:
        narrow = [engine.Signal("RSI OVERSOLD", "BULLISH", "RSI")] * 2
        diverse = [
            engine.Signal("MA CROSS", "BULLISH", "MA_CROSS"),
            engine.Signal("MACD CROSS", "BULLISH", "MACD"),
            engine.Signal("VOLUME SPIKE", "BULLISH", "VOLUME"),
            engine.Signal("RSI OVERSOLD", "BULLISH", "RSI"),
        ]
        base = 2.0

        assert engine.enhance_confluence(0.0, diverse) == 0.0
        narrow_score = engine.enhance_confluence(base, narrow)
        diverse_score = engine.enhance_confluence(base, diverse)
        assert narrow_score < base  # < MIN_CATEGORIES → diversity penalty
        assert diverse_score > base
        # The adjustment is symmetric: a bearish base is pushed further negative.
        assert engine.enhance_confluence(-base, diverse) == pytest.approx(-diverse_score)


# ═══════════════════════════════════════════════════════════════════════════
# Local API — FastAPI serving /signals/{symbol}, /history and /health
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture
def api_client():
    from fastapi.testclient import TestClient

    from signals_app.api.main import app

    # Not used as a context manager, so the lifespan (which opens the real
    # ./signals_local.db) never runs.
    return TestClient(app)


class TestLocalApi:
    def test_health_is_ok_and_cors_is_open_for_next_dev(self, api_client) -> None:
        res = api_client.get("/health", headers={"Origin": "http://localhost:3000"})
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}
        assert res.headers["access-control-allow-origin"] == "*"

    @pytest.mark.parametrize(
        ("error_name", "status"),
        [("SymbolNotFound", 404), ("InvalidPeriod", 400), ("InsufficientData", 400), ("UpstreamUnavailable", 503)],
    )
    def test_signals_route_maps_domain_errors_to_http_status(
        self, api_client, monkeypatch: pytest.MonkeyPatch, error_name: str, status: int
    ) -> None:
        from signals_app import service

        error_cls = getattr(service, error_name)

        async def analyze(*_a: Any, **_k: Any) -> None:
            raise error_cls("nope")

        monkeypatch.setattr(service, "analyze", analyze)

        res = api_client.get("/signals/ZZZZ", params={"period": "3mo", "no_llm": "true"})
        assert res.status_code == status
        assert res.json()["detail"] == "nope"

    def test_history_returns_the_browser_history_shape_and_bounds_the_limit(
        self, api_client, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app import service
        from signals_app.db.ops import RunRecord

        captured: dict[str, Any] = {}

        async def history(symbol: str, limit: int, offset: int) -> list[RunRecord]:
            captured.update(symbol=symbol, limit=limit, offset=offset)
            return [RunRecord(1, "AAPL", "3mo", "3mo", "buy", 0.7, False, True, "v3", 123)]

        monkeypatch.setattr(service, "history", history)

        res = api_client.get("/history/aapl", params={"limit": 10, "offset": 5})
        assert res.status_code == 200
        assert res.json() == [
            {
                "id": 1, "ticker": "AAPL", "period": "3mo", "resolvedPeriod": "3mo",
                "signal": "buy", "confidence": 0.7, "aiDegraded": False, "noLlm": True,
                "promptVersion": "v3", "ts": 123,
            }
        ]
        assert captured == {"symbol": "aapl", "limit": 10, "offset": 5}
        assert api_client.get("/history/aapl", params={"limit": 201}).status_code == 422
        assert api_client.get("/history/aapl", params={"limit": 0}).status_code == 422


# ═══════════════════════════════════════════════════════════════════════════
# SQLite cache — local persistence when Supabase isn't configured
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture
async def sqlite_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from signals_app.db import session

    monkeypatch.setattr(session, "_engine", None)
    monkeypatch.setattr(session, "_session_factory", None)
    await session.init_db(f"sqlite+aiosqlite:///{tmp_path / 'cache.db'}")
    yield tmp_path / "cache.db"
    await session._engine.dispose()


class TestSqliteCache:
    def test_defaults_to_a_local_sqlite_file_and_upgrades_postgres_urls(self) -> None:
        from signals_app.db.session import LOCAL_SQLITE_URL, _build_db_url

        assert _build_db_url(None) == LOCAL_SQLITE_URL
        assert LOCAL_SQLITE_URL.endswith("signals_local.db")
        assert _build_db_url("postgres://u@h/db") == "postgresql+asyncpg://u@h/db"
        assert _build_db_url("postgresql://u@h/db") == "postgresql+asyncpg://u@h/db"
        assert _build_db_url("postgresql+asyncpg://u@h/db") == "postgresql+asyncpg://u@h/db"

    async def test_runs_persist_to_disk_and_read_back_newest_first(
        self, sqlite_db: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app.db import ops

        # Patch the module's `time` reference, not time.time globally — SQLAlchemy
        # and logging read the clock too.
        ticks = itertools.count(1000.0, 1000.0)
        monkeypatch.setattr(ops, "time", SimpleNamespace(time=lambda: next(ticks)))

        await ops.record_run("aapl", "3mo", "3mo", "buy", 0.6, False, False, "v1")
        await ops.record_run("MSFT", "3mo", "3mo", "sell", 0.7, False, False, "v1")
        await ops.record_run("AAPL", "1y", "1y", "hold", None, True, True, None)

        rows = await ops.get_ticker_history("Aapl")
        assert sqlite_db.is_file()
        assert [r.direction for r in rows] == ["hold", "buy"]
        assert all(r.ticker == "AAPL" for r in rows)
        assert rows[0].ts > rows[1].ts
        assert (await ops.get_ticker_history("AAPL", limit=1, offset=1))[0].direction == "buy"

    async def test_using_the_cache_before_init_is_a_clear_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app.db import session

        monkeypatch.setattr(session, "_session_factory", None)
        with pytest.raises(RuntimeError, match="init_db"):
            session.get_session()


# ═══════════════════════════════════════════════════════════════════════════
# MCP server — the engine as tools for an AI client
# ═══════════════════════════════════════════════════════════════════════════


def _mcp_server(monkeypatch: pytest.MonkeyPatch, *, allow_writes: bool = False):
    pytest.importorskip("mcp", reason="the 'mcp' package is an optional dependency")
    monkeypatch.setenv("SIGNALS_MCP_ALLOW_WRITES", "1" if allow_writes else "0")
    import signals_app.mcp.server as srv

    importlib.reload(srv)
    return srv, srv.build_server()


async def _call_tool(server: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    res = await server.call_tool(name, args)
    content = res[0] if isinstance(res, tuple) else res.content
    return json.loads(content[0].text)


class TestMcpServer:
    async def test_list_universe_reports_the_scanned_seed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _srv, server = _mcp_server(monkeypatch)

        out = await _call_tool(server, "list_universe", {})

        assert out["count"] == 954
        assert out["tickers"][:2] == ["A", "AA"]

    async def test_signal_history_tool_uppercases_and_passes_the_limit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from signals_app import service
        from signals_app.db.ops import RunRecord

        async def history(symbol: str, limit: int = 50, offset: int = 0) -> list[RunRecord]:
            assert limit == 3
            return [RunRecord(7, "NVDA", "3mo", "3mo", "buy", 0.8, False, False, "v3", 99)]

        monkeypatch.setattr(service, "history", history)
        _srv, server = _mcp_server(monkeypatch)

        out = await _call_tool(server, "get_signal_history", {"symbol": "nvda", "limit": 3})

        assert out["ticker"] == "NVDA"
        assert out["runs"][0]["signal"] == "buy"

    async def test_write_tool_is_opt_in_and_defaults_to_dry_run(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _srv, locked = _mcp_server(monkeypatch)
        assert "run_scan" not in {t.name for t in await locked.list_tools()}

        _srv, server = _mcp_server(monkeypatch, allow_writes=True)
        run_scan = next(t for t in await server.list_tools() if t.name == "run_scan")
        assert run_scan.input_schema["properties"]["dry_run"]["default"] is True

    # KNOWN GAP (extra to the three above): server.py says COMPLIANCE.md's
    # short-form disclaimer is "the source of truth for this wording. Do not
    # paraphrase it", but DISCLAIMER drops two sentences — "We are not a
    # registered investment adviser or broker-dealer." and "You are solely
    # responsible for your decisions." strict=True flips this red once the
    # wording is synced, so the marker gets removed.
    @pytest.mark.xfail(strict=True, reason="MCP DISCLAIMER omits two COMPLIANCE.md sentences")
    def test_disclaimer_is_the_compliance_short_form_verbatim(self) -> None:
        pytest.importorskip("mcp", reason="the 'mcp' package is an optional dependency")
        from signals_app.mcp.server import DISCLAIMER

        text = (ROOT / "COMPLIANCE.md").read_text()
        block = text.split("Minimum short-form text")[1].split("\n\n")[1]
        short_form = " ".join(
            line.removeprefix(">").strip() for line in block.splitlines()
        ).replace("**", "")
        assert " ".join(DISCLAIMER.split()) == " ".join(short_form.split())


# ═══════════════════════════════════════════════════════════════════════════
# CLI universes — ~/.signals/universes/*.csv, browser-export JSON interop
# ═══════════════════════════════════════════════════════════════════════════


@pytest.fixture
def universe_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNALS_UNIVERSE_DIR", str(tmp_path))
    return tmp_path


class TestCliUniverses:
    def test_create_writes_a_plain_csv_that_loads_back_normalised(self, universe_dir: Path) -> None:
        from signals_app import universes

        created = universes.create_universe("Tech", [" aapl", "MSFT", "aapl", "", "nvda "])

        assert created.path == universe_dir / "tech.csv"
        assert created.path.read_text().splitlines() == ["ticker", "AAPL", "MSFT", "NVDA"]
        loaded = universes.load_universe("TECH")
        assert loaded.tickers == ["AAPL", "MSFT", "NVDA"]
        assert [u.name for u in universes.list_universes()] == ["tech"]

    def test_unsafe_names_and_silent_overwrites_are_refused(self, universe_dir: Path) -> None:
        from signals_app import universes

        for bad in ("../escape", "has space", "", "-leading"):
            with pytest.raises(universes.InvalidUniverseName):
                universes.create_universe(bad, ["AAPL"])
        universes.create_universe("core", ["AAPL"])
        with pytest.raises(universes.UniverseExists):
            universes.create_universe("core", ["MSFT"])
        assert universes.create_universe("core", ["MSFT"], overwrite=True).tickers == ["MSFT"]
        universes.delete_universe("core")
        with pytest.raises(universes.UniverseNotFound):
            universes.load_universe("core")

    # KNOWN GAP: the browser's exportUniverse() (web/src/lib/universe.ts)
    # nests the basket as {exportedAt, universe: {name, tickers, ...}, runs,
    # backtests}, but from_export_json only looks for a top-level
    # "tickers"/"symbols" key — so a real browser export raises
    # UniverseError. strict=True: this xfail turns into a failure the moment
    # the parser learns the nested shape, so the marker gets removed.
    @pytest.mark.xfail(strict=True, reason="from_export_json ignores the browser's nested 'universe' key")
    def test_imports_the_json_the_browser_actually_exports(self) -> None:
        from signals_app import universes

        cli_json = universes.to_export_json(
            universes.Universe(name="tech", tickers=["AAPL", "MSFT"], path=Path("x.csv"))
        )
        assert universes.from_export_json(cli_json) == ("tech", ["AAPL", "MSFT"])

        browser_export = {
            "exportedAt": "2026-09-24T12:00:00.000Z",
            "universe": {
                "name": "My Basket",
                "note": "",
                "tickers": ["AAPL", "MSFT"],
                "defaultPeriod": "3mo",
                "defaultNoLlm": False,
                "createdAt": 1,
                "updatedAt": 1,
                "revision": 1,
                "coverage": None,
            },
            "runs": [],
            "backtests": [],
        }
        name, tickers = universes.from_export_json(json.dumps(browser_export))
        assert tickers == ["AAPL", "MSFT"]
        assert name == "My Basket"


# ═══════════════════════════════════════════════════════════════════════════
# Research scripts — liquidity ranking for a second 2,000-ticker universe
# ═══════════════════════════════════════════════════════════════════════════

RANK_SCRIPT = ROOT / "scripts" / "rank_next2000_prototype.py"

NASDAQ_HEADER = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares"
OTHER_HEADER = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol"


def _write_listings(root: Path) -> None:
    (root / "nasdaqlisted.txt").write_text(
        "\n".join(
            [
                NASDAQ_HEADER,
                "BIG|Big Co Common Stock|Q|N|N|100|N|N",
                "MID|Mid Co Common Stock|Q|N|N|100|N|N",
                "THIN|Thin Co Common Stock|Q|N|N|100|N|N",
                "SEED|Already Seeded Inc Common Stock|Q|N|N|100|N|N",
                "QQQX|Some Index ETF|Q|N|N|100|Y|N",
                "TSTX|Test Issue Common Stock|Q|Y|N|100|N|N",
                "DEFQ|Deficient Co Common Stock|Q|N|D|100|N|N",
                "WRNT|Acme Corp Warrant|Q|N|N|100|N|N",
                "File Creation Time: 0924202600:00||||||",
            ]
        )
    )
    (root / "otherlisted.txt").write_text(
        "\n".join(
            [
                OTHER_HEADER,
                "BRK.B|Berkshire Class B Common Stock|N|BRK.B|N|100|N|BRK.B",
                "PFD$A|Some Preferred Stock|N|PFD$A|N|100|N|PFD$A",
                "File Creation Time: 0924202600:00||||||",
            ]
        )
    )


def _fake_download(closes: dict[str, tuple[float, int]], short: set[str]):
    """yf.download stand-in: ticker → (close, volume) for a flat 20-bar history;
    tickers in ``short`` get only 5 bars; anything else is absent."""
    requested: list[str] = []

    def download(chunk: list[str], **_kwargs: Any) -> pd.DataFrame:
        requested.extend(chunk)
        idx = pd.date_range("2026-08-24", periods=20, freq="B")
        frames = {}
        for t in chunk:
            if t not in closes:
                continue
            close, volume = closes[t]
            bars = 5 if t in short else 20
            frames[t] = pd.DataFrame({"Close": [close] * bars, "Volume": [volume] * bars}, index=idx[:bars])
        return pd.concat(frames, axis=1)

    download.requested = requested  # type: ignore[attr-defined]
    return download


@pytest.fixture
def ranked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    if not RANK_SCRIPT.is_file():
        pytest.skip("scripts/rank_next2000_prototype.py not on this branch (lands with feat/landing-signal-guide)")
    import yfinance

    (tmp_path / "seed").mkdir()
    with (tmp_path / "seed" / "universe_symbols.csv").open("w", newline="") as f:
        csv.writer(f).writerows([["ticker"], ["SEED"]])
    listings = tmp_path / "listings"
    listings.mkdir()
    _write_listings(listings)

    download = _fake_download(
        {"BIG": (50.0, 1_000_000), "MID": (10.0, 200_000), "THIN": (2.0, 1_000), "BRK-B": (400.0, 50_000)},
        short={"THIN"},
    )
    monkeypatch.setattr(yfinance, "download", download)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(RANK_SCRIPT), str(listings)])

    runpy.run_path(str(RANK_SCRIPT), run_name="__main__")

    out = pd.read_csv(listings / "liquidity_ranked.csv")
    return {"out": out, "requested": download.requested, "stdout": capsys.readouterr().out}


class TestResearchScripts:
    def test_pool_excludes_etfs_test_issues_derivatives_and_the_existing_seed(self, ranked) -> None:
        assert sorted(ranked["requested"]) == ["BIG", "BRK-B", "MID", "THIN"]

    def test_ranks_by_median_dollar_volume_and_writes_the_csv(self, ranked) -> None:
        out = ranked["out"]
        assert list(out["ticker"]) == ["BIG", "BRK-B", "MID"]
        assert out.iloc[0]["med_dollar_vol_20d"] == pytest.approx(50.0 * 1_000_000)
        assert list(out.columns) == ["ticker", "name", "close", "med_dollar_vol_20d", "bars"]

    def test_counts_short_history_as_failed_instead_of_ranking_it(self, ranked) -> None:
        assert "THIN" not in set(ranked["out"]["ticker"])
        assert "pool=4 ok=3 failed=1" in ranked["stdout"]
