"use client";

/**
 * "ქსელი არ არის — ვცდილობთ". Doc 05 §5, doc 02 §9.1.
 *
 * The one thing on screen when the server cannot be reached, and it does three
 * jobs that were all missing:
 *
 * 1. **It says so.** D-3 makes the network a hard requirement — only the server
 *    can enforce one-picker-per-position — so there is no offline mode to fall
 *    back into, and the honest answer is to tell the picker. Without it the app
 *    looks broken rather than disconnected, which is a support call either way
 *    but only one of them is fixable by walking ten metres.
 * 2. **It marks what is on screen as stale.** Cached lists stay readable, which
 *    is right — a picker mid-aisle still needs to see the item name — but a
 *    list that stopped updating and does not say so is worse than no list.
 * 3. **It actually retries**, which is what "ვცდილობთ" promises. A banner that
 *    claims to be trying while nothing is in flight is a lie, and the login
 *    screen is where it would have shown: no polling happens there, so without
 *    a probe of its own the banner would never clear and the sign-in button
 *    would stay disabled for ever.
 *
 * After 30 seconds doc 05 §5 stops promising and offers a button instead. The
 * probe carries on regardless — the button is for the person who does not want
 * to wait for the next one.
 */

import {
  connectionServerSnapshot,
  connectionSnapshot,
  GIVE_UP_AFTER_MS,
  pollIntervalFor,
  reportGivenUp,
  reportReachable,
  reportStillUnreachable,
  subscribeToConnection,
} from "../api/connection";
import { API_BASE_URL } from "../api/client";
import { useT } from "../i18n/provider";
import { useEffect, useState, useSyncExternalStore } from "react";

/** Doc 05 §5's ladder, in the one place that climbs it. */
const PROBE_DELAYS_MS = [2_000, 5_000, 10_000, 30_000];

export function useConnection() {
  return useSyncExternalStore(
    subscribeToConnection,
    connectionSnapshot,
    connectionServerSnapshot,
  );
}

/** True when an action that needs the server should be refused up front. */
export function useIsOffline(): boolean {
  return !useConnection().online;
}

/**
 * How often to poll, backed off when the server is unreachable. Doc 05 §5.
 *
 * Written once and used by every polled screen: ten of them re-requesting
 * every three seconds through a dead connection is ten timeouts a second
 * competing with the claim a picker is trying to make the moment it comes back.
 */
export function usePollInterval(base: number): number {
  const connection = useConnection();
  return pollIntervalFor(base, connection);
}

export function OfflineBanner() {
  const t = useT();
  const connection = useConnection();
  /** Bumped by the manual retry, to jump the queue rather than wait it out. */
  const [nudge, setNudge] = useState(0);
  const [probing, setProbing] = useState(false);

  const offline = !connection.online;
  // The count of failed probes lives in the store, not here. A second copy in
  // component state meant resetting it inside an effect on recovery, which is
  // a cascading render — and the store already resets it, because coming back
  // replaces the whole state.
  const attempt = connection.attempts;

  // Doc 05 §5's thirty seconds, on their own clock. Tying this to the probe
  // ladder made it land at about forty-seven, which is not what the rule says.
  useEffect(() => {
    if (!offline || connection.failingSince === null) return;

    const remaining = GIVE_UP_AFTER_MS - (Date.now() - connection.failingSince);
    if (remaining <= 0) {
      reportGivenUp();
      return;
    }

    const timer = setTimeout(reportGivenUp, remaining);
    return () => clearTimeout(timer);
  }, [offline, connection.failingSince]);

  useEffect(() => {
    if (!offline) return;

    let cancelled = false;
    const delay = PROBE_DELAYS_MS[Math.min(attempt, PROBE_DELAYS_MS.length - 1)] ?? 30_000;

    const timer = setTimeout(() => {
      if (cancelled) return;
      setProbing(true);
      // `/health` rather than any real endpoint: it needs no session, so this
      // works on the sign-in screen, and it answers a fixed small body so a
      // probe every few seconds costs nothing. `no-store` because the whole
      // question is whether the network is there, and a cached "yes" would
      // answer it wrongly.
      fetch(`${API_BASE_URL}/api/health`, { cache: "no-store" })
        .then(() => {
          if (!cancelled) reportReachable();
        })
        .catch(() => {
          // Still down. Not `reportUnreachable` — that would reset the clock
          // and the banner would promise "we are trying" for ever instead of
          // offering the button. This keeps the clock and moves the ladder on.
          reportStillUnreachable();
        })
        .finally(() => {
          if (!cancelled) setProbing(false);
        });
    }, delay);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [offline, attempt, nudge]);

  if (!offline) return null;

  return (
    <div
      // `alert` rather than `status`: it interrupts, because every action on
      // the screen behind it has just stopped working.
      role="alert"
      className="sticky top-0 z-40 border-b border-attention-500 bg-attention-100 px-4 py-2 text-attention-900"
    >
      <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <p className="text-heading font-semibold">{t("network.offline")}</p>

        {/* Doc 05 §5: cached lists stay readable and are marked stale. One
            marker here rather than a label on every list — five little grey
            notes on a phone say less than one line at the top, and the state
            is app-wide rather than per-list. */}
        <p className="text-label">{t("network.stale")}</p>

        {connection.givenUp ? (
          <button
            type="button"
            onClick={() => setNudge((n) => n + 1)}
            disabled={probing}
            // `--control-h` rather than the 44 px this used to fix: on a phone the
            // retry is 56 px like everything else, and on a desk it is 36 px like
            // everything else, without this line knowing which it is in.
            className={[
              "min-h-[var(--control-h)] rounded-[var(--radius-control)] px-4",
              "bg-attention-900 text-label font-semibold text-white disabled:opacity-60",
            ].join(" ")}
          >
            {t("common.retry")}
          </button>
        ) : null}
      </div>
    </div>
  );
}
