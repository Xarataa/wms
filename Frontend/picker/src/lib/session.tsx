"use client";

/**
 * Who is signed in, whether they are on shift, and what they hold. Doc 05 §4.
 *
 * All three come from **one polled `GET /me`**, never from what a sign-in or a
 * claim happened to return. Doc 05 §4 is emphatic about the third:
 * `me.heldPosition` is the only record of which position this picker holds, and
 * it is never copied into local state. A copy eventually disagrees with a
 * manager's force-release (BR-06), and the app would let a picker go on
 * scanning into a position that is no longer theirs.
 *
 * Polling is also what makes the other two rules visible without a refresh: a
 * picker signed out by their own second phone (BR-54) or deactivated mid-shift
 * (BR-86) finds out within three seconds rather than on their next tap.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  getMe,
  logout as logoutRequest,
  setDeviceToken,
} from "@wms/shared/api";
import type { MeResponse } from "@wms/shared/types";
import { usePollInterval } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo } from "react";

export const ME_QUERY_KEY = ["me"] as const;

/** Doc 04 §6: `/me` is polled every three seconds. It drives the lock banner. */
export const POLL_INTERVAL_MS = 3_000;

export type HeldPosition = NonNullable<MeResponse["heldPosition"]>;

/**
 * Why the app stopped being signed in, when it can tell.
 *
 * Doc 08 §3.7: BR-86 and BR-54 shared one silent redirect, and the login screen
 * said nothing about either. `auth.signedOutElsewhere` had been written and
 * translated and never rendered by anything — the message existed, the screen
 * that shows it did not.
 *
 * `elsewhere` is the honest name for the ambiguous case. The server revokes the
 * token on a second sign-in (BR-54) and an expired session looks identical from
 * here — both arrive as `NOT_AUTHENTICATED` — so the wording says what usually
 * happened without claiming to know. `deactivated` is unambiguous: only BR-86
 * produces it.
 */
export type SignedOutReason = "deactivated" | "elsewhere";

interface SessionValue {
  readonly me: MeResponse | null;
  /** True until the first answer, so a screen does not flash "signed out". */
  readonly loading: boolean;
  /** The person is definitely not signed in. */
  readonly signedOut: boolean;
  /**
   * Why, where the app was signed in a moment ago and now is not.
   *
   * Null on a cold open — somebody who has simply not signed in yet is not
   * owed an explanation, and a banner reading "you were signed out" above an
   * empty form is worse than nothing. Null after a deliberate sign-out too:
   * they pressed the button.
   */
  readonly signedOutReason: SignedOutReason | null;
  /** BR-70: an open shift is the clocked-in state, and it gates everything. */
  readonly clockedIn: boolean;
  /** BR-02. Null when the picker is free. Never mirrored anywhere. */
  readonly heldPosition: HeldPosition | null;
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
    // 401s — and guarantees a request in flight at the moment somebody submits
    // the sign-in form, which is what made a BR-54 bug easy to hit in the
    // manager app.
    // Doc 05 §5's back-off applies here too: `/me` is the most frequent
    // request in the building, and it is the one worth quietening first.
    refetchInterval: (query) => (isSignedOut(query.state.error) ? false : polled),
    // Being signed out is an answer, not a failure.
    retry: (failureCount, error) => !isSignedOut(error) && failureCount < 3,
  });

  const signedOut = isSignedOut(query.error);

  /**
   * Only where there was something to lose, and the cache already knows.
   *
   * On a cold open `/me` answers 401 like every other request, so a naive
   * reading would greet a picker who has simply not signed in yet with a notice
   * about having been signed out of a session they never had.
   *
   * **`query.data` is the record of having had one.** TanStack keeps the last
   * successful answer alongside the error when a refetch fails, so data *and*
   * an auth error together means "this app was signed in a moment ago and is
   * not now" — which is exactly the question. Two earlier attempts held it
   * separately, as a ref and then as state, and the lint refused both for good
   * reasons: a ref read during render is the stale-value trap, and setting
   * state from an effect is the cascading render this codebase has already
   * been caught by. The answer was not to store it more carefully; it was that
   * storing it at all was redundant.
   *
   * A deliberate sign-out clears the cache, so `data` goes with it and no
   * explanation is offered — they pressed the button.
   */
  const signedOutReason: SignedOutReason | null =
    !signedOut || query.data === undefined
      ? null
      : query.error instanceof ApiError && query.error.code === "ACCOUNT_DEACTIVATED"
        ? "deactivated"
        : "elsewhere";

  /**
   * A credential the server no longer accepts is worse than none.
   *
   * The usual reason is BR-54: this picker signed in on another phone, and this
   * one's token was revoked the moment they did. Keeping it in storage would
   * mean the app starts up sending a dead token on every request for ever, and
   * the sign-in screen would be reached through a failure each time rather than
   * cleanly.
   */
  useEffect(() => {
    if (signedOut) setDeviceToken(null);
  }, [signedOut]);

  const signOut = useCallback(async () => {
    try {
      // Clears the device token as well, whatever the server answers.
      await logoutRequest();
    } finally {
      // Clear the cache regardless. If the request failed because the
      // credential was already gone, keeping a cached `/me` would leave the app
      // looking signed in while every other request came back 401.
      //
      // It is also what keeps a deliberate sign-out from explaining itself:
      // `signedOutReason` reads the cached `/me` as the record of having had a
      // session, and this is the line that removes it.
      queryClient.clear();
      router.replace("/login");
    }
  }, [queryClient, router]);

  const value = useMemo<SessionValue>(() => {
    const me = query.data ?? null;
    return {
      me,
      loading: query.isPending,
      signedOut,
      signedOutReason,
      clockedIn: Boolean(me?.shift),
      heldPosition: me?.heldPosition ?? null,
      signOut,
    };
  }, [query.data, query.isPending, signedOut, signedOutReason, signOut]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>.");
  return value;
}
