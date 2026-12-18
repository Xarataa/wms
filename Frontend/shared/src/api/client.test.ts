/**
 * The API client. Doc 04, doc 05 §5.
 *
 * Two things get tested hard here because both fail silently in a way that
 * looks like something else:
 *
 * - **Credentials and CSRF.** Forget either and every request comes back 401 or
 *   403, which reads as a permissions bug and sends whoever is debugging into
 *   the wrong file entirely.
 * - **Telling a refusal from an unreachable server.** Conflating them either
 *   retries a rule violation forever, or shows "no network" to a picker whose
 *   network is fine.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./errors";
import {
  isRetryable,
  NetworkError,
  NotModifiedError,
  readCookie,
  request,
  retryDelay,
} from "./client";

const ok = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const failure = (code: string, status: number) =>
  new Response(
    JSON.stringify({ error: { code, message: "Refused.", messageKa: "უარყოფილია." } }),
    { status, headers: { "Content-Type": "application/json" } },
  );

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  // A DOM-less environment by default; individual tests opt into a cookie jar.
  vi.stubGlobal("document", { cookie: "" });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const lastCall = () => fetchMock.mock.calls[0] as [string, RequestInit];

describe("the session cookie is the authentication", () => {
  it("sends credentials on every request", async () => {
    // Without this the request is anonymous and the whole app looks signed out.
    fetchMock.mockResolvedValue(ok({ ok: true }));

    await request("/api/me");

    expect(lastCall()[1].credentials).toBe("include");
  });
});

describe("CSRF", () => {
  it("echoes the cookie on an unsafe method", async () => {
    vi.stubGlobal("document", { cookie: "wms_session=abc; wms_csrf=tok123" });
    fetchMock.mockResolvedValue(ok({ ok: true }));

    await request("/api/shifts/clock-in", { method: "POST" });

    expect((lastCall()[1].headers as Record<string, string>)["X-CSRFToken"]).toBe("tok123");
  });

  it("does not send it on a read", async () => {
    vi.stubGlobal("document", { cookie: "wms_csrf=tok123" });
    fetchMock.mockResolvedValue(ok({ items: [] }));

    await request("/api/orders");

    expect(lastCall()[1].headers).not.toHaveProperty("X-CSRFToken");
  });

  it("posts without one before the first sign-in", async () => {
    // The login endpoint is AllowAny and unauthenticated, so Django does not
    // enforce CSRF on it — and sets the cookie in its response.
    fetchMock.mockResolvedValue(ok({ user: {} }));

    await request("/api/auth/login", { method: "POST", body: { username: "gio" } });

    expect((lastCall()[1].headers as Record<string, string>)["X-CSRFToken"]).toBeUndefined();
  });

  it("reads the right cookie out of a crowded jar", () => {
    const jar = "csrftoken=other; wms_session=abc; wms_csrf=tok123; theme=dark";
    expect(readCookie("wms_csrf", jar)).toBe("tok123");
    expect(readCookie("wms_session", jar)).toBe("abc");
    expect(readCookie("absent", jar)).toBeNull();
  });

  it("does not mistake a cookie whose name ends with the one it wants", () => {
    expect(readCookie("csrf", "wms_csrf=tok123")).toBeNull();
  });
});

describe("bodies", () => {
  it("sends JSON with the right content type", async () => {
    fetchMock.mockResolvedValue(ok({ ok: true }));

    await request("/api/auth/login", { method: "POST", body: { username: "gio" } });

    const [, init] = lastCall();
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"username":"gio"}');
  });

  it("leaves the content type alone for a file upload", async () => {
    // Only the browser knows the multipart boundary. Setting the header by hand
    // produces a request Django reports as an empty form — BR-29's photo simply
    // never arrives, with no error anywhere.
    fetchMock.mockResolvedValue(ok({ id: 1 }));
    const form = new FormData();
    form.append("reason", "broken");

    await request("/api/returns/flawed", { method: "POST", form });

    const [, init] = lastCall();
    expect(init.headers).not.toHaveProperty("Content-Type");
    expect(init.body).toBe(form);
  });

  it("sends an idempotency key when given one", async () => {
    fetchMock.mockResolvedValue(ok({ ok: true }));

    await request("/api/positions/1/scan", { method: "POST", idempotencyKey: "uuid-1" });

    expect((lastCall()[1].headers as Record<string, string>)["Idempotency-Key"]).toBe("uuid-1");
  });
});

describe("query strings", () => {
  it("appends parameters", async () => {
    fetchMock.mockResolvedValue(ok({ items: [] }));

    await request("/api/stock", { query: { q: "mobil" } });

    expect(lastCall()[0]).toContain("/api/stock?q=mobil");
  });

  it("drops absent filters but keeps a cleared search box", async () => {
    // `undefined` means "not filtering". An empty string means the person
    // cleared the box, which is a different request.
    fetchMock.mockResolvedValue(ok({ items: [] }));

    await request("/api/orders", { query: { q: "", team: undefined, status: null } });

    expect(lastCall()[0]).toContain("?q=");
    expect(lastCall()[0]).not.toContain("team");
    expect(lastCall()[0]).not.toContain("status");
  });

  it("escapes Georgian and spaces", async () => {
    fetchMock.mockResolvedValue(ok({ items: [] }));

    await request("/api/stock", { query: { q: "ზეთი 4ლ" } });

    expect(lastCall()[0]).not.toContain(" ");
  });

  it("omits the question mark when there is nothing to ask", async () => {
    fetchMock.mockResolvedValue(ok({ items: [] }));

    await request("/api/orders", { query: {} });

    expect(lastCall()[0]).not.toContain("?");
  });
});

describe("responses", () => {
  it("parses a body", async () => {
    fetchMock.mockResolvedValue(ok({ heldPosition: null }));

    await expect(request("/api/me")).resolves.toEqual({ heldPosition: null });
  });

  it("returns null for a 204", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));

    await expect(request("/api/auth/logout", { method: "POST" })).resolves.toBeNull();
  });

  it("never resolves a 304 to null", async () => {
    // Doc 05 §3.1: the polled endpoints send an ETag and an unchanged screen
    // costs a 304. Resolving that to `null` would hand a polled screen nothing
    // where it had live data, and the dashboard would blank itself between one
    // poll and the next.
    fetchMock.mockResolvedValue(new Response(null, { status: 304 }));

    const error = await request("/api/manager/dashboard").catch((e) => e);

    expect(error).toBeInstanceOf(NotModifiedError);
    expect(error).not.toBeInstanceOf(NetworkError);
  });

  it("does not retry a 304 — there is nothing to fetch", () => {
    expect(isRetryable(new NotModifiedError())).toBe(false);
  });
});

describe("telling a refusal from an unreachable server", () => {
  it("turns the error envelope into an ApiError", async () => {
    fetchMock.mockResolvedValue(failure("POSITION_ALREADY_HELD", 409));

    const error = await request("/api/positions/1/claim", { method: "POST" }).catch((e) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("POSITION_ALREADY_HELD");
    expect((error as ApiError).status).toBe(409);
  });

  it("throws NetworkError when nothing answered", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    const error = await request("/api/me").catch((e) => e);

    expect(error).toBeInstanceOf(NetworkError);
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it("lets an abort through as an abort", async () => {
    // A cancelled poll is not a network failure and must not raise the offline
    // banner every time a screen unmounts.
    fetchMock.mockRejectedValue(new DOMException("Aborted", "AbortError"));

    const error = await request("/api/me").catch((e) => e);

    expect(error).toBeInstanceOf(DOMException);
    expect(error).not.toBeInstanceOf(NetworkError);
  });

  it("does not mistake an HTML error page for a domain error", async () => {
    // A gateway timeout or Django's debug page. Neither is a business rule.
    fetchMock.mockResolvedValue(new Response("<html>502</html>", { status: 502 }));

    const error = await request("/api/me").catch((e) => e);

    expect(error).toBeInstanceOf(NetworkError);
  });

  it("surfaces a failure that skipped the error envelope", async () => {
    // Every failure is supposed to come through apps/common/errors.py. One that
    // did not is worth reporting rather than smoothing over.
    fetchMock.mockResolvedValue(ok({ detail: "Not found." }, 404));

    const error = await request("/api/orders/1").catch((e) => e);

    expect(error).toBeInstanceOf(NetworkError);
    expect((error as NetworkError).message).toContain("404");
  });
});

describe("retry policy — doc 05 §5", () => {
  it("retries an unreachable server", () => {
    expect(isRetryable(new NetworkError("down"))).toBe(true);
  });

  it("never retries a rule violation", () => {
    // The identical refusal comes back every time, and a spinner that never
    // resolves reads as a broken app rather than a rule.
    const held = new ApiError(
      { error: { code: "POSITION_ALREADY_HELD", message: "m", messageKa: "m" } },
      409,
    );

    expect(isRetryable(held)).toBe(false);
  });

  it("retries when the system is busy rather than the person being wrong", () => {
    const oneC = new ApiError(
      { error: { code: "ONEC_UNAVAILABLE", message: "m", messageKa: "m" } },
      503,
    );

    expect(isRetryable(oneC)).toBe(true);
  });

  it("does not retry something that is not an error it understands", () => {
    expect(isRetryable(new Error("bug"))).toBe(false);
    expect(isRetryable(null)).toBe(false);
  });

  it("backs off and then holds at thirty seconds", () => {
    // Doc 05 §5. It must stop growing: a picker walking back into Wi-Fi should
    // see live data within half a minute, not after an hour of doubling.
    expect(retryDelay(0)).toBe(1_000);
    expect(retryDelay(1)).toBe(3_000);
    expect(retryDelay(2)).toBe(10_000);
    expect(retryDelay(3)).toBe(30_000);
    expect(retryDelay(50)).toBe(30_000);
  });
});
