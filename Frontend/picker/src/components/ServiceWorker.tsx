"use client";

/**
 * Registers the service worker. Doc 05 §2.1, §7.
 *
 * **Production only, and that is not tidiness.** A service worker in
 * development caches the dev server's assets and then serves them back after
 * they change, which looks exactly like a build that will not update — an hour
 * lost to a bug that is not in the code. `next dev` also serves modules the
 * caching rules were never written for.
 *
 * Renders nothing. It lives in the tree rather than at module scope so it runs
 * once per mount in a browser and never during the static export, where
 * `navigator` does not exist.
 */

import { useEffect } from "react";

export function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (!("serviceWorker" in navigator)) return;

    // After load: registration competes with the app's first paint and its
    // first `/me`, and the picker is standing in an aisle waiting for one of
    // those, not for this.
    const register = () => {
      void navigator.serviceWorker.register("/sw.js").catch((reason: unknown) => {
        // An installable app is a convenience; the app works without it, so a
        // failure never reaches the picker. It does reach the console, because
        // a silent catch here cost an hour: registration was failing and the
        // only evidence was that nothing happened. Browsers refuse for reasons
        // worth reading — an insecure origin, a wrong content type, a sandboxed
        // webview that does not allow workers at all.
        console.warn("Service worker did not register:", reason);
      });
    };

    if (document.readyState === "complete") {
      register();
      return;
    }

    window.addEventListener("load", register);
    return () => window.removeEventListener("load", register);
  }, []);

  return null;
}
