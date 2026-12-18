/**
 * The picker app's service worker. Doc 05 §2.1, §7.
 *
 * Its job is narrow on purpose: **make the app open when the network does not
 * answer.** Without it, a picker whose phone has lost Wi-Fi taps the home-screen
 * icon and gets the browser's error page — no app, no explanation, nothing to
 * do. With it the shell loads, the offline banner appears (doc 05 §5), and they
 * can see what is going on.
 *
 * Three rules keep it from becoming a liability, and the first is the important
 * one:
 *
 * 1. **It never caches `/api/`.** D-3 makes the server the only authority on
 *    who holds which position; a cached order list handed back as though it
 *    were live is exactly how two pickers end up believing the same item is
 *    theirs. Data comes from the network or it does not come at all — the app
 *    already keeps a readable copy in memory and marks it stale.
 * 2. **It never touches `/manager/` or `/admin`.** In production Caddy serves
 *    the picker at the root of the same origin, so this worker's scope covers
 *    the manager desk app and Django admin too. Caching either as if it were
 *    the picker is how `/admin` becomes a phone login screen.
 * 3. **It does not take over from a running copy.** No `skipWaiting`: a new
 *    version installs quietly and takes effect the next time the app is opened.
 *    Swapping the code under somebody halfway through a pick is a worse failure
 *    than running yesterday's build until they close it.
 */

// Bumped by hand when the caching rules change. The build's own assets are
// content-hashed, so they never need it — this is only about this file.
const CACHE = "wms-picker-v3";

/** Enough to render something. The rest fills in as it is used. */
const SHELL = ["/"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))),
      )
      .then(() => self.clients.claim()),
  );
});

function isCacheable(url) {
  if (url.origin !== self.location.origin) return false;
  if (url.pathname.startsWith("/api/")) return false;
  if (url.pathname.startsWith("/manager/")) return false;
  if (url.pathname === "/admin" || url.pathname.startsWith("/admin/")) return false;
  return true;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (!isCacheable(url)) return; // Straight to the network, untouched.

  // A navigation: the phone is opening a screen. Try the network first, because
  // a deployed fix should arrive without anybody clearing anything, and fall
  // back to whatever is cached so the app opens at all.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok && response.type === "basic") {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(async () => {
          const cache = await caches.open(CACHE);
          // The exact screen if they have been there before; otherwise the
          // root, where the app's own routing decides where they belong.
          return (await cache.match(request)) ?? (await cache.match("/")) ?? Response.error();
        }),
    );
    return;
  }

  // Everything else — scripts, styles, fonts, icons. `_next/static` is
  // content-hashed, so a cached copy can never be the wrong one, which is what
  // makes cache-first safe here and wrong for anything under `/api/`.
  event.respondWith(
    caches.match(request).then(
      (hit) =>
        hit ??
        fetch(request).then((response) => {
          if (response.ok && response.type === "basic") {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        }),
    ),
  );
});
