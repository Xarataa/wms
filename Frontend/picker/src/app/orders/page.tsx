"use client";

/**
 * The picker's work list. Doc 05 §2.5.
 *
 * Everything on this screen is decided by the server and rendered here, which
 * is deliberate rather than lazy:
 *
 * - **The order comes from the server** (BR-71: urgent first, then oldest
 *   first). Sorting again in the browser would eventually disagree with the
 *   manager's screen over the same data.
 * - **Which orders a picker sees comes from the server** (BR-47, BR-77). The
 *   team filter is not a client-side `filter()` over everything — an oils
 *   picker's phone never receives the parts work at all in the default view.
 * - **All Items is read-only** (BR-55), and the server enforces it by refusing
 *   to mark anything claimable in that view. This screen shows the ribbon; it
 *   is not what makes the rule true.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ApiError, listOrders } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatTime } from "@wms/shared/lib";
import {
  Badge,
  EmptyState,
  SegmentedControl,
  Spinner,
  inputSurface,
  skeletonBar,
  usePollInterval,
} from "@wms/shared/ui";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { CountTile } from "@/components/CountTile";
import { OrderCard } from "@/components/OrderCard";
import { OrderPositions } from "@/components/OrderPositions";
import { POLL_INTERVAL_MS, useSession } from "@/lib/session";

type Scope = "active" | "past";
type View = "team" | "all";

/**
 * How often the tab nobody is looking at is refreshed.
 *
 * Doc 05 §2.5 puts a count on each tab — `Active (n)` / `Past (n)` — so both
 * scopes stay loaded: a tab that only knows its own number cannot render the
 * other one, and having both cached is what makes switching instant.
 *
 * **What that cost was three seconds, twice, forever.** The claim used to be
 * that the second request is cheap because the response carries an ETag. It is
 * not: the server hashes the payload it has already built, so the query still
 * runs and every order is still serialised — the 304 saves bandwidth, which was
 * never the expensive part. Paired with a `past` scope that had no window, each
 * phone re-fetched the entire completed history twenty times a minute.
 *
 * The hidden tab only has to keep a number roughly right, and that number moves
 * when an order completes — a few times an hour, not a few times a minute.
 */
const BACKGROUND_POLL_MS = 60_000;

/**
 * Both scopes are loaded; only the visible one is polled at the picker's pace.
 */
function useOrders(scope: Scope, view: View, search: string, visible: boolean) {
  const foreground = usePollInterval(POLL_INTERVAL_MS);
  return useQuery({
    queryKey: ["orders", scope, view, search],
    queryFn: ({ signal }) => listOrders({ scope, view, q: search }, signal),
    refetchInterval: visible ? foreground : BACKGROUND_POLL_MS,
    // Doc 05 §5: a list already on screen must not blink to a spinner while a
    // new search runs. The old rows stay, faded, until the new ones arrive.
    placeholderData: keepPreviousData,
  });
}

/** Doc 05 §6: every list has a designed loading state, not a blank screen. */
function Skeleton() {
  return (
    <div className="flex flex-col gap-3" aria-hidden>
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white p-4"
        >
          <div className={`h-4 w-24 ${skeletonBar}`} />
          <div className={`mt-3 h-6 w-2/3 ${skeletonBar}`} />
          <div className={`mt-3 h-2 w-full ${skeletonBar}`} />
          <div className={`mt-3 h-4 w-1/2 ${skeletonBar}`} />
        </div>
      ))}
    </div>
  );
}

function OrdersScreen() {
  const t = useT();
  const { language } = useLanguage();
  const { me } = useSession();

  const [scope, setScope] = useState<Scope>("active");
  const [view, setView] = useState<View>("team");
  const [typed, setTyped] = useState("");
  const [search, setSearch] = useState("");

  // Typing is not a request per keystroke. Without this, "MOBIL" is five
  // searches and the last one to come back wins, which is not necessarily the
  // last one sent.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(typed.trim()), 300);
    return () => clearTimeout(timer);
  }, [typed]);

  const active = useOrders("active", view, search, scope === "active");
  const past = useOrders("past", view, search, scope === "past");
  const current = scope === "active" ? active : past;

  const orders = current.data?.orders ?? [];
  const searching = search.length > 0;

  const team =
    me?.user.team === "oils"
      ? t("pickers.teamOils")
      : me?.user.team === "parts"
        ? t("pickers.teamParts")
        : null;

  const emptyMessage = searching
    ? t("orders.searchEmpty")
    : scope === "past"
      ? t("orders.emptyPast")
      : t("orders.empty");

  return (
    <div>
      <header>
        <div className="flex flex-wrap items-center gap-2">
          {/*
            `title`, not `display`, and this is the one page title in either
            application that is deliberately not the largest thing on its screen.

            Doc 08 §2 puts the serif on the name of the thing a screen is about.
            This screen is about the orders below it; the picker's own name is
            who is signed in, sitting on one line with a team badge. The order
            detail screen sets its customer name at `display`, because there the
            name genuinely is the job.
          */}
          <h1 className="font-display text-title font-semibold">{me?.user.fullName}</h1>
          {team ? <Badge>{team}</Badge> : null}
        </div>

        {me?.shift ? (
          <p className="mt-1 text-label text-neutral-500">
            {t("shift.onShiftSince", { time: formatTime(me.shift.clockedInAt) })}
          </p>
        ) : null}

        {/* BR-51: positions completed, not units. Counting units would reward
            whoever happened to be handed the twelve-packs. */}
        <div className="mt-4 grid grid-cols-3 gap-2">
          <CountTile label={t("common.today")} value={me?.stats.today ?? 0} />
          <CountTile label={t("common.week")} value={me?.stats.week ?? 0} />
          <CountTile label={t("common.month")} value={me?.stats.month ?? 0} />
        </div>
      </header>

      <div className="mt-5 flex flex-col gap-3">
        {/* BR-55. Named for what the picker gets, not for a filter: "All items"
            is a look at the whole warehouse's work, and it is read-only. */}
        <SegmentedControl
          label={t("orders.viewLabel")}
          value={view}
          onChange={setView}
          fullWidth
          options={[
            { value: "team", label: t("orders.myTeam") },
            { value: "all", label: t("orders.allItems") },
          ]}
        />

        {/*
          Doc 05 §2.5 asks for `Active (n)` and `Past (n)`, and the count is a
          badge rather than brackets glued into the label.

          It reads the same and behaves better: the number inverts with the
          selected option, and a Georgian label that has to wrap no longer drags
          a stray "(3)" onto the second line with it.

          **Stringified on purpose.** `badge` drops falsy values, which is right
          where the catalogue uses it — a grey zero on every tab is noise. Here
          the zero is the answer: `Active` with no badge is indistinguishable
          from `Active` still loading, and an empty queue is the moment a picker
          most needs to be told. `String(0)` is truthy; `undefined` while the
          request is in flight still renders nothing, which is what should
          happen then.

          **The group is named by `orders.status`.** It was `orders.active` —
          the first option's own label — which announces as group "Active"
          containing "Active, pressed" and "Past", and is the exact failure
          `label` was made required to prevent.
        */}
        <SegmentedControl
          label={t("orders.status")}
          value={scope}
          onChange={setScope}
          fullWidth
          options={[
            {
              value: "active",
              label: t("orders.active"),
              badge: active.data && String(active.data.orders.length),
            },
            {
              value: "past",
              label: t("orders.past"),
              badge: past.data && String(past.data.orders.length),
            },
          ]}
        />

        {/*
          Not `Field`: that renders a visible label above the box, and on a
          phone this one is a single search input whose placeholder and
          `aria-label` already name it. What it does take from `Field` is the
          height — `--field-h`, so the picker's 56 px floor comes from the
          application rather than from a `min-h-14` typed here.
        */}
        <input
          type="search"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("orders.searchPlaceholder")}
          aria-label={t("common.search")}
          // A warehouse search term is a number or a name, never a sentence.
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className={`min-h-[var(--field-h)] px-4 text-body-lg ${inputSurface}`}
        />
      </div>

      {/* The `past` scope is one warehouse day (BR-50), not all of history — so
          the screen says which day, rather than presenting a window as the
          whole record. A search reaches back through everything, which is why
          this disappears the moment one is typed. */}
      {scope === "past" && !searching ? (
        <p className="mt-4 text-body text-neutral-600">{t("orders.pastToday")}</p>
      ) : null}

      <div className="mt-5">
        {current.isPending ? (
          <Skeleton />
        ) : current.isError ? (
          <div className="rounded-[var(--radius-surface)] border border-red-300 bg-white p-6 text-center">
            <p className="text-body-lg text-red-700">
              {current.error instanceof ApiError
                ? current.error.text(language)
                : t("network.failed")}
            </p>
          </div>
        ) : orders.length === 0 ? (
          <EmptyState message={emptyMessage} />
        ) : (
          <div
            className={[
              "flex flex-col gap-3",
              // Stale while a new search is in flight, rather than blanking.
              current.isFetching && current.isPlaceholderData ? "opacity-60" : "",
            ].join(" ")}
          >
            {orders.map((order) => (
              <Link
                key={order.id}
                // Doc 06: a static export can only emit pages it can name at
                // build time, and order ids are not knowable then — so one
                // order is `/orders?id=10002`, not `/orders/10002`. Nobody
                // bookmarks a warehouse order.
                //
                // The view rides along because BR-55 makes the all-items view
                // read-only, and dropping it here would turn a look at another
                // team's work into a screen with live claim buttons.
                href={{ pathname: "/orders", query: { id: order.id, view } }}
                // The card's own radius, so the focus ring traces the shape the
                // picker can see rather than a slightly different one.
                className="rounded-[var(--radius-surface)] focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                <OrderCard order={order} readOnly={view === "all"} />
              </Link>
            ))}
          </div>
        )}
      </div>

    </div>
  );
}

/**
 * List or one order, decided by the query string.
 *
 * Doc 06: both apps are static exports, which can only emit pages they can name
 * at build time — and order ids are not knowable then. So a single order is
 * `/orders?id=10002` rather than a route segment, and this is the one route
 * that serves both.
 */
function OrdersRoute() {
  const params = useSearchParams();
  const raw = params.get("id");
  const id = raw === null ? null : Number(raw);
  const view = params.get("view") === "all" ? "all" : "team";

  return (
    // The app is phone-first, and this keeps it looking like one in a desktop
    // browser rather than stretching three count tiles across 1900 px. It costs
    // nothing on a phone, where the screen is narrower than the limit.
    <div className="mx-auto max-w-lg p-4">
      {id !== null && Number.isFinite(id) ? (
        <OrderPositions orderId={id} view={view} />
      ) : (
        <OrdersScreen />
      )}
    </div>
  );
}

export default function OrdersPage() {
  const t = useT();

  return (
    <AppShell>
      {/* `useSearchParams` suspends during the static export, where there is no
          request to read one from. Without this boundary the build fails rather
          than the page. */}
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner label={t("common.loading")} />
          </div>
        }
      >
        <OrdersRoute />
      </Suspense>
    </AppShell>
  );
}
