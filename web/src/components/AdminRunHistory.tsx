"use client";

/**
 * Admin profile — one place for every kind of run this device has made:
 * universe scans, cached backtests, and single-ticker analyses. There's no
 * separate account system: the single on-device profile (db.ts PROFILE_ID)
 * *is* the admin. All of it lives in the local Dexie DB, not Supabase.
 *
 * A universe picker scopes the scan + backtest lists. It starts on the
 * auto-seeded default ("All Symbols") universe, since that's the one most
 * scans run against; "All universes" shows everything.
 */
import { useState } from "react";
import Link from "next/link";
import { useLiveQuery } from "dexie-react-hooks";
import {
  getBacktestHistory,
  getUniverseRunHistory,
  listUniverses,
} from "@/lib/universe";
import { useProfile } from "@/lib/useProfile";
import { RecentRunsTable } from "@/components/RecentRunsTable";

const ALL_UNIVERSES = "all";
const RUN_HISTORY_LIMIT = 50;
const ANALYSIS_HISTORY_LIMIT = 50;

type UniverseScope = number | typeof ALL_UNIVERSES;

const STATUS_STYLES: Record<string, string> = {
  complete: "text-emerald-400",
  partial: "text-amber-400",
  running: "text-sky-400",
  failed: "text-red-400",
};

function fmtDate(ts: number): string {
  return new Date(ts).toLocaleString();
}

function fmtPct(value: number | null): string {
  return value == null ? "—" : `${Math.round(value * 100)}%`;
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    <h2 className="text-gray-400 text-xs font-semibold uppercase tracking-widest">
      {children}
    </h2>
  );
}

function EmptyNote({ children }: { children: React.ReactNode }) {
  return <p className="text-gray-600 text-sm">{children}</p>;
}

export function AdminRunHistory() {
  const { profile, ready } = useProfile();
  const universes = useLiveQuery(() => listUniverses(), [], null);
  const [picked, setPicked] = useState<UniverseScope | null>(null);

  const defaultUniverse = universes?.find((u) => u.isDefault) ?? null;
  const scope: UniverseScope =
    picked ?? defaultUniverse?.id ?? ALL_UNIVERSES;
  const scopeId = scope === ALL_UNIVERSES ? null : scope;

  const runs = useLiveQuery(
    () => getUniverseRunHistory(scopeId, RUN_HISTORY_LIMIT),
    [scopeId],
    null,
  );
  const backtests = useLiveQuery(
    () => getBacktestHistory(scopeId),
    [scopeId],
    null,
  );

  return (
    <div className="space-y-8">
      <div className="rounded-xl bg-[#1a1a2e] border border-white/5 p-4">
        <div className="text-xs text-gray-500 uppercase tracking-wide">
          Admin
        </div>
        <div className="text-white font-semibold mt-1">
          {ready ? profile?.name ?? "Trader" : "…"}
        </div>
        <div className="text-gray-500 text-xs mt-1">
          Analyses run: {ready ? profile?.totalRuns ?? 0 : "…"} · universe
          scans shown: {runs?.length ?? "…"} · backtests shown:{" "}
          {backtests?.length ?? "…"}
        </div>
      </div>

      <div className="rounded-xl bg-[#1a1a2e] border border-white/5 p-4 space-y-3">
        <label
          htmlFor="admin-universe"
          className="block text-xs text-gray-500 uppercase tracking-wide"
        >
          Universe
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <select
            id="admin-universe"
            data-testid="admin-universe-select"
            value={String(scope)}
            onChange={(e) =>
              setPicked(
                e.target.value === ALL_UNIVERSES
                  ? ALL_UNIVERSES
                  : Number(e.target.value),
              )
            }
            className="flex-1 min-w-0 rounded-lg bg-[#0f0f1a] border border-white/10 px-3 py-2 text-sm text-white"
          >
            {(universes ?? []).map((u) => (
              <option key={u.id} value={String(u.id)}>
                {u.isDefault ? "★ " : ""}
                {u.name} · {u.tickers.length} tickers
              </option>
            ))}
            <option value={ALL_UNIVERSES}>All universes</option>
          </select>
          {defaultUniverse && scope !== defaultUniverse.id && (
            <button
              type="button"
              onClick={() => setPicked(defaultUniverse.id ?? ALL_UNIVERSES)}
              className="text-xs text-indigo-300 hover:text-indigo-200"
            >
              Use default ({defaultUniverse.tickers.length})
            </button>
          )}
          {scopeId != null && (
            <Link
              href={`/universe/?id=${scopeId}`}
              className="rounded-lg bg-indigo-600 hover:bg-indigo-500 px-3 py-2 text-sm font-semibold text-white"
            >
              Open &amp; scan →
            </Link>
          )}
        </div>
        {universes != null && defaultUniverse == null && (
          <EmptyNote>
            The default all-symbols universe hasn&apos;t been seeded on this
            device yet — reload the page to seed it.
          </EmptyNote>
        )}
      </div>

      <section className="space-y-3">
        <SectionHeading>Universe scans</SectionHeading>
        {runs != null && runs.length === 0 && (
          <EmptyNote>
            No scans yet for this selection. Open the universe and hit
            &ldquo;Run&rdquo; — each scan will show up here.
          </EmptyNote>
        )}
        <ul className="space-y-2" data-testid="admin-scan-history">
          {(runs ?? []).map((run) => (
            <li
              key={run.id}
              className="rounded-xl bg-[#1a1a2e] border border-white/5 p-4"
            >
              <Link
                href={`/universe/?id=${run.universeId}`}
                className="flex items-center justify-between gap-4"
              >
                <div className="min-w-0">
                  <span className="font-semibold text-white">
                    {run.universeName}
                  </span>
                  <span
                    className={`text-xs ml-2 ${STATUS_STYLES[run.status] ?? "text-gray-400"}`}
                  >
                    {run.status}
                  </span>
                  <div className="text-gray-600 text-xs mt-0.5">
                    {fmtDate(run.startedAt)} · {run.period} · rev{" "}
                    {run.universeRevision}
                  </div>
                </div>
                {run.summary && (
                  <div className="text-right text-xs text-gray-400 shrink-0">
                    <div>
                      <span className="text-emerald-400">
                        ▲{run.summary.bullish}
                      </span>{" "}
                      <span className="text-red-400">
                        ▼{run.summary.bearish}
                      </span>{" "}
                      <span className="text-gray-400">
                        ●{run.summary.neutral}
                      </span>
                    </div>
                    <div className="text-gray-600">
                      {run.summary.counted} scored · avg conf{" "}
                      {fmtPct(run.summary.avgConfidence)}
                    </div>
                  </div>
                )}
              </Link>
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-3">
        <SectionHeading>Backtests</SectionHeading>
        {backtests != null && backtests.length === 0 && (
          <EmptyNote>
            No backtests yet for this selection. Run one from a universe page
            — its result will show up here.
          </EmptyNote>
        )}
        <ul className="space-y-2">
          {(backtests ?? []).map((bt) => (
            <li
              key={bt.id}
              className="rounded-xl bg-[#1a1a2e] border border-white/5 p-4"
            >
              <Link
                href={`/universe/?id=${bt.universeId}`}
                className="flex items-center justify-between gap-4"
              >
                <div className="min-w-0">
                  <span className="font-semibold text-white">
                    {bt.universeName}
                  </span>
                  <span className="text-gray-500 text-sm ml-2">
                    {bt.horizonDays}d horizon
                  </span>
                  <div className="text-gray-600 text-xs mt-0.5">
                    {fmtDate(bt.ranAt)}
                  </div>
                </div>
                <div className="text-right text-xs text-gray-400 shrink-0">
                  <div>
                    {bt.hitsTotal}/{bt.signalsTotal} hits
                  </div>
                  <div className="text-gray-600">
                    {bt.tickersScored}/{bt.tickersRequested} tickers scored
                  </div>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      </section>

      <section className="space-y-3">
        <SectionHeading>Single-ticker analyses</SectionHeading>
        <div className="rounded-xl bg-[#1a1a2e] border border-white/5 p-4">
          <RecentRunsTable limit={ANALYSIS_HISTORY_LIMIT} />
        </div>
      </section>
    </div>
  );
}
