"use client";

/**
 * Who is signed in. Doc 05 §4.
 *
 * The session is **read from `GET /me`**, never assembled from what the login
 * response happened to return. One source, polled, so a manager deactivated
 * mid-shift (BR-86) or signed out by their own second device (BR-54) finds out
 * within a few seconds rather than on their next click.
 *
 * `ACCOUNT_DEACTIVATED` and `NOT_AUTHENTICATED` are not errors to display here.
 * They are the answer: this person is not signed in any more. `api/errors.ts`
 * already says both redirect to `/login`, and this is what acts on it.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, getMe, logout as logoutRequest } from "@wms/shared/api";
import type { MeResponse } from "@wms/shared/types";
import { usePollInterval } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useMemo } from "react";

export const ME_QUERY_KEY = ["me"] as const;

/** Doc 05 §3.1: the manager's screens poll every three seconds. */
export const POLL_INTERVAL_MS = 3_000;

interface SessionValue {
  readonly me: MeResponse | null;
  /** True until the first answer, so a screen does not flash "signed out". */
  readonly loading: boolean;
  /** The person is definitely not signed in. */
  readonly signedOut: boolean;
  readonly signOut: () => Promise<void>;
}

const SessionContext = createContext<SessionValue | null>(null);

/** The two codes that mean "not signed in" rather than "something went wrong". */
function isSignedOut(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.code === "NOT_AUTHENTICATED" || error.code === "ACCOUNT_DEACTIVATED")
  );
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const polled = usePollInterval(POLL_INTERVAL_MS);
  const queryClient = useQueryClient();
  const router = useRouter();

  const query = useQuery({
    queryKey: ME_QUERY_KEY,
    queryFn: ({ signal }) => getMe(signal),
    // Stop once the answer is "not signed in". Without the guard this polls the
    // login screen every three seconds forever, filling the server log with
    // 401s — and, worse, guarantees a poll in flight at the moment somebody
    // submits the sign-in form. Django deletes the old session as part of BR-54
    // and the concurrent request then finds its session gone mid-flight, which
    // surfaces as `SessionInterrupted` and a failed sign-in that looks like a
    // network fault.
    // Doc 05 §5's back-off applies here too: `/me` is the most frequent
    // request in the building, and it is the one worth quietening first.
    refetchInterval: (query) => (isSignedOut(query.state.error) ? false : polled),
    // Being signed out is an answer, not a failure.
    retry: (failureCount, error) => !isSignedOut(error) && failureCount < 3,
  });

  const signOut = useCallback(async () => {
    try {
      await logoutRequest();
    } finally {
      // Clear regardless. If the request failed because the session was already
      // gone, keeping a cached `/me` would leave the app looking signed in
      // while every other request returned 401.
      queryClient.clear();
      router.replace("/login");
    }
  }, [queryClient, router]);

  const value = useMemo<SessionValue>(
    () => ({
      me: query.data ?? null,
      loading: query.isPending,
      signedOut: isSignedOut(query.error),
      signOut,
    }),
    [query.data, query.isPending, query.error, signOut],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>.");
  return value;
}
