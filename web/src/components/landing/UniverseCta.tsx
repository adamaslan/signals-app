"use client";

import Link from "next/link";
import { useDefaultUniverse } from "./useDefaultUniverse";

export function UniverseCta() {
  const { universe, href: universeHref } = useDefaultUniverse();
  const size = universe?.tickers.length;

  return (
    <section
      data-testid="landing-universe-cta"
      className="relative overflow-hidden rounded-2xl border border-indigo-400/20 bg-gradient-to-br from-indigo-600/25 via-violet-600/15 to-transparent p-6 sm:p-8"
    >
      <div
        aria-hidden
        className="pointer-events-none absolute -right-16 -top-16 h-56 w-56 rounded-full bg-violet-500/20 blur-3xl"
      />
      <div className="relative flex flex-col gap-5 md:flex-row md:items-center md:justify-between">
        <div className="max-w-xl space-y-2">
          <h2 className="text-2xl font-bold tracking-tight text-white">
            Ready to scan the market?
          </h2>
          <p className="text-sm text-gray-300">
            Run all {size ? `${size} ` : ""}tickers in one pass, backtest the detectors on the
            names you care about, and diff each run against the last. Everything stays on this
            device.
          </p>
        </div>
        <div className="flex shrink-0 flex-col gap-2 sm:flex-row">
          <Link
            href={universeHref}
            className="rounded-xl bg-white px-5 py-3 text-center text-sm font-semibold text-indigo-900 shadow-lg transition hover:bg-indigo-50"
          >
            Scan All Symbols →
          </Link>
          <Link
            href="/admin"
            className="rounded-xl border border-white/20 px-5 py-3 text-center text-sm font-semibold text-white transition hover:bg-white/10"
          >
            Run history
          </Link>
        </div>
      </div>
    </section>
  );
}
