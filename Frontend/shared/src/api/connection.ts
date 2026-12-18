/**
 * Whether the server is reachable. Doc 05 §5, doc 02 §9.1.
 *
 * **D-3: claiming and scanning require the network.** Only the server can
 * enforce one-picker-per-position, so there is no offline picking to fall back
 * on — which makes saying so out loud the whole job. A warehouse phone loses
 * Wi-Fi behind a rack of drums several times a shift, and until this existed
 * the app answered that by doing nothing visible: buttons that appeared to
 * work, a list that quietly stopped updating, and no way for a picker to tell
 * a dead app from a slow one.
 *
 * **The state is derived from real requests, never from `navigator.onLine`
 * alone.** That flag reports whether the device has *a* network, not whether
 * this server is reachable: it is `true` on warehouse Wi-Fi that has dropped
 * its uplink, and on a captive portal. It is trusted in one direction only —
 * `false` genuinely means no network — and otherwise the evidence is whether
 * requests are arriving.
 *
 * Every request in the app goes through `request()` in `client.ts`, which is
 * the single choke point that reports here. One success anywhere clears the
 * state, so recovery is noticed within one poll rather than needing its own
 * detection.
 */

export const BACKOFF_FIRST_MS = 10_000;
export const BACKOFF_THEN_MS = 30_000;

/** After this long, doc 05 §5 stops saying "retrying" and offers a button. */
export const GIVE_UP_AFTER_MS = 30_000;

/** How the app is currently getting on with the server. */
export interface ConnectionState {
  /** False once a request has failed with nothing answering, until one succeeds. */
  readonly online: boolean;
  /**
   * When the trouble started, as a timestamp. Doc 05 §5 changes what the
   * screen says after 30 seconds — "we are retrying" becomes an error with a
   * manual retry — and this is what that is measured from.
   */
  readonly failingSince: number | null;
  /**
   * Failed probes so far. Not shown to anybody — it exists so the snapshot
   * changes identity on each attempt, which is what re-renders the screens
   * reading `pollIntervalFor` and lets the 10 s step become the 30 s one.
   * Without it the ladder would be written down and never climbed.
   */
  readonly attempts: number;
  /**
   * Down long enough that doc 05 §5 stops promising and offers a button.
   *
   * Decided here, when a probe comes back, rather than by comparing `Date.now()`
   * on every render. A clock read during render is impure — two renders of the
   * same state can disagree — and React's own lint rule refuses it. This is the
   * same answer computed once, in an event, where reading a clock is honest.
   */
  readonly givenUp: boolean;
}

const ONLINE: ConnectionState = {
  online: true,
  failingSince: null,
  attempts: 0,
  givenUp: false,
};

let state: ConnectionState = ONLINE;

const listeners = new Set<() => void>();

function emit(): void {
  for (const notify of listeners) notify();
}

/**
 * Nothing answered. Called by `request()` for a `NetworkError` and nothing
 * else — an HTTP 500 or a rule violation both mean the server is very much
 * reachable, and dressing them up as "no network" would send a picker looking
 * for a Wi-Fi problem that does not exist.
 */
export function reportUnreachable(): void {
  if (!state.online) return; // Already known; keep the original timestamp.
  state = { online: false, failingSince: Date.now(), attempts: 0, givenUp: false };
  emit();
}

/**
 * A retry went out and nothing came back. Keeps `failingSince` — the 30-second
 * clock in doc 05 §5 runs from when the trouble started, not from the last
 * attempt, or it would reset for ever and the manual retry would never appear.
 */
export function reportStillUnreachable(): void {
  if (state.online) return;
  const failingFor = state.failingSince === null ? 0 : Date.now() - state.failingSince;
  state = {
    ...state,
    attempts: state.attempts + 1,
    givenUp: state.givenUp || failingFor >= GIVE_UP_AFTER_MS,
  };
  emit();
}

/**
 * Thirty seconds of nothing. Doc 05 §5: stop promising and offer a button.
 *
 * Its own signal rather than a side effect of a failed probe, because the two
 * run on different clocks. The probe ladder is 2 s, 5 s, 10 s, 30 s — so the
 * fourth failure lands at about 47 seconds, and a rule written as "after 30
 * seconds" would have quietly meant "after about 47". The banner sets a timer
 * for exactly this.
 */
export function reportGivenUp(): void {
  if (state.online || state.givenUp) return;
  state = { ...state, givenUp: true };
  emit();
}

/** Something answered. Any response at all, including a refusal. */
export function reportReachable(): void {
  if (state.online) return;
  state = ONLINE;
  emit();
}

export function connectionSnapshot(): ConnectionState {
  return state;
}

/**
 * What the static export renders, and what the browser hydrates against.
 *
 * Optimistic on purpose: a banner that flashes "no network" on every page load
 * before the first request has even been made would train people to ignore it.
 */
export function connectionServerSnapshot(): ConnectionState {
  return ONLINE;
}

export function subscribeToConnection(onChange: () => void): () => void {
  listeners.add(onChange);

  // `offline` is worth listening to because it is instant and certain — the
  // device knows it has no network before any request has had time to time
  // out. `online` is not trusted the other way: it means an interface came
  // back, not that this server is reachable, so it only prompts a probe.
  const goOffline = () => reportUnreachable();
  if (typeof window !== "undefined") {
    window.addEventListener("offline", goOffline);
  }

  return () => {
    listeners.delete(onChange);
    if (typeof window !== "undefined") {
      window.removeEventListener("offline", goOffline);
    }
  };
}

/**
 * Reset, for tests. The store is module state on purpose — it describes one
 * browser tab's relationship with one server, and threading it through context
 * would put a provider between every screen and a fact none of them own.
 */
export function resetConnection(): void {
  state = ONLINE;
  emit();
}

/**
 * How long to wait before the next poll. Doc 05 §5.
 *
 * *"Polling fails → back off to 10 s, then 30 s. Show a stale-data marker.
 * Resume the normal interval on the first success."*
 *
 * The back-off is not politeness. Ten screens polling every three seconds
 * through a dead connection is ten timeouts a second competing with the claim
 * a picker is trying to make the moment the network returns.
 */
export function pollIntervalFor(base: number, connection: ConnectionState): number {
  if (connection.online) return base;
  return connection.givenUp ? BACKOFF_THEN_MS : BACKOFF_FIRST_MS;
}
