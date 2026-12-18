/**
 * The one place that talks to Django. Doc 04, doc 05 §1 and §5.
 *
 * **Two kinds of credential, and each app uses exactly one.** The manager app
 * authenticates with Django's session cookie, so every request sends
 * `credentials: "include"` and every unsafe one echoes the CSRF cookie back in
 * `X-CSRFToken` — Django's `CsrfViewMiddleware` rejects it otherwise, and the
 * failure looks like a permissions bug rather than a missing header. The picker
 * app sends a device token in `Authorization` instead, because inside the
 * native build every call is cross-origin and the cookie stops being reliable
 * (`token.ts`, doc 06 §8). A token request is exempt from CSRF, which is why
 * both are set here unconditionally and neither interferes with the other.
 *
 * Three failure shapes come out of here and the UI treats them differently:
 *
 * | Thrown | Means | Doc 05 §5 |
 * |---|---|---|
 * | `ApiError` | The server answered and refused. There is a designed state. | Show it |
 * | `NetworkError` | Nothing answered. | Banner, retry with backoff |
 * | anything else | A bug in this code | Let it surface |
 *
 * A refusal and an unreachable server are never conflated. Retrying a refusal
 * fails identically every time, and retrying forever in front of a picker who
 * broke a rule is worse than saying so once.
 */

import { ApiError, isApiErrorBody } from "./errors";
import { reportReachable, reportUnreachable } from "./connection";
import { authorizationHeader } from "./token";

/**
 * Where Django is.
 *
 * Empty in production: Caddy serves both apps and the API from one origin, so a
 * relative path is correct and there is no CORS at all. Development points at
 * port 8000 and is cross-origin, which is why `config/settings/dev.py` lists
 * the two dev-server ports.
 *
 * Inlined at build time, because a static export has no server to read an
 * environment variable at runtime. A native build (Capacitor) will need this
 * pointed at the real host — see the note in doc 06.
 */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "";

/** Set by Django; `CSRF_COOKIE_HTTPONLY` is false so this is readable. */
const CSRF_COOKIE = "wms_csrf";
const CSRF_HEADER = "X-CSRFToken";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export type HttpMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

/**
 * The server says nothing has changed since the ETag we sent.
 *
 * Its own type, not a `NetworkError`, because the two mean opposite things: one
 * is a failure to reach the server, the other is the server confirming the
 * screen is already correct. `isRetryable` says false — there is nothing to
 * retry.
 */
export class NotModifiedError extends Error {
  constructor() {
    super("Not modified.");
    this.name = "NotModifiedError";
  }
}

/** Nothing answered: the phone left Wi-Fi, the server is down, DNS failed. */
export class NetworkError extends Error {
  readonly cause?: unknown;

  constructor(message: string, cause?: unknown) {
    super(message);
    this.name = "NetworkError";
    this.cause = cause;
  }
}

/**
 * Read a cookie by name.
 *
 * Written out rather than split on `";"` and `"="`: a cookie value may itself
 * contain `=`, and Django's CSRF token does not today but relying on that is
 * how a parser breaks on a value nobody chose.
 */
export function readCookie(name: string, jar: string): string | null {
  for (const part of jar.split(";")) {
    const trimmed = part.trim();
    if (trimmed.startsWith(`${name}=`)) {
      return decodeURIComponent(trimmed.slice(name.length + 1));
    }
  }
  return null;
}

function csrfToken(): string | null {
  // Guarded for the build: a static export prerenders these pages in Node,
  // where `document` does not exist. Nothing fetches during a build, but the
  // module is evaluated.
  if (typeof document === "undefined") return null;
  return readCookie(CSRF_COOKIE, document.cookie);
}

export interface RequestOptions {
  readonly method?: HttpMethod;
  /** Serialised as JSON. Use `form` for a file upload instead. */
  readonly body?: unknown;
  /** Multipart, for the BR-29 photo. Sent as-is; the browser sets the boundary. */
  readonly form?: FormData;
  readonly query?: Record<string, string | number | boolean | undefined | null>;
  readonly signal?: AbortSignal;
  /** Doc 04 §9. Sent on the mutations that need to survive a lost response. */
  readonly idempotencyKey?: string;
}

function buildUrl(path: string, query: RequestOptions["query"]): string {
  const url = `${API_BASE_URL}${path}`;
  if (!query) return url;

  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    // `undefined` and `null` mean "not filtering by this". An empty string is a
    // real value — a cleared search box — and is kept.
    if (value === undefined || value === null) continue;
    params.append(key, String(value));
  }

  const serialised = params.toString();
  return serialised ? `${url}?${serialised}` : url;
}

/**
 * One request. Returns the parsed body, or `null` for a `204`.
 *
 * `T` is supplied by the endpoint wrappers in `endpoints.ts`, which take their
 * shapes from the generated types. Nothing here invents a type.
 */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};

  // Null in the manager app, which never opts in. See `token.ts` for why that
  // is opt-in rather than automatic — the two apps share an origin, and so a
  // `localStorage`, in production.
  const bearer = authorizationHeader();
  if (bearer) headers["Authorization"] = bearer;

  if (!SAFE_METHODS.has(method)) {
    const token = csrfToken();
    // Absent before the first sign-in, which is expected: the login endpoint is
    // `AllowAny` and unauthenticated, so Django does not enforce CSRF on it and
    // sets the cookie in its response.
    if (token) headers[CSRF_HEADER] = token;
  }

  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;

  let body: BodyInit | undefined;
  if (options.form) {
    // No Content-Type: the browser has to set it, because only it knows the
    // multipart boundary. Setting it by hand produces an unparseable request
    // that Django reports as an empty form.
    body = options.form;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body,
      // The session cookie is the authentication. Without this, every request
      // is anonymous and the whole app looks signed out.
      credentials: "include",
      signal: options.signal,
    });
  } catch (cause) {
    // `fetch` rejects only when nothing answered. An HTTP error is a resolved
    // promise, handled below.
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    // Doc 05 §5. An aborted request is not a failure — a screen unmounted, or
    // a search moved on — and reporting it would put the banner up every time
    // somebody navigated.
    reportUnreachable();
    throw new NetworkError("Could not reach the server.", cause);
  }

  // Something answered. A refusal is an answer: a 403 or a rule violation says
  // the server is very much reachable, and only "nothing answered" is what the
  // banner is about.
  reportReachable();

  if (response.status === 204) return null as T;

  // 304 means "nothing changed, keep what you have". It must **not** resolve to
  // `null`: a polled screen would replace live data with nothing and go blank
  // between one poll and the next.
  //
  // Unreachable through browser `fetch`, which answers a conditional request
  // from its own cache and hands JavaScript a 200 with the cached body — the
  // ETag saves the bytes on the wire without the caller ever seeing a 304. It
  // is here for a native HTTP client (Capacitor, doc 06), which surfaces the
  // status verbatim.
  if (response.status === 304) throw new NotModifiedError();

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      // A gateway error page, or Django's HTML debug page. Not a domain error.
      if (!response.ok) {
        throw new NetworkError(`The server returned ${response.status} with a non-JSON body.`);
      }
      throw new NetworkError("The server returned a body that is not JSON.");
    }
  }

  if (!response.ok) {
    if (isApiErrorBody(parsed)) throw new ApiError(parsed, response.status);
    // Every failure is supposed to come through the one envelope
    // (`apps/common/errors.py`). Reaching here means something bypassed the
    // exception handler, which is worth surfacing rather than smoothing over.
    throw new NetworkError(`The server returned ${response.status} outside the error envelope.`);
  }

  return parsed as T;
}

/**
 * Download a file the server generates — the catalogue export (BR-46).
 *
 * A plain `<a href>` to the same URL would be simpler and is wrong here. In
 * development the API is a different origin from the app, and a top-level
 * navigation carries the session cookie only while `SameSite` allows it; the
 * failure is a browser tab showing Django's sign-in page instead of a
 * spreadsheet, which reads as being signed out. Fetching it with the same
 * credentials as every other call and handing the browser a blob keeps the one
 * authentication path.
 *
 * Errors come back through the same envelope as everything else, so a refusal
 * is an `ApiError` with a message rather than a corrupt file on disk.
 */
export async function requestBlob(
  path: string,
  options: Pick<RequestOptions, "query" | "signal"> = {},
): Promise<Blob> {
  const bearer = authorizationHeader();

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      // A token client has no cookie to fall back on, so a download would come
      // back as the sign-in refusal rather than a file.
      headers: bearer ? { Authorization: bearer } : {},
      credentials: "include",
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    reportUnreachable();
    throw new NetworkError("Could not reach the server.", cause);
  }

  reportReachable();

  if (!response.ok) {
    // The error envelope is JSON even when the success path is a spreadsheet.
    const text = await response.text();
    let parsed: unknown = null;
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
    if (isApiErrorBody(parsed)) throw new ApiError(parsed, response.status);
    throw new NetworkError(`The server returned ${response.status} for a download.`);
  }

  return response.blob();
}

/**
 * Hand a blob to the browser as a saved file.
 *
 * Separate from `requestBlob` so the fetch stays testable without a DOM. The
 * object URL is revoked immediately: the download has already been handed to
 * the browser by then, and holding it keeps the whole file in memory.
 */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/**
 * Whether a failure is worth trying again. Doc 05 §5.
 *
 * Only an unreachable server and the handful of codes that mean "the system is
 * busy, not you". Retrying a rule violation produces the identical refusal, and
 * a spinner that never resolves reads as a broken app rather than a rule.
 */
export function isRetryable(error: unknown): boolean {
  if (error instanceof NetworkError) return true;
  if (error instanceof ApiError) return error.presentation().retryable;
  return false;
}

/**
 * Backoff for the polled endpoints. Doc 05 §5: back off to 10 s, then 30 s, and
 * hold there rather than growing without bound — a picker who walks back into
 * Wi-Fi should see live data within half a minute, not after an hour of
 * doubling.
 */
export function retryDelay(attempt: number): number {
  const steps = [1_000, 3_000, 10_000, 30_000];
  return steps[Math.min(attempt, steps.length - 1)] ?? 30_000;
}
