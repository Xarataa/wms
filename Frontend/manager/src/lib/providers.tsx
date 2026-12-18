"use client";

/**
 * Everything the app needs in context. Doc 05 §4.
 *
 * Doc 05 §4 is deliberate about what is *not* here: **no Redux, no global
 * store.** Server data lives in the query cache and nowhere else — "the cache
 * is the state". The one piece that could genuinely corrupt behaviour, which
 * position a picker holds, is owned by the server and never mirrored.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { isRetryable, retryDelay } from "@wms/shared/api";
import { LanguageProvider } from "@wms/shared/i18n/provider";
import { OfflineBanner } from "@wms/shared/ui";
import { useState } from "react";

import { SessionProvider } from "./session";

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
        // Doc 05 §4: invalidate on window refocus. A manager coming back from
        // another tab should not act on a screen from ten minutes ago.
        refetchOnWindowFocus: true,
        // The polled endpoints set their own interval; the rest are considered
        // fresh for a beat so a re-render does not re-request.
        staleTime: 2_000,
      },
      mutations: {
        // Never. A failed claim or write-off must not be replayed silently —
        // the second attempt would either fail identically or, worse, succeed
        // twice.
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
        <SessionProvider>{children}</SessionProvider>
      </LanguageProvider>
    </QueryClientProvider>
  );
}
