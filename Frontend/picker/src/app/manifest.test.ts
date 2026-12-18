/**
 * The installable app. Doc 05 §2.1, §7.
 *
 * Two things are tested here and both fail silently in the worst way — the app
 * keeps working perfectly in a browser tab, and simply never offers to install,
 * or installs and behaves like a web page. Nobody notices until somebody is
 * standing in an aisle with the wrong thing on their phone.
 *
 * The service worker is exercised rather than read: what matters about it is a
 * rule, not a wording.
 */

import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it, vi } from "vitest";

import manifest from "./manifest";

describe("the manifest a phone reads before offering to install", () => {
  const app = manifest();

  it("opens without browser chrome", () => {
    // Doc 05 §2.2 spends the height the address bar would take on a 72 px
    // primary action in the bottom third.
    expect(app.display).toBe("standalone");
  });

  it("stays in portrait", () => {
    // Doc 05 §2.1. One hand on the phone, the other on a four-litre bottle: a
    // screen that rotates because a wrist turned is a screen to fight.
    expect(app.orientation).toBe("portrait");
  });

  it("carries the sizes Android asks for", () => {
    const sizes = (app.icons ?? []).map((icon) => icon.sizes);

    expect(sizes).toContain("192x192");
    expect(sizes).toContain("512x512");
  });

  it("carries a maskable icon", () => {
    // Without one, a launcher that crops to a circle crops the plain icon and
    // takes the corners of the mark with it.
    const maskable = (app.icons ?? []).filter((icon) => icon.purpose === "maskable");

    expect(maskable.length).toBeGreaterThan(0);
  });

  it("pins its own identity", () => {
    // Without `id`, a browser derives one from `start_url` — and changing that
    // later installs a second app beside the first instead of updating it.
    expect(app.id).toBe("/");
  });

  it("starts in Georgian", () => {
    expect(app.lang).toBe("ka");
  });
});

describe("what the service worker will and will not keep", () => {
  /** Run `sw.js` against stubs and hand back the `fetch` handler it registers. */
  function loadWorker(options: { fetchImpl?: () => Promise<{ ok: boolean; type: string; clone: () => object }> } = {}) {
    const here = dirname(fileURLToPath(import.meta.url));
    const source = readFileSync(resolve(join(here, "../../public/sw.js")), "utf8");

    const handlers: Record<string, (event: unknown) => void> = {};
    const self = {
      addEventListener: (name: string, handler: (event: unknown) => void) => {
        handlers[name] = handler;
      },
      location: { origin: "https://wms.example.ge" },
      clients: { claim: () => Promise.resolve() },
    };
    const puts: unknown[] = [];
    const caches = {
      open: () =>
        Promise.resolve({
          addAll: () => Promise.resolve(),
          put: (_request: unknown, copy: unknown) => {
            puts.push(copy);
          },
        }),
      keys: () => Promise.resolve([]),
      match: () => Promise.resolve(undefined),
      delete: () => Promise.resolve(true),
    };

    // A response shaped enough for the handler to work with: it clones one on
    // the way into the cache. A bare object made the promise reject *inside*
    // `respondWith`, where nothing was watching — the tests passed and the run
    // still failed, on an unhandled rejection.
    const response = (ok = true) => ({ ok, type: "basic", clone: () => ({}) });

    new Function("self", "caches", "Response", "URL", "fetch", source)(
      self,
      caches,
      class {},
      URL,
      options.fetchImpl ?? (() => Promise.resolve(response())),
    );

    return { fetch: handlers.fetch, puts };
  }

  function ask(url: string, mode = "no-cors") {
    const respondWith = vi.fn();
    loadWorker().fetch?.({ request: { url, method: "GET", mode }, respondWith });
    return respondWith;
  }

  it("never answers for the API", () => {
    // **The rule this file exists to keep.** D-3 makes the server the only
    // authority on who holds which position, and a cached order list handed
    // back as though it were live is how two pickers come to believe the same
    // item is theirs.
    expect(ask("https://wms.example.ge/api/orders")).not.toHaveBeenCalled();
  });

  it("never answers for the manager app", () => {
    // One origin in production: the picker at the root, the manager under
    // `/manager/`. This worker's scope covers both, and only one of them asked
    // to be an installable app.
    expect(ask("https://wms.example.ge/manager/orders/")).not.toHaveBeenCalled();
  });

  it("never answers for Django admin", () => {
    expect(ask("https://wms.example.ge/admin")).not.toHaveBeenCalled();
    expect(ask("https://wms.example.ge/admin/")).not.toHaveBeenCalled();
    expect(ask("https://wms.example.ge/admin/login/", "navigate")).not.toHaveBeenCalled();
  });

  it("leaves other origins alone", () => {
    expect(ask("https://fonts.example.com/x.woff2")).not.toHaveBeenCalled();
  });

  it("keeps the app's own static assets", () => {
    // Content-hashed by the build, so a cached copy can never be the wrong one
    // — which is what makes cache-first safe here and wrong for the API.
    expect(ask("https://wms.example.ge/_next/static/chunk.js")).toHaveBeenCalled();
  });

  it("answers a navigation, so the app opens with no network", () => {
    expect(ask("https://wms.example.ge/orders/", "navigate")).toHaveBeenCalled();
  });

  it("does not cache a failed navigation", async () => {
    // A 502 from Caddy used to be stored as the app shell, so the next offline
    // open showed an error page instead of the picker.
    const { fetch, puts } = loadWorker({
      fetchImpl: () =>
        Promise.resolve({ ok: false, type: "basic", clone: () => ({}) }),
    });
    const respondWith = vi.fn((pending: Promise<unknown>) => pending);
    fetch?.({
      request: { url: "https://wms.example.ge/orders/", method: "GET", mode: "navigate" },
      respondWith,
    });
    await respondWith.mock.calls[0]?.[0];

    expect(puts).toEqual([]);
  });

  it("ignores anything that is not a GET", () => {
    const respondWith = vi.fn();
    loadWorker().fetch?.({
      request: { url: "https://wms.example.ge/_next/static/chunk.js", method: "POST", mode: "cors" },
      respondWith,
    });

    expect(respondWith).not.toHaveBeenCalled();
  });
});
