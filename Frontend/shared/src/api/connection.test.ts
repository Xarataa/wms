/**
 * Doc 05 §5 and doc 02 §9.1: what the app does when the server is unreachable.
 *
 * These are worth testing rather than eyeballing because the whole feature is
 * about a state nobody can easily produce on purpose — you cannot unplug a
 * warehouse's Wi-Fi to check a banner — and every branch of it is a decision
 * about what a picker is told while holding a bottle.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  BACKOFF_FIRST_MS,
  BACKOFF_THEN_MS,
  connectionSnapshot,
  GIVE_UP_AFTER_MS,
  pollIntervalFor,
  reportGivenUp,
  reportReachable,
  reportStillUnreachable,
  reportUnreachable,
  resetConnection,
  subscribeToConnection,
} from "./connection";

beforeEach(() => {
  resetConnection();
  vi.useRealTimers();
});

describe("what counts as offline", () => {
  it("starts optimistic, so no banner flashes before the first request", () => {
    expect(connectionSnapshot().online).toBe(true);
  });

  it("goes offline when nothing answers", () => {
    reportUnreachable();

    expect(connectionSnapshot().online).toBe(false);
    expect(connectionSnapshot().failingSince).not.toBeNull();
  });

  it("comes back the moment anything answers", () => {
    reportUnreachable();
    reportReachable();

    expect(connectionSnapshot().online).toBe(true);
    expect(connectionSnapshot().attempts).toBe(0);
  });

  it("keeps the original timestamp while it stays down", () => {
    // The 30-second clock runs from when the trouble started. Restarting it on
    // every failed retry would mean the manual retry button never appears.
    reportUnreachable();
    const started = connectionSnapshot().failingSince;

    reportStillUnreachable();
    reportStillUnreachable();

    expect(connectionSnapshot().failingSince).toBe(started);
    expect(connectionSnapshot().attempts).toBe(2);
  });

  it("ignores a retry report when it is already back", () => {
    reportStillUnreachable();

    expect(connectionSnapshot().online).toBe(true);
  });
});

describe("giving up, and offering a button instead", () => {
  it("keeps promising to retry until the 30 seconds are up", () => {
    vi.useFakeTimers();
    reportUnreachable();

    vi.advanceTimersByTime(GIVE_UP_AFTER_MS - 1_000);
    reportStillUnreachable();

    expect(connectionSnapshot().givenUp).toBe(false);
  });

  it("gives up once they are", () => {
    vi.useFakeTimers();
    reportUnreachable();

    vi.advanceTimersByTime(GIVE_UP_AFTER_MS);
    reportStillUnreachable();

    expect(connectionSnapshot().givenUp).toBe(true);
  });

  it("gives up on its own clock, not the probe ladder's", () => {
    // The probe waits 2 s, then 5, then 10, then 30 — so the fourth failure
    // lands near 47 seconds. A rule written as "after 30 seconds" would have
    // quietly meant "after about 47", so the banner runs its own timer and
    // this is the signal it sends.
    reportUnreachable();

    reportGivenUp();

    expect(connectionSnapshot().givenUp).toBe(true);
  });

  it("will not give up on a connection that is fine", () => {
    reportGivenUp();

    expect(connectionSnapshot().givenUp).toBe(false);
  });

  it("stops giving up as soon as the server answers", () => {
    vi.useFakeTimers();
    reportUnreachable();
    vi.advanceTimersByTime(GIVE_UP_AFTER_MS);
    reportStillUnreachable();

    reportReachable();

    expect(connectionSnapshot().givenUp).toBe(false);
  });
});

describe("the polling back-off", () => {
  it("leaves a healthy connection alone", () => {
    expect(pollIntervalFor(3_000, connectionSnapshot())).toBe(3_000);
  });

  it("slows to ten seconds while the server is unreachable", () => {
    reportUnreachable();

    expect(pollIntervalFor(3_000, connectionSnapshot())).toBe(BACKOFF_FIRST_MS);
  });

  it("slows again once it has been down long enough", () => {
    vi.useFakeTimers();
    reportUnreachable();
    vi.advanceTimersByTime(GIVE_UP_AFTER_MS);
    reportStillUnreachable();

    expect(pollIntervalFor(3_000, connectionSnapshot())).toBe(BACKOFF_THEN_MS);
  });

  it("resumes the normal interval on the first success", () => {
    reportUnreachable();
    reportReachable();

    expect(pollIntervalFor(3_000, connectionSnapshot())).toBe(3_000);
  });

  it("is pure — two reads of one state agree", () => {
    // It used to compare `Date.now()` during render, which React's own lint
    // rule refuses: two renders of the same state could disagree about whether
    // to poll at ten seconds or thirty.
    reportUnreachable();
    const state = connectionSnapshot();

    expect(pollIntervalFor(3_000, state)).toBe(pollIntervalFor(3_000, state));
  });
});

describe("telling the screens", () => {
  it("notifies subscribers when the state changes", () => {
    const seen = vi.fn();
    const unsubscribe = subscribeToConnection(seen);

    reportUnreachable();
    reportReachable();

    expect(seen).toHaveBeenCalledTimes(2);
    unsubscribe();
  });

  it("says nothing when the state has not changed", () => {
    // Every request reports in, and most of them say the same thing as the
    // last one. Emitting on each would re-render every screen three times a
    // second for no reason.
    const seen = vi.fn();
    const unsubscribe = subscribeToConnection(seen);

    reportReachable();
    reportReachable();

    expect(seen).not.toHaveBeenCalled();
    unsubscribe();
  });

  it("stops notifying after unsubscribe", () => {
    const seen = vi.fn();
    subscribeToConnection(seen)();

    reportUnreachable();

    expect(seen).not.toHaveBeenCalled();
  });
});
