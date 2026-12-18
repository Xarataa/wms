"use client";

/**
 * The stock library. Doc 05 §2.10, BR-22, BR-33, BR-82.
 *
 * Three things make this screen unlike every other one in the app:
 *
 * - **It asks 1C, live, every time** (BR-82). The warehouse keeps no stock
 *   ledger — there is no table here holding a total — so the figure is fetched
 *   per article at the moment somebody asks for it. Nothing drifts, because
 *   there is no copy to drift, and the price of that is this one screen.
 * - **It is the only screen that breaks when 1C is unreachable.** Nothing on
 *   the picking path touches 1C, so a picker can still claim, scan, complete,
 *   take returns and clock out while this says it cannot answer. The screen
 *   says so out loud, because "1C is unavailable" on a phone otherwise reads
 *   as "the app is down" and somebody goes looking for a manager.
 * - **A picker never sees a price** (BR-33). Not hidden here — *absent*: the
 *   serialiser leaves `unitPrice` out of a picker's response entirely, so the
 *   number never reaches the phone. Nothing below reads that field.
 *
 * **Searching is submitted, not typed.** Every other list in the app debounces
 * and re-queries as somebody types, which is right when the search is a local
 * `icontains` scan. Here each search is a live call to another company's
 * system with a three-second timeout and no retry (doc 04 §7.5), and a picker
 * typing one-handed with a four-litre bottle in the other hand pauses often
 * enough that a debounce would fire it three times for one word.
 */

import { useQuery } from "@tanstack/react-query";
import { ApiError, searchStock } from "@wms/shared/api";
import type { MessageKey } from "@wms/shared/i18n";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatTime, MINUS_SIGN } from "@wms/shared/lib";
import type { StockItem } from "@wms/shared/types";
import { Button, Card, EmptyState, inputSurface, skeletonBar } from "@wms/shared/ui";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";

/**
 * A union, not a string, so a department added later fails the build here
 * rather than printing `oils` to a Georgian picker — which this codebase has
 * already shipped once (doc 06 §4.5). `StockItem["department"]` was a loose
 * `CharField` until this screen was written; tightening it is what makes the
 * lookup below exhaustive.
 */
const DEPARTMENT: Record<StockItem["department"], MessageKey> = {
  oils: "pickers.teamOils",
  parts: "pickers.teamParts",
  both: "catalog.both",
};

/**
 * The server caps a search at 50 rows, because each one is a live 1C lookup.
 * A full page means there is probably more behind it, and a list that is
 * quietly cut off reads as a complete answer — which on this screen is the
 * difference between "we have none of those" and "you asked too broadly".
 */
const PAGE_SIZE = 50;

function StockCard({ item }: { item: StockItem }) {
  const t = useT();

  return (
    <Card as="article">
      {/* Doc 05 §2.2: the item name is what a picker matches against a shelf,
          which is doc 08 §2's second home for the serif and `title`'s 20 px. */}
      <p className="font-display text-title font-semibold">{item.itemName}</p>

      <div className="mt-1 flex flex-wrap items-center gap-x-2 text-body text-neutral-600">
        {/* BR-90: without the brand, two cards read `1234` and a picker cannot
            tell which shelf the number belongs to. */}
        {item.brand ? <span className="font-medium">{item.brand}</span> : null}
        <span className="tabular-nums">{item.article}</span>
        <span aria-hidden className="text-neutral-400">
          ·
        </span>
        <span>{t(DEPARTMENT[item.department])}</span>
      </div>

      {/* BR-22 written out rather than asserted: total, less what orders in the
          warehouse have already spoken for, leaves what can be promised. Three
          numbers with no arithmetic on screen invite the question "reserved by
          whom, and does it come off the top?" every time. Rows rather than
          columns because `ხელმისაწვდომი` does not fit a third of a phone. */}
      <dl className="mt-4">
        <div className="flex items-baseline justify-between gap-4 py-1">
          <dt className="text-body-lg text-neutral-600">{t("stock.total")}</dt>
          <dd className="text-body-lg tabular-nums">{item.totalStock}</dd>
        </div>

        <div className="flex items-baseline justify-between gap-4 py-1">
          <dt className="text-body-lg text-neutral-600">{t("stock.reserved")}</dt>
          <dd className="text-body-lg tabular-nums">
            {/* U+2212, not a hyphen. Named because a look-alike character got
                into this codebase once already and only a test caught it. */}
            {item.reservedStock === 0 ? 0 : `${MINUS_SIGN}${item.reservedStock}`}
          </dd>
        </div>

        <div className="mt-1 flex items-baseline justify-between gap-4 border-t border-neutral-200 pt-2">
          <dt className="text-body-lg font-semibold">{t("stock.available")}</dt>
          {/* The one number on the card a picker is actually asking for, so it
              is the only one that leaves `body-lg` for `title`. */}
          <dd className="text-title font-semibold tabular-nums">{item.availableStock}</dd>
        </div>
      </dl>
    </Card>
  );
}

function StockScreen() {
  const t = useT();
  const { language } = useLanguage();

  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");

  const stock = useQuery({
    queryKey: ["stock", query],
    queryFn: ({ signal }) => searchStock(query, signal),
    // Nothing to ask 1C until somebody has asked us something.
    enabled: query.length > 0,
    // A live figure, so the answer from four minutes ago is not an answer.
    // Re-submitting the same word must reach 1C again rather than replay the
    // cache, which is also what the retry button is doing.
    staleTime: 0,
    gcTime: 0,
    // **Narrower than the app-wide policy, deliberately.** That one retries
    // anything `isRetryable` says yes to, and `ONEC_UNAVAILABLE` says yes —
    // rightly, since pressing the button again is exactly what a picker should
    // do. But it is a *definite answer*: the server already waited three
    // seconds for 1C and does not retry it either (doc 04 §7.5). Four backed-off
    // attempts on top of that is forty-five seconds of blank screen before the
    // picker is told something the app knew after the first second — and five
    // more calls into a system that is already struggling. A request nothing
    // answered at all is the case worth retrying, and still is.
    retry: (failureCount, error) => !(error instanceof ApiError) && failureCount < 4,
  });

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const term = typed.trim();
    if (term.length === 0) return;

    // Same word twice is a deliberate refresh, and the query key would not
    // change — so ask for it explicitly rather than sitting on the last answer.
    if (term === query) void stock.refetch();
    else setQuery(term);
  }

  const items = stock.data?.items ?? [];
  const oneCDown = stock.error instanceof ApiError && stock.error.code === "ONEC_UNAVAILABLE";

  return (
    <div className="mx-auto max-w-lg p-4">
      <h1 className="font-display text-display font-semibold">{t("stock.title")}</h1>

      <form onSubmit={submit} className="mt-4 flex gap-2">
        <input
          type="search"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("catalog.searchPlaceholder")}
          aria-label={t("common.search")}
          // The phone's own keyboard offers "search" rather than a newline, so
          // the whole screen works without reaching for the button.
          enterKeyHint="search"
          // A warehouse search term is a number or a name, never a sentence.
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          // `--control-h-lg`, which is the same 72 px the button beside it
          // takes — sized from the application's density rather than from a
          // `min-h-18` that happened to match it. The two now cannot drift.
          className={`min-h-[var(--control-h-lg)] flex-1 px-4 text-body-lg ${inputSurface}`}
        />
        {/* Doc 05 §2.2 puts the primary action at 72 px, and searching is the
            only action this screen has — pressed one-handed, with a four-litre
            bottle in the other. The input matches it rather than sitting 16 px
            shorter beside it. */}
        <Button type="submit" prominent busy={stock.isFetching}>
          {t("common.search")}
        </Button>
      </form>

      {stock.isError ? (
        <div
          role="alert"
          className="mt-4 rounded-[var(--radius-surface)] border border-attention-300 bg-attention-50 px-3 py-3"
        >
          {/* Doc 05 §2.10 names this string for this screen, so it is the
              headline rather than the server's own sentence — which says the
              same thing in different words and would read as two failures
              stacked on top of each other. Every other code on every other
              screen shows the server's message, because only the server knows
              the holder's name or the excess quantity; this one interpolates
              nothing. */}
          <p className="text-body-lg font-semibold text-attention-900">
            {oneCDown ? t("stock.oneCUnavailable") : t("network.failed")}
          </p>
          <p className="mt-1 text-body text-attention-900">
            {oneCDown
              ? t("stock.oneCUnavailableHint")
              : stock.error instanceof ApiError
                ? stock.error.text(language)
                : t("network.offline")}
          </p>
          <div className="mt-3">
            <Button variant="secondary" busy={stock.isFetching} onClick={() => void stock.refetch()}>
              {t("common.retry")}
            </Button>
          </div>
        </div>
      ) : null}

      <div className="mt-5 flex flex-col gap-3">
        {query.length === 0 ? (
          <EmptyState message={t("stock.prompt")} />
        ) : stock.isPending ? (
          <div className="flex flex-col gap-3" aria-hidden>
            {[0, 1].map((row) => (
              <div
                key={row}
                className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white p-4"
              >
                <div className={`h-6 w-2/3 ${skeletonBar}`} />
                <div className={`mt-3 h-4 w-1/2 ${skeletonBar}`} />
              </div>
            ))}
          </div>
        ) : stock.isError ? null : items.length === 0 ? (
          <EmptyState message={t("orders.searchEmpty")} />
        ) : (
          <>
            {/* When the figure was true. It is a live number from another
                system, and a picker quoting it to a customer should be able to
                see how old it is. */}
            {stock.data ? (
              <p className="text-label text-neutral-500">
                {t("stock.asOf", { time: formatTime(stock.data.stockAsOf) })}
              </p>
            ) : null}

            {items.map((item) => (
              <StockCard key={item.key} item={item} />
            ))}

            {items.length >= PAGE_SIZE ? (
              <p className="rounded-[var(--radius-control)] bg-neutral-100 px-3 py-2 text-body text-neutral-700">
                {t("catalog.narrowSearch")}
              </p>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}

export default function StockPage() {
  return (
    <AppShell>
      <StockScreen />
    </AppShell>
  );
}
