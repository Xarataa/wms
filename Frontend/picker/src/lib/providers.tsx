"use client";

/**
 * Everything the picker app needs in context. Doc 05 §4.
 *
 * Doc 05 §4 is deliberate about what is *not* here: **no Redux, no global
 * store.** Server data lives in the query cache and nowhere else — "the cache
 * is the state". The one piece that could genuinely corrupt behaviour, which
 * position this picker holds, is owned by the server and never mirrored.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { enableDeviceTokenAuth, isRetryable, retryDelay } from "@wms/shared/api";
import { LanguageProvider } from "@wms/shared/i18n/provider";
import { OfflineBanner } from "@wms/shared/ui";
import { useState } from "react";

import { ServiceWorker } from "@/components/ServiceWorker";

import { SessionProvider } from "./session";

/**
 * Turn on token authentication for this app, and restore the token from a
 * previous visit. Doc 06 §8.
 *
 * At module scope on purpose: it has to happen before the first request, and
 * the first request is fired by `SessionProvider` as it mounts. An effect would
 * run after that, so a picker reopening the app would be told they are signed
 * out and then silently signed back in — long enough to see the login screen.
 *
 * Safe during the static export, where this module is evaluated in Node: the
 * function checks for a browser before touching storage.
 *
 * The manager app deliberately does not call this. Both apps are served from
 * one origin in production and share a `localStorage`, so a manager whose
 * browser had once signed a picker in would otherwise send that picker's token
 * on every request — and the server checks the token first. See
 * `shared/src/api/token.ts`.
 */
enableDeviceTokenAuth();

/**
 * One client per browser tab, created inside the component.
 *
 * A module-level client would be created once per *process*. That is fine in a
 * browser and wrong during the static export, where every page is rendered in
 * the same Node process at build time and would share one cache.
 */
function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Doc 05 §5: retry an unreachable server, never a rule violation — the
        // identical refusal comes back every time, and a spinner that never
        // resolves reads as a broken app rather than a rule.
        retry: (failureCount, error) => isRetryable(error) && failureCount < 4,
        retryDelay: (attempt) => retryDelay(attempt),
        // Doc 05 §4: invalidate on window refocus. A picker whose phone slept
        // in their pocket for ten minutes must not act on what was on screen
        // when it did.
        refetchOnWindowFocus: true,
        // The polled endpoints set their own interval; the rest are considered
        // fresh for a beat so a re-render does not re-request.
        staleTime: 2_000,
      },
      mutations: {
        // Never. A failed claim or scan must not be replayed silently — the
        // second attempt would either fail identically or, worse, succeed
        // twice. Doc 05 §5 handles the one case that genuinely needs a retry,
        // a scan whose response was lost, by resending the same `clientUuid`
        // so the server can recognise it.
        retry: false,
      },
    },
  });
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(createQueryClient);

  return (
    <QueryClientProvider client={queryClient}>
      <LanguageProvider>
        {/* Above every screen including the sign-in, which is the one place a
            dead network is most confusing: nothing polls there, so without the
            banner's own probe a picker would face a disabled button and no
            explanation. Doc 05 §5. */}
        <OfflineBanner />
        {/* Doc 05 §2.1: installable, so the app opens from a home-screen icon
            and keeps the browser's chrome out of the 15% of screen height doc
            05 §2.2 spends on a reachable primary action. */}
        <ServiceWorker />
        <SessionProvider>{children}</SessionProvider>
      </LanguageProvider>
    </QueryClientProvider>
  );
}
