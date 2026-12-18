"use client";

/**
 * The dashboard. Doc 05 §3.3.
 *
 * Four regions, in the order a manager scans them: who is working and whether
 * anyone is stuck, how the day's orders are moving, what is waiting on a
 * decision, and whether 1C is still listening.
 *
 * **Polled every three seconds** (doc 05 §3.1). The endpoint sends an ETag, so
 * an unchanged screen costs a 304 with no body.
 *
 * The one number that earns its own colour is the fifteen-minute hold. Everything
 * else on this screen is informational; a picker stuck on one position for a
 * quarter of an hour is the single thing a manager can act on immediately.
 */

import { useQuery } from "@tanstack/react-query";
import { ApiError, request } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatDuration, formatTime, minutesSince } from "@wms/shared/lib";
import type { Dashboard, DashboardPicker } from "@wms/shared/types";
import { Badge, Card, EmptyState, Icon, Spinner, usePollInterval } from "@wms/shared/ui";

import Link from "next/link";

import { AppShell } from "@/components/AppShell";
import { POLL_INTERVAL_MS } from "@/lib/session";

/** Doc 05 §3.3. Past this, a held position highlights amber. */
const STUCK_AFTER_MINUTES = 15;

export default function DashboardPage() {
  const t = useT();
  const { language } = useLanguage();

  const dashboard = useQuery({
    queryKey: ["manager", "dashboard"],
    queryFn: ({ signal }) => request<Dashboard>("/api/manager/dashboard", { signal }),
    refetchInterval: usePollInterval(POLL_INTERVAL_MS),
  });

  return (
    <AppShell>
      <h1 className="mb-6 font-display text-title font-semibold">{t("nav.dashboard")}</h1>

      {dashboard.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : dashboard.isError ? (
        <p className="text-red-700">
          {dashboard.error instanceof ApiError
            ? dashboard.error.text(language)
            : t("network.failed")}
        </p>
      ) : (
        <div className="flex flex-col gap-8">
          <OneCAlarm outbox={dashboard.data.outbox} />

          <OnShift pickers={dashboard.data.pickers} />

          <div className="grid grid-cols-3 gap-6">
            <OrderFlow orders={dashboard.data.orders} />
            <NeedsAttention
              issues={dashboard.data.issues}
              attention={dashboard.data.attention}
            />
            <SystemHealth outbox={dashboard.data.outbox} />
          </div>
        </div>
      )}
    </AppShell>
  );
}

// --------------------------------------------------------------------------
// 1. On shift now
// --------------------------------------------------------------------------

function OnShift({ pickers }: { pickers: readonly DashboardPicker[] }) {
  const t = useT();

  if (pickers.length === 0) {
    return (
      <Section title={t("manager.onShiftNow")}>
        <EmptyState message={t("manager.nobodyOnShift")} />
      </Section>
    );
  }

  return (
    <Section title={`${t("manager.onShiftNow")} (${pickers.length})`}>
      <div className="grid grid-cols-3 gap-4">
        {pickers.map((picker) => (
          <PickerCard key={picker.id} picker={picker} />
        ))}
      </div>
    </Section>
  );
}

function PickerCard({ picker }: { picker: DashboardPicker }) {
  const t = useT();
  const held = picker.holding;
  const minutes = held ? minutesSince(held.claimedAt) : null;
  const stuck = minutes !== null && minutes >= STUCK_AFTER_MINUTES;

  return (
    // Doc 05 §6: never colour alone. The amber is reinforced by the "stuck"
    // badge and by the duration itself being on screen.
    <Card tone={stuck ? "attention" : "default"}>
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium">{picker.fullName}</span>
        <span className="text-meta text-neutral-500">
          {picker.team === "oils" ? t("pickers.teamOils") : t("pickers.teamParts")}
        </span>
      </div>

      {held ? (
        <div className="mt-3 flex flex-col gap-1.5">
          <span className="line-clamp-2 text-body text-neutral-700">{held.itemName}</span>
          <span className="text-meta text-neutral-500">
            {held.orderNumber} · {held.qtyPicked} {t("common.of")} {held.qtyRequired}
          </span>
          <span className="flex items-center gap-2">
            {/*
              Held is not a warning; stuck is.

              Both of these were amber — `mine` and `warning` are the same
              colour in `Badge` — so a position held two minutes and one held
              twenty looked identical and only the word changed. Doc 05 §3.3
              puts the signal at fifteen minutes, and this is what gives it
              somewhere to escalate from: somebody holding their work is
              information, and it turns into a decision at the quarter hour.

              Doc 05 §2.2's "yellow = mine" is the picker's own vocabulary, on
              the picker's own screen. This is a manager looking at somebody
              else's work.
            */}
            <Badge tone={stuck ? "warning" : "locked"}>
              {stuck ? t("manager.stuck") : t("manager.holding")}
            </Badge>
            <span className="text-meta text-neutral-600">
              {formatDuration(held.claimedAt, {
                minute: t("common.minute"),
                hour: t("common.hour"),
              })}
            </span>
          </span>
        </div>
      ) : (
        <p className="mt-3 text-body text-neutral-500">{t("manager.free")}</p>
      )}
    </Card>
  );
}

// --------------------------------------------------------------------------
// 2. Order flow · 3. Needs attention · 4. System health
// --------------------------------------------------------------------------

function OrderFlow({ orders }: { orders: Dashboard["orders"] }) {
  const t = useT();
  return (
    <Section title={t("manager.orderFlow")}>
      {/* The day's shape, at the size a number deserves. These were three
          14 px rows in a definition list, the same weight as their own labels
          — a manager had to read the column to find out how the day was
          going, rather than glance at it. */}
      <Card>
        <div className="grid grid-cols-3 gap-4">
          <Stat label={t("manager.activeOrders")} value={orders.active} href="/orders" />
          <Stat label={t("manager.completedToday")} value={orders.completedToday} />
          <Stat label={t("manager.unassigned")} value={orders.unassigned} />
        </div>
      </Card>
    </Section>
  );
}

/**
 * One figure, big enough to read across a desk.
 *
 * `tabular-nums` so a count ticking from 9 to 10 does not shift its own label,
 * which on a screen polled every three seconds happens while somebody is
 * looking at it.
 */
function Stat({
  label,
  value,
  href,
  tone = "default",
}: {
  label: string;
  value: number;
  href?: string;
  tone?: "default" | "attention";
}) {
  const body = (
    <>
      <span
        className={[
          "font-display text-display leading-none font-bold tabular-nums",
          /*
             One colour, chosen once. This was two utilities stacked — a tone
             colour and then `text-neutral-300` when the value was zero — and
             two `text-*` utilities have the same specificity, so the string
             order here decided nothing. **Tailwind's emission order did**, and
             it split the behaviour down the middle:

               text-neutral-900  + text-neutral-300  → neutral-900 won
               text-attention-700 + text-neutral-300 → neutral-300 won

             So the grey-out silently did nothing on an ordinary count, and did
             apply on an amber one — 32 px at **1.48:1**, on the tile whose zero
             is the good news a manager most wants to read at a glance. Exactly
             backwards, and invisible to review because the class string says
             the right thing.

             `neutral-500` rather than `neutral-300` for the zero: it is 5.10:1,
             plainly subordinate to the ink without being a number nobody can
             read. A count of nothing is still a count.
          */
          value === 0
            ? "text-neutral-500"
            : tone === "attention"
              ? "text-attention-700"
              : "text-neutral-900",
        ].join(" ")}
      >
        {value}
      </span>
      <span className="text-meta leading-tight text-neutral-500">{label}</span>
    </>
  );

  if (!href) return <span className="flex flex-col gap-1.5">{body}</span>;

  return (
    <Link
      href={href}
      className="-m-1 flex flex-col gap-1.5 rounded-[var(--radius-control)] p-1 hover:bg-neutral-100 focus-visible:bg-neutral-100"
    >
      {body}
    </Link>
  );
}

function NeedsAttention({
  issues,
  attention,
}: {
  issues: Dashboard["issues"];
  attention: Dashboard["attention"];
}) {
  const t = useT();

  /**
   * Every count that has somewhere to go, goes there.
   *
   * This column named seven things a manager has to act on and offered no way
   * to reach any of them: "no barcode — 2" and then a hunt through the
   * catalogue for which two. A number you cannot follow is a number you
   * eventually stop reading.
   *
   * **The open issues are split into their two queues**, because doc 05 §3.2
   * already made that argument about the sidebar — one entry with a combined
   * count does not tell a manager which of the two to open — and a combined
   * count that *links* somewhere would have to guess.
   *
   * Three rows keep no link on purpose, and they are the three that are not
   * queues. See the comments on each.
   */
  const rows: ReadonlyArray<{ label: string; value: number; href?: string }> = [
    { label: t("issues.notFound"), value: issues.openNotFound, href: "/issues/not-found" },
    {
      label: t("issues.insufficient"),
      value: issues.openInsufficient,
      href: "/issues/insufficient",
    },
    // Forwarded is a state, not a queue: those rows sit in both lists above
    // with a "queued" or "sent to 1C" badge, and there is no screen that is
    // only them. Linking it would have to pick one of the two and be wrong
    // half the time.
    { label: t("manager.forwardedIssues"), value: issues.forwarded },
    { label: t("manager.flawedAwaiting"), value: attention.flawedAwaitingWriteOff, href: "/flawed" },
    // Risk R-10: this one blocks a picker the instant the article is ordered.
    {
      label: t("manager.noBarcode"),
      value: attention.articlesWithoutBarcode,
      href: "/catalog/articles?filter=no-barcode",
    },
    {
      label: t("manager.unreviewed"),
      value: attention.articlesUnreviewed,
      href: "/catalog/articles?filter=unreviewed",
    },
    // BR-88, and it is not like the others: nothing here is waiting to be
    // done. It is a number that should stay near zero, shown because a day of
    // them means the scanner, the labels or the catalogue is failing and
    // somebody is working around it one phone call at a time. Unwatched, that
    // is how "just ring the manager" quietly becomes the process.
    { label: t("manager.manuallyCompletedToday"), value: attention.manuallyCompletedToday },
    // BR-06, and the same shape as the line above: not a queue to empty, a
    // number that should stay at zero. A position pickers keep taking and
    // putting back is usually the *item* rather than the person — mislabelled,
    // out of reach, or not where the system thinks it is.
    { label: t("manager.repeatedlyDropped"), value: attention.positionsRepeatedlyDropped },
  ];

  /**
   * Only what is actually outstanding, and the rest said in one line.
   *
   * Seven rows were drawn whatever they held, so the usual reading was six
   * greyed zeros and one number — a column of nothing, with the one thing
   * needing a decision the same size as its neighbours. Scanning cost was the
   * whole problem, and this is doc 05 §3.3's "needs attention" doing what its
   * own heading says.
   */
  const outstanding = rows.filter((row) => row.value > 0);
  const clear = rows.length - outstanding.length;

  return (
    <Section title={t("manager.needsAttention")}>
      <Card tone={outstanding.length > 0 ? "attention" : "default"}>
        {outstanding.length === 0 ? (
          <p className="flex items-center gap-2 text-body text-done-700">
            <Icon name="done" />
            {t("manager.allClear")}
          </p>
        ) : (
          <div className="flex flex-col gap-4">
            <div className="grid grid-cols-2 gap-4">
              {outstanding.map((row) => (
                <Stat
                  key={row.label}
                  label={row.label}
                  value={row.value}
                  href={row.href}
                  tone="attention"
                />
              ))}
            </div>
            {/* The zeros still get said, because "nothing else is waiting" is
                information — it is just not worth seven lines of it. */}
            {clear > 0 ? (
              <p className="text-meta text-neutral-500">
                {t("manager.otherwiseClear", { count: clear })}
              </p>
            ) : null}
          </div>
        )}
      </Card>
    </Section>
  );
}

function SystemHealth({ outbox }: { outbox: Dashboard["outbox"] }) {
  const t = useT();

  // Risk R-9. The WMS sends its events to 1C (`sync_1c`), so a few waiting for
  // a moment is routine. What is not routine is the *oldest* one sitting there:
  // 1C is unreachable or refusing it, and everything behind it waits.
  // `OUTBOX_ALERT_MINUTES` on the server is 30.
  const stalledMinutes = minutesSince(outbox.oldestPendingAt);
  const silent = stalledMinutes !== null && stalledMinutes >= 30;

  return (
    <Section title={t("manager.systemHealth")}>
      {/* The alarm itself is lifted to the top of the page — see `OneCAlarm`.
          It used to live down here, 14 px at the foot of the third column, for
          the one condition on this screen that means work is silently piling
          up. What stays is the detail behind it. */}
      <Card tone={silent ? "attention" : "default"}>
        <div className="flex items-baseline justify-between gap-4">
          <Stat label={t("manager.outboxPending")} value={outbox.pending} />
          {outbox.oldestPendingAt ? (
            <span className="flex flex-col items-end gap-1.5">
              <span className="font-display text-title leading-none font-bold tabular-nums">
                {formatTime(outbox.oldestPendingAt)}
              </span>
              <span className="text-meta leading-tight text-neutral-500">
                {t("manager.oldestPending")}
              </span>
            </span>
          ) : null}
        </div>
      </Card>
    </Section>
  );
}

/**
 * 1C is not accepting events. Risk R-9, and the only thing on this screen that
 * is an alarm rather than a figure.
 *
 * Full width and above everything, because it was a 14 px line at the bottom
 * of the right-hand column — the least prominent thing on a dashboard, for the
 * condition where every event the warehouse produces is queueing up unread.
 */
function OneCAlarm({ outbox }: { outbox: Dashboard["outbox"] }) {
  const t = useT();
  const stalled = minutesSince(outbox.oldestPendingAt);
  if (stalled === null || stalled < 30) return null;

  return (
    <p
      role="alert"
      className="flex items-center gap-2.5 rounded-[var(--radius-surface)] border border-red-200 bg-red-50 px-4 py-3 font-medium text-red-800"
    >
      <Icon name="blocked" />
      {t("manager.oneCSilent")}
    </p>
  );
}

// --------------------------------------------------------------------------

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      {/*
        `uppercase` and `tracking-wide` are gone.

        Measured against the running app: the transform shouts in English —
        NEEDS ATTENTION — and does nothing at all to Mkhedruli, so one rule
        produced two different designs. Letter-spacing works against a script
        that is not drawn for it either. Weight and colour carry the heading in
        both languages instead.
      */}
      <h2 className="mb-3 font-display text-heading font-bold text-neutral-900">{title}</h2>
      {children}
    </section>
  );
}
