"use client";

/**
 * Issues where the picker could not find the item at all. Doc 05 §3.5.
 *
 * Its own page rather than a filter on a shared one, because the business asked
 * for them separate — and they read differently. Nothing here has quantities:
 * the shelf was empty.
 */

import { IssueQueue } from "@/components/IssueQueue";

export default function NotFoundIssuesPage() {
  return <IssueQueue type="not_found" titleKey="issues.notFound" />;
}
