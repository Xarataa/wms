/**
 * The credential the picker's phone holds. Doc 06 §8, BR-54.
 *
 * The manager app authenticates with Django's session cookie and never touches
 * any of this. The picker app signs in asking for a device token instead,
 * because it ships as a downloadable app: wrapped in Capacitor it runs from
 * `capacitor://localhost`, so every API call is cross-origin and the session
 * cookie stops being reliable. Deciding that after the sign-in screen was
 * written would mean writing it twice.
 *
 * **Token authentication is opt-in per app, and that is not tidiness.** In
 * production Caddy serves both apps from one origin — the picker at `/`, the
 * manager at `/manager/` — so they share one `localStorage`. If this module
 * simply read the stored token, a browser that had once signed a picker in
 * would send that picker's token on every manager request too. The server
 * checks the token before the session cookie, so the manager would silently be
 * answered as the picker. The manager app never calls `enableDeviceTokenAuth`,
 * so `authorizationHeader()` returns null there no matter what is in storage.
 *
 * The token is kept in `localStorage` rather than in memory because a picker
 * who reloads mid-shift, or whose phone drops the tab out of memory in an
 * aisle, must not be sent back to a sign-in screen. That is the same trade the
 * session cookie makes; what it costs is that a script running on this origin
 * could read it, which is why nothing in either app ever renders untrusted HTML.
 */

/** Namespaced, because the manager app shares this origin in production. */
const STORAGE_KEY = "wms.picker.deviceToken";

let enabled = false;
let cached: string | null = null;

/**
 * Storage that cannot throw.
 *
 * `localStorage` is absent during the static export, where every page is
 * rendered in Node at build time. It also throws rather than returning null in
 * a browser where site data is blocked. Neither should take the app down: a
 * picker whose phone refuses storage should still be able to sign in and work,
 * they will just be asked again after a reload.
 */
function store(): Storage | null {
  try {
    if (typeof window === "undefined") return null;
    return window.localStorage;
  } catch {
    return null;
  }
}

/**
 * Turn on token authentication for this app and restore any stored token.
 *
 * Called once by the picker app as it starts. Safe to call again — it re-reads
 * storage rather than assuming the cache is still right.
 */
export function enableDeviceTokenAuth(): void {
  enabled = true;
  try {
    cached = store()?.getItem(STORAGE_KEY) ?? null;
  } catch {
    cached = null;
  }
}

/** The token this device holds, or null. Null in any app that has not opted in. */
export function getDeviceToken(): string | null {
  return enabled ? cached : null;
}

/**
 * Record the token from a sign-in, or clear it on sign-out.
 *
 * Kept in memory as well as in storage so a request made in the same tick as
 * the sign-in already carries it — waiting on a storage round trip is how the
 * first request after signing in goes out anonymous and looks like a failed
 * sign-in.
 */
export function setDeviceToken(token: string | null): void {
  cached = token;
  const storage = store();
  if (!storage) return;
  try {
    if (token) storage.setItem(STORAGE_KEY, token);
    else storage.removeItem(STORAGE_KEY);
  } catch {
    // Storage refused. The token still works for this session, in memory.
  }
}

/**
 * What `client.ts` puts in the `Authorization` header, or null for none.
 *
 * `Bearer`, matching `apps/accounts/authentication.py`. The two spellings have
 * to agree exactly; a mismatch is read by the server as no credential at all
 * and surfaces as being signed out rather than as a bug.
 */
export function authorizationHeader(): string | null {
  const token = getDeviceToken();
  return token ? `Bearer ${token}` : null;
}
