"use client";

/**
 * `/issues` on its own is not a screen. Doc 05 §3.5 specifies two pages, so the
 * sidebar links to each directly and this exists only to catch a typed URL or a
 * stale bookmark.
 *
 * Both queues carry a live count here, which matters more on this page than on
 * the catalogue's: doc 05 §3.2 keeps the two queues separate precisely because
 * a combined number would not tell a manager which one to open, and two links
 * with no numbers at all told them even less.
 */

import { HubIndex } from "@/components/HubIndex";
import { AppShell } from "@/components/AppShell";

export default function IssuesIndexPage() {
  return (
    <AppShell>
      <HubIndex prefix="/issues/" titleKey="nav.issues" />
    </AppShell>
  );
}
