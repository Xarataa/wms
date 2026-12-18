"use client";

/**
 * `/catalog` on its own is not a screen. Doc 05 §3.2's map listed two — the
 * products and the barcode import — and the sidebar links to each directly.
 * This exists only to catch a typed URL or a stale bookmark, the same way
 * `/issues` does.
 *
 * That it is a fallback is the reason it was two underlined links for a long
 * time, and not a reason to leave it there: somebody who lands here has already
 * lost their way once, and the unreviewed count is the one thing that tells
 * them which of the two doors to open. `HubIndex` builds it from `NAV`.
 */

import { HubIndex } from "@/components/HubIndex";
import { AppShell } from "@/components/AppShell";

export default function CatalogIndexPage() {
  return (
    <AppShell>
      <HubIndex prefix="/catalog/" titleKey="nav.catalog" />
    </AppShell>
  );
}
