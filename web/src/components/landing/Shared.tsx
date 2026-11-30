import Link from "next/link";
import type { ReactNode } from "react";

/** Common frame for a showcase section: heading, testid hook, card body. */
export function Section({
  testId,
  id,
  eyebrow,
  title,
  description,
  aside,
  children,
}: {
  testId: string;
  /** Anchor target for in-page links (e.g. the hero's CTAs). */
  id?: string;
  eyebrow?: string;
  title: string;
  /** One line on why this section is worth the reader's attention. */
  description?: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section data-testid={testId} id={id} className="scroll-mt-24 space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
        <div className="space-y-1">
          {eyebrow && (
            <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-indigo-300/80">
              {eyebrow}
            </p>
          )}
          <h2 className="text-lg font-bold tracking-tight text-white sm:text-xl">{title}</h2>
          {description && <p className="max-w-2xl text-sm text-gray-400">{description}</p>}
        </div>
        {aside}
      </div>
      <div className="rounded-2xl border border-white/[0.06] bg-card/80 p-4 shadow-lg shadow-black/20 ring-1 ring-inset ring-white/[0.02] sm:p-5">
        {children}
      </div>
    </section>
  );
}

/** Small right-aligned "go deeper" link used in a Section's aside slot. */
export function SectionLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="text-xs font-medium text-indigo-300 transition-colors hover:text-indigo-200"
    >
      {children}
    </Link>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="text-gray-600 text-sm">{children}</p>;
}

export function SkeletonBlock({ height = "h-24" }: { height?: string }) {
  return <div className={`${height} animate-pulse rounded-lg bg-white/5`} />;
}
