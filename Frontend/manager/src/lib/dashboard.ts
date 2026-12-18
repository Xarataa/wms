"use client";

/**
 * The dashboard query, defined once.
 *
 * Two screens read it: `AppShell` for the sidebar badges, and the catalogue for
 * its tab counts. They must share a query key or the same numbers would be
 * fetched twice and disagree between the sidebar and the tab three lines away.
 *
 * **Only one observer polls.** A second `useQuery` with its own interval on the
 * same key doubles the traffic on an endpoint already fetched every ten
 * seconds; a follower passes `poll: false` and simply reads what the shell
 * keeps fresh. It still needs the `queryFn` — a query without one is an error
 * even when it never fetches, which is exactly what this replaced.
 */

import { useQuery } from "@tanstack/react-query";
import { request } from "@wms/shared/api";
import type { Dashboard } from "@wms/shared/types";
import { usePollInterval } from "@wms/shared/ui";

export const DASHBOARD_KEY = ["manager", "dashboard"] as const;

export interface DashboardOptions {
  /** False for somebody who is not signed in: `/me` has not answered yet. */
  readonly enabled?: boolean;
  /** False for a follower that reads the cache the shell is already filling. */
  readonly poll?: boolean;
}

export function useDashboard({ enabled = true, poll = true }: DashboardOptions = {}) {
  const polled = usePollInterval(10_000);

  return useQuery({
    queryKey: DASHBOARD_KEY,
    queryFn: ({ signal }) => request<Dashboard>("/api/manager/dashboard", { signal }),
    enabled,
    refetchInterval: poll ? polled : false,
  });
}

/**
 * The four counts the navigation badges, keyed by the name `NAV` uses.
 *
 * Here rather than in `AppShell` because the two index pages badge the same
 * numbers beside the same destinations, and a count that disagreed with the
 * sidebar three inches to its left would be worse than no count at all. The
 * mapping from the dashboard's shape to a badge name is the part worth having
 * once: `flawedAwaitingWriteOff` is not called `flawed` anywhere but here.
 *
 * Undefined data reads as zero, which is what the sidebar has always done —
 * a badge that is absent while the first poll is in flight is correct, and a
 * skeleton on a number that is usually zero would be a flicker on every load.
 */
export function navBadges(data: Dashboard | undefined): Record<string, number> {
  return {
    openNotFound: data?.issues.openNotFound ?? 0,
    openInsufficient: data?.issues.openInsufficient ?? 0,
    flawed: data?.attention.flawedAwaitingWriteOff ?? 0,
    unreviewed: data?.attention.articlesUnreviewed ?? 0,
  };
}
