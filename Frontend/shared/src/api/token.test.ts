/**
 * The picker's device token. Doc 06 §8, BR-54.
 *
 * One property here matters more than the rest and is the reason this file
 * exists: **the manager app must never send a picker's token.** In production
 * both apps are served from one origin and therefore share one `localStorage`,
 * and the server checks the token before the session cookie — so a manager
 * whose browser had once signed a picker in would be answered as that picker.
 * It would not look like a bug. It would look like the manager's own screens
 * refusing them.
 *
 * Every test loads the module fresh. Opting in is a one-way latch by design —
 * an app decides once, at startup — so a test that opted in would otherwise
 * leave every later test in this file running as the picker app, and the suite
 * would pass or fail depending on the order it happened to run in.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const STORAGE_KEY = "wms.picker.deviceToken";

function memoryStorage(seed: Record<string, string> = {}) {
  const data = new Map(Object.entries(seed));
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
    has: (key: string) => data.has(key),
  };
}

const jsonOk = () =>
  new Response(JSON.stringify({ ok: true }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });

/**
 * A freshly started app.
 *
 * `optIn` is the difference between the two apps: the picker calls
 * `enableDeviceTokenAuth` as it starts and the manager never does.
 */
async function startApp({ optIn, stored }: { optIn: boolean; stored?: string }) {
  vi.resetModules();
  const storage = memoryStorage(stored ? { [STORAGE_KEY]: stored } : {});
  vi.stubGlobal("window", { localStorage: storage });
  vi.stubGlobal("document", { cookie: "" });

  const token = await import("./token");
  const client = await import("./client");
  if (optIn) token.enableDeviceTokenAuth();
  return { ...token, request: client.request, storage };
}

/** The `Authorization` header the client actually put on the wire, if any. */
async function headerSentBy(app: { request: typeof import("./client").request }) {
  const fetchMock = vi.fn().mockResolvedValue(jsonOk());
  vi.stubGlobal("fetch", fetchMock);

  await app.request("/api/me");

  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  return (init.headers as Record<string, string>).Authorization;
}

beforeEach(() => {
  vi.stubGlobal("window", { localStorage: memoryStorage() });
  vi.stubGlobal("document", { cookie: "" });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the manager app, which never opts in", () => {
  it("reports no token even when a picker left one in shared storage", async () => {
    const app = await startApp({ optIn: false, stored: "a-pickers-token" });

    expect(app.getDeviceToken()).toBeNull();
    expect(app.authorizationHeader()).toBeNull();
  });

  it("sends no Authorization header", async () => {
    const app = await startApp({ optIn: false, stored: "a-pickers-token" });

    // The server checks the token first, so sending this would answer the
    // manager as the picker.
    expect(await headerSentBy(app)).toBeUndefined();
  });

  it("refuses to send a token even when handed one directly", async () => {
    // The two tests above pass on their own because an app that never opts in
    // also never reads storage — so they prove the module is not eager, and
    // nothing about the opt-in check itself. This is the one that does.
    //
    // The way it would really happen: `loginOnDevice` stores a token as part of
    // signing in, and somebody wires the manager's sign-in to that function by
    // mistake. Nothing visible would go wrong. The manager would simply start
    // being answered as whoever last used the phone.
    const app = await startApp({ optIn: false });

    app.setDeviceToken("handed-over-by-mistake");

    expect(app.getDeviceToken()).toBeNull();
    expect(app.authorizationHeader()).toBeNull();
    expect(await headerSentBy(app)).toBeUndefined();
  });
});

describe("the picker app, which opts in", () => {
  it("restores a token stored by an earlier visit", async () => {
    const app = await startApp({ optIn: true, stored: "stored-token" });

    // A picker who reloads mid-shift stays signed in.
    expect(app.getDeviceToken()).toBe("stored-token");
    expect(app.authorizationHeader()).toBe("Bearer stored-token");
  });

  it("sends the token as a bearer credential", async () => {
    const app = await startApp({ optIn: true });
    app.setDeviceToken("fresh-token");

    // The spelling has to match `apps/accounts/authentication.py` exactly. A
    // mismatch reads to the server as no credential at all, so it surfaces as
    // being signed out rather than as a bug.
    expect(await headerSentBy(app)).toBe("Bearer fresh-token");
  });

  it("is usable in the same tick as the sign-in that produced it", async () => {
    const app = await startApp({ optIn: true });

    app.setDeviceToken("just-issued");

    // Waiting on a storage round trip is how the first request after signing in
    // goes out anonymous and looks like a failed sign-in.
    expect(app.authorizationHeader()).toBe("Bearer just-issued");
  });

  it("clears the token on sign-out, in memory and in storage", async () => {
    const app = await startApp({ optIn: true, stored: "about-to-go" });

    app.setDeviceToken(null);

    expect(app.getDeviceToken()).toBeNull();
    expect(app.storage.has(STORAGE_KEY)).toBe(false);
    expect(await headerSentBy(app)).toBeUndefined();
  });
});

describe("storage that will not cooperate", () => {
  it("still signs a picker in when the browser blocks site data", async () => {
    vi.resetModules();
    // Throwing rather than returning null is what a browser with site data
    // blocked actually does. A picker whose phone refuses storage should still
    // be able to work; they are only asked to sign in again after a reload.
    vi.stubGlobal("window", {
      get localStorage(): Storage {
        throw new Error("site data blocked");
      },
    });
    const token = await import("./token");

    expect(() => token.enableDeviceTokenAuth()).not.toThrow();
    expect(() => token.setDeviceToken("works-in-memory")).not.toThrow();
    expect(token.authorizationHeader()).toBe("Bearer works-in-memory");
  });

  it("survives the static export, where there is no window at all", async () => {
    vi.resetModules();
    // Every page is rendered in Node at build time. Touching `localStorage`
    // there would fail the build rather than a request.
    vi.stubGlobal("window", undefined);
    const token = await import("./token");

    expect(() => token.enableDeviceTokenAuth()).not.toThrow();
    expect(token.getDeviceToken()).toBeNull();
  });
});
