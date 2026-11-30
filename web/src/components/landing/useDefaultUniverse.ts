"use client";

import { useLiveQuery } from "dexie-react-hooks";
import { listUniverses } from "@/lib/universe";
import type { Universe } from "@/lib/db";

const UNIVERSE_INDEX_HREF = "/universe/";

/**
 * The auto-seeded "All Symbols" universe and a link straight into it.
 * Falls back to the universe index until DefaultUniverseSeed has run.
 */
export function useDefaultUniverse(): { universe: Universe | null; href: string } {
  const universes = useLiveQuery(() => listUniverses(), [], null);
  const universe = universes?.find((u) => u.isDefault) ?? null;
  const href = universe?.id != null ? `/universe/?id=${universe.id}` : UNIVERSE_INDEX_HREF;
  return { universe, href };
}
