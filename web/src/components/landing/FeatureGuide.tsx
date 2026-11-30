"use client";

/**
 * "Start here" — walks a new visitor through the three features that carry
 * the most value, in the order they build on each other: read one ticker,
 * scan the whole market, then check the track record. Links resolve to live
 * targets (the featured ticker, the seeded default universe).
 */
import Link from "next/link";
import { useMemo } from "react";
import { pickFeatured } from "@/lib/landing";
import { useLandingData } from "./LandingData";
import { useDefaultUniverse } from "./useDefaultUniverse";

const FALLBACK_TICKER = "SPY";
const DEEP_DIVE_PERIOD = "3mo";

interface Step {
  title: string;
  body: string;
  bullets: string[];
  cta: string;
  href: string;
  accent: string;
}

interface Tool {
  icon: string;
  title: string;
  body: string;
  href: string;
}

const TOOLS: Tool[] = [
  {
    icon: "🗂",
    title: "Build your own universe",
    body: "Save a basket of names, scan it, diff one run against the next.",
    href: "/universe/",
  },
  {
    icon: "⭐",
    title: "Watchlist",
    body: "Star tickers from any deep dive and track their latest signal.",
    href: "#activity",
  },
  {
    icon: "⚙",
    title: "Your data",
    body: "Everything stays on this device — export or wipe it any time.",
    href: "/settings",
  },
];

function StepCard({ step, index }: { step: Step; index: number }) {
  return (
    <li className="group relative flex flex-col rounded-2xl border border-white/[0.06] bg-card/80 p-5 shadow-lg shadow-black/20 transition hover:-translate-y-0.5 hover:border-white/15">
      <div
        className={`mb-4 inline-flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br ${step.accent} text-sm font-bold text-white shadow-md`}
      >
        {index + 1}
      </div>
      <h3 className="text-base font-semibold text-white">{step.title}</h3>
      <p className="mt-1 text-sm text-gray-400">{step.body}</p>
      <ul className="mt-3 space-y-1.5 text-xs text-gray-400">
        {step.bullets.map((b) => (
          <li key={b} className="flex gap-2">
            <span className="text-emerald-400">✓</span>
            {b}
          </li>
        ))}
      </ul>
      <Link
        href={step.href}
        className="mt-5 inline-flex items-center gap-1 text-sm font-semibold text-indigo-300 transition-colors group-hover:text-indigo-200"
      >
        {step.cta}
        <span className="transition-transform group-hover:translate-x-0.5">→</span>
      </Link>
    </li>
  );
}

export function FeatureGuide() {
  const { signals } = useLandingData();
  const { universe, href: universeHref } = useDefaultUniverse();
  const featuredTicker = useMemo(
    () => (signals ? pickFeatured(signals)?.ticker : null) ?? FALLBACK_TICKER,
    [signals],
  );
  const universeSize = universe?.tickers.length;

  const steps: Step[] = [
    {
      title: "Analyse any ticker",
      body: "One symbol, read across every timeframe with the reasoning laid out.",
      bullets: [
        "8-timeframe signal matrix",
        "AI evidence and counter-evidence",
        "Freshness and data-quality badges",
      ],
      cta: `Deep dive ${featuredTicker}`,
      href: `/signal/?symbol=${featuredTicker}&period=${DEEP_DIVE_PERIOD}`,
      accent: "from-emerald-500 to-teal-500",
    },
    {
      title: "Scan the whole market",
      body: `Run the full ${universeSize ? `${universeSize}-ticker ` : ""}universe in one pass and see where the edge is.`,
      bullets: [
        "Heatmap grouped by direction",
        "Filter by confidence and freshness",
        "Drift view: what changed since last run",
      ],
      cta: "Open All Symbols",
      href: universeHref,
      accent: "from-sky-500 to-indigo-500",
    },
    {
      title: "Backtest & review",
      body: "Check whether the signals actually worked before trusting the next one.",
      bullets: [
        "Hit rates with 95% Wilson intervals",
        "Per-universe backtests, cached",
        "Every scan and backtest in one history",
      ],
      cta: "Open run history",
      href: "/admin",
      accent: "from-violet-500 to-fuchsia-500",
    },
  ];

  return (
    <section data-testid="landing-feature-guide" className="space-y-5">
      <div className="space-y-1 text-center">
        <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-indigo-300/80">
          Start here
        </p>
        <h2 className="text-2xl font-bold tracking-tight text-white">
          Three steps from idea to conviction
        </h2>
      </div>

      <ol className="grid gap-4 md:grid-cols-3">
        {steps.map((step, i) => (
          <StepCard key={step.title} step={step} index={i} />
        ))}
      </ol>

      <ul className="grid gap-3 sm:grid-cols-3">
        {TOOLS.map((tool) => (
          <li key={tool.title}>
            <Link
              href={tool.href}
              className="flex h-full items-start gap-3 rounded-xl border border-white/[0.05] bg-white/[0.02] p-3 transition hover:border-white/15 hover:bg-white/[0.04]"
            >
              <span className="text-lg leading-none" aria-hidden>
                {tool.icon}
              </span>
              <span>
                <span className="block text-sm font-semibold text-gray-200">{tool.title}</span>
                <span className="block text-xs text-gray-500">{tool.body}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
