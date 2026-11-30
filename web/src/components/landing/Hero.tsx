"use client";

import Link from "next/link";
import { TIMEFRAMES } from "@/lib/types";
import { formatEt, aiDegradedShare, AI_DEGRADED_BANNER_SHARE, newestBarTs } from "@/lib/landing";
import { useLandingData } from "./LandingData";
import { useDefaultUniverse } from "./useDefaultUniverse";

const DETECTOR_COUNT = 18;

function StatusPill({ label, healthy }: { label: string; healthy: boolean | null }) {
  const dot =
    healthy == null ? "bg-gray-500" : healthy ? "bg-emerald-400" : "bg-amber-400";
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-xs text-gray-300">
      <span className="relative flex h-2 w-2">
        {healthy && (
          <span className={`absolute inline-flex h-full w-full animate-ping rounded-full ${dot} opacity-60`} />
        )}
        <span className={`relative inline-flex h-2 w-2 rounded-full ${dot}`} />
      </span>
      {label}
    </span>
  );
}

export function Hero() {
  const { loaded, funnel, health, signals } = useLandingData();
  const { universe, href: universeHref } = useDefaultUniverse();

  const runLabel = health
    ? `last run ${formatEt(health.finishedAt ?? health.startedAt) ?? "unknown"}`
    : loaded
      ? "no run data yet"
      : "loading…";
  const okLabel = health ? ` (${health.symbolsOk}/${health.symbolsTotal} ok)` : "";
  const tickers = funnel?.total ?? health?.symbolsTotal;

  const stale = health?.degraded ?? false;
  const llmDegraded =
    signals != null && aiDegradedShare(signals) >= AI_DEGRADED_BANNER_SHARE;
  const barLabel = signals ? formatEt(newestBarTs(signals)) : null;
  const scanCount = universe?.tickers.length ?? tickers;

  return (
    <div data-testid="landing-hero" className="space-y-5 text-center">
      <StatusPill
        healthy={health ? !stale : null}
        label={health ? (stale ? "Latest scan is stale" : "Engine live") : "Checking engine…"}
      />
      <h1 className="mx-auto max-w-3xl text-4xl font-extrabold tracking-tight text-white sm:text-5xl">
        Find the setups worth your time —{" "}
        <span className="bg-gradient-to-r from-emerald-300 via-sky-300 to-indigo-300 bg-clip-text text-transparent">
          with the evidence to back them
        </span>
      </h1>
      <p className="mx-auto max-w-2xl text-base text-gray-400 sm:text-lg">
        {DETECTOR_COUNT} technical detectors vote on every ticker, a gate throws out the weak
        opinions, and an AI writes the evidence — and the counter-evidence — for what survives.
      </p>

      <div className="flex flex-col items-center justify-center gap-3 sm:flex-row">
        <Link
          href={universeHref}
          data-testid="landing-hero-scan-cta"
          className="w-full rounded-xl bg-gradient-to-r from-indigo-500 to-violet-500 px-5 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-500/25 transition hover:from-indigo-400 hover:to-violet-400 sm:w-auto"
        >
          Scan all {scanCount ? scanCount.toLocaleString() : ""} tickers →
        </Link>
        <Link
          href="#top-signals"
          className="w-full rounded-xl border border-white/10 bg-white/[0.03] px-5 py-3 text-sm font-semibold text-gray-200 transition hover:border-white/20 hover:bg-white/[0.06] sm:w-auto"
        >
          See today&apos;s strongest signals
        </Link>
      </div>

      <p data-testid="landing-proof-line" className="text-xs text-gray-500">
        {tickers ? `${tickers} tickers · ` : ""}
        {DETECTOR_COUNT} detectors · {TIMEFRAMES.length} timeframes · {runLabel}
        {okLabel}
        {barLabel ? ` · newest bar ${barLabel}` : ""}
      </p>
      {(stale || llmDegraded) && (
        <p
          data-testid="landing-degraded-banner"
          role="alert"
          className="mx-auto max-w-xl rounded-lg border border-red-600/60 bg-red-600/10 px-3 py-1.5 text-xs text-red-300"
        >
          {stale && "The newest scan is stale or failed — signals below may be out of date. "}
          {llmDegraded && "AI narrative synthesis ran degraded on many signals."}
        </p>
      )}
    </div>
  );
}
