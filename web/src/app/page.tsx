import Link from "next/link";
import { TickerSearch } from "@/components/TickerSearch";
import { Greeting } from "@/components/Greeting";
import { RecentRunsTable } from "@/components/RecentRunsTable";
import { WatchlistPanel } from "@/components/WatchlistPanel";
import { LandingDataProvider } from "@/components/landing/LandingData";
import { Hero } from "@/components/landing/Hero";
import { ExampleChips } from "@/components/landing/ExampleChips";
import { FeatureGuide } from "@/components/landing/FeatureGuide";
import { TopSignals } from "@/components/landing/TopSignals";
import { HeatmapPreview } from "@/components/landing/HeatmapPreview";
import { PipelineFunnel } from "@/components/landing/PipelineFunnel";
import { TrackRecord } from "@/components/landing/TrackRecord";
import { FeaturedDeepDive } from "@/components/landing/FeaturedDeepDive";
import { UniverseCta } from "@/components/landing/UniverseCta";
import { LandingFooter } from "@/components/landing/Footer";

/**
 * Ordered by impact: pitch + search, a guided "start here" path, then live
 * proof (signals → deep dive → breadth → track record), the how-it-works
 * funnel, a closing CTA, and finally the visitor's own device-local activity.
 */
export default function HomePage() {
  return (
    <LandingDataProvider>
      <div className="space-y-16">
        <div className="relative">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-0 -top-8 -z-10 mx-auto h-72 max-w-3xl rounded-full bg-gradient-to-r from-emerald-500/10 via-indigo-500/15 to-violet-500/10 blur-3xl"
          />
          <div className="flex flex-col items-center justify-center gap-6 pt-6">
            <Hero />
            <div className="w-full max-w-xl space-y-3">
              <TickerSearch />
              <ExampleChips />
            </div>
            <Greeting />
          </div>
        </div>

        <FeatureGuide />

        <div className="space-y-12">
          <TopSignals />
          <FeaturedDeepDive />
          <div className="grid gap-12 lg:grid-cols-2 lg:gap-6">
            <HeatmapPreview />
            <TrackRecord />
          </div>
          <PipelineFunnel />
        </div>

        <UniverseCta />

        {/* Personal, device-local state sits below the shared showcase. */}
        <div
          id="activity"
          data-testid="landing-activity"
          className="grid scroll-mt-24 gap-8 md:grid-cols-3"
        >
          <section className="space-y-3 md:col-span-2">
            <div className="flex items-baseline justify-between">
              <h2 className="text-lg font-bold tracking-tight text-white">Recent Runs</h2>
              <Link
                href="/admin"
                data-testid="landing-history-link"
                className="text-xs font-medium text-indigo-300 hover:text-indigo-200"
              >
                Full run history →
              </Link>
            </div>
            <div className="rounded-2xl border border-white/[0.06] bg-card/80 p-4">
              <RecentRunsTable />
            </div>
          </section>

          <section className="space-y-3">
            <h2 className="text-lg font-bold tracking-tight text-white">Watchlist</h2>
            <div className="rounded-2xl border border-white/[0.06] bg-card/80 p-4">
              <WatchlistPanel />
            </div>
          </section>
        </div>

        <LandingFooter />
      </div>
    </LandingDataProvider>
  );
}
