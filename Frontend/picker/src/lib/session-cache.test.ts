/**
 * The one library behaviour `signedOutReason` is built on. Doc 08 §3.7.
 *
 * `session.tsx` tells the login screen whether it owes an explanation by asking
 * whether the cached `/me` is still there *alongside* an auth error: data and
 * an error together means this app was signed in a moment ago and is not now,
 * where an error with no data means somebody has simply opened the app without
 * signing in. A picker in the second case must not be told they were signed out
 * of a session they never had.
 *
 * That reading depends entirely on TanStack keeping the last successful answer
 * when a later fetch fails. It does — but it is a library promise rather than
 * one this codebase makes, the kind that changes quietly in a minor version and
 * takes a designed state with it. Two earlier versions of this logic stored the
 * fact separately, as a ref and then as state, and the React compiler lint
 * refused both: a ref read during render is the stale-value trap, and setting
 * state from an effect is the cascading render doc 06 §11 warns about. Removing
 * the storage was right; leaving the assumption unchecked was not.
 *
 * No React here. The claim is about the cache, so it is tested against the
 * cache — a `QueryClient` on its own, which is also why this runs in the
 * picker's `node` environment without a DOM.
 */

import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

const ME = ["me"] as const;

/** No retries: the point is what one failure leaves behind, not resilience. */
function client() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
}

describe("what the cache keeps when a refetch is refused", () => {
  it("keeps the last good answer beside the error", async () => {
    const queryClient = client();
    let answer: () => Promise<{ user: string }> = async () => ({ user: "gio" });

    await queryClient.fetchQuery({ queryKey: ME, queryFn: () => answer() });

    // BR-54: the same picker signs in on another phone and this token dies.
    answer = async () => {
      throw new Error("NOT_AUTHENTICATED");
    };
    await queryClient
      .fetchQuery({ queryKey: ME, queryFn: () => answer(), staleTime: 0 })
      .catch(() => undefined);

    const state = queryClient.getQueryState(ME);

    expect(state?.error).toBeTruthy();
    // The half the login screen reads. If this ever becomes `undefined`, the
    // banner silently stops appearing and nothing else fails.
    expect(state?.data).toEqual({ user: "gio" });
  });

  it("has no answer to keep when nobody ever signed in", async () => {
    const queryClient = client();

    await queryClient
      .fetchQuery({
        queryKey: ME,
        queryFn: async () => {
          throw new Error("NOT_AUTHENTICATED");
        },
      })
      .catch(() => undefined);

    const state = queryClient.getQueryState(ME);

    expect(state?.error).toBeTruthy();
    // A cold open. This is what stops the login screen explaining a sign-out
    // that never happened.
    expect(state?.data).toBeUndefined();
  });

  it("forgets the session when it is cleared, which is a deliberate sign-out", async () => {
    const queryClient = client();
    await queryClient.fetchQuery({ queryKey: ME, queryFn: async () => ({ user: "gio" }) });

    // `signOut` clears the cache. Pressing the button is its own explanation,
    // and the 401 that follows must not be read as BR-54 taking the session.
    queryClient.clear();

    expect(queryClient.getQueryState(ME)?.data).toBeUndefined();
  });
});
