"use client";

/**
 * One order on the picker's list. Doc 05 §2.5.
 *
 * What the layout is arguing about:
 *
 * - **The customer's name is the biggest thing on the card**, above the order
 *   number, because BR-38 has the picker write it on the goods. The number is
 *   what a manager quotes down the phone; the name is what the job actually is,
 *   and the type scale now says so — the name is `title`, the number is
 *   `label`, and the card no longer renders the two at almost the same size.
 * - **The progress is this picker's own share** (BR-48), not the order's. An
 *   order can be finished for the oils team while half of it is still waiting
 *   on parts, and showing the whole order's progress would tell a picker they
 *   were behind on work that is not theirs.
 * - **A grouped order names the others** (BR-11). Grouping is presentational —
 *   one trip for the picker, separate orders to the system — so the numbers stay
 *   visible rather than being merged away.
 */

import type { MessageKey } from "@wms/shared/i18n";
import { useT } from "@wms/shared/i18n/provider";
import { formatDate, formatTime, isToday } from "@wms/shared/lib";
import { Badge, Card, Icon } from "@wms/shared/ui";
import type { IconName } from "@wms/shared/ui";
import type { OrderCard as OrderCardData, Priority } from "@wms/shared/types";

/**
 * Doc 05 §2.2: never colour alone, and this is where it matters most — an
 * urgent order that reads as ordinary is work done in the wrong order.
 *
 * Three cases, not two. The manager's control offers normal and urgent, but
 * `high` exists in the data and BR-71 sorts by it, so a card has to render it.
 * The type is a union rather than a string, which is what makes leaving one out
 * a build failure instead of a blank space on a phone.
 */
const PRIORITY: Record<
  Priority,
  { key: MessageKey; tone: "urgent" | "warning"; icon: IconName } | null
> =
  {
    // Two chevrons against high's one, so the pair reads as a scale. `IconName`
    // rather than `string`: a mark that does not exist is now a build failure
    // instead of a blank space on a phone.
    urgent: { key: "orders.priorityUrgent", tone: "urgent", icon: "urgent" },
    high: { key: "orders.priorityHigh", tone: "warning", icon: "high" },
    // Ordinary work needs no badge. A label on every card is a label nobody
    // reads, and it would leave nothing for urgency to stand out against.
    normal: null,
  };

export function OrderCard({ order, readOnly }: { order: OrderCardData; readOnly: boolean }) {
  const t = useT();

  const priority = PRIORITY[order.priority];

  /**
   * Which figures the counter is about, and it follows the view.
   *
   * BR-48 says a picker's progress counter shows their own team's share, and in
   * the default view that is exactly right — an order finished for oils can
   * still be waiting on parts, and the order's own progress would tell them
   * they were behind on work that is not theirs.
   *
   * In the all-items view it is wrong, and the user caught it: they had asked
   * to see the whole warehouse's work, and an order holding one oils position
   * and two parts ones still read "0 / 1". The counter was describing a slice
   * they had explicitly navigated away from.
   */
  const done = readOnly ? order.positionsCompleted : order.myCompleted;
  const total = readOnly ? order.positionsTotal : order.myPositions;
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  const finished = total > 0 && done === total;

  // BR-55. In the all-items view the picker is looking at another team's work,
  // and the ribbon says so on the cards where that is true. It is deliberately
  // not on every card in the view: an order with four of their own positions is
  // not another department's, and labelling it so would teach them to ignore
  // the ribbon everywhere.
  //
  // Keyed off the team share rather than `total`, which now counts the whole
  // order in this view and would never be zero.
  const otherTeam = readOnly && order.myPositions === 0;

  const groupedWith = order.groupOrderNumbers.filter((number) => number !== order.orderNumber);

  return (
    /*
     * `Card`, where this drew its own shell — and the shell it drew was one of
     * the seven doc 08 collapsed into one: `rounded-xl … ring-1` here against
     * the manager's `rounded-lg … border`, for no reason either side could name.
     *
     * Another department's order is `muted` rather than the default card held
     * at `opacity-60`. Same intent, and the opacity was quietly costing
     * contrast — measured in the browser rather than guessed at, per doc 06
     * §11: `neutral-600` at 60% over white composites to `#979797`, which is
     * **2.92:1**. Doc 05 §6 asks for 4.5, so the read-only view was failing it
     * on every card in it. The same text on `muted`'s `neutral-50` is 7.49:1.
     */
    <Card as="article" tone={otherTeam ? "muted" : "default"}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {priority ? (
            <Badge tone={priority.tone} icon={<Icon name={priority.icon} />}>
              {t(priority.key)}
            </Badge>
          ) : null}
          <span className="text-label font-medium text-neutral-500 tabular-nums">
            {order.orderNumber}
          </span>
        </div>

        {total > 0 ? (
          <span
            className={[
              "shrink-0 text-body-lg font-semibold tabular-nums",
              finished ? "text-done-700" : "text-neutral-900",
            ].join(" ")}
          >
            {done} {t("common.of")} {total}
          </span>
        ) : null}
      </div>

      {/* BR-38: the name the picker writes on the goods. Doc 05 §2.2 asks for at
          least 20 px on the thing being identified, which is what `title` is,
          and doc 08 §2 puts the serif on exactly this — the name of the thing
          the card is about. */}
      <p className="mt-2 font-display text-title font-semibold">{order.customerName}</p>

      {total > 0 ? (
        <div
          className="mt-3 h-2 overflow-hidden rounded-full bg-neutral-200"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className={`h-full rounded-full ${finished ? "bg-done-600" : "bg-neutral-900"}`}
            style={{ width: `${percent}%` }}
          />
        </div>
      ) : null}

      <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-body text-neutral-600">
        {/* BR-07: a driver's name means it goes on a van; no driver means the
            shop counter. Which one changes where the picker puts the goods. */}
        {order.channel === "distributor" ? (
          <span className="inline-flex items-center gap-1">
            <Icon name="driver" />
            {order.driverName ?? t("orders.distributor")}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1">
            <Icon name="shop" />
            {t("orders.shop")}
          </span>
        )}

        {/* BR-47: the hint that the order is not done just because this team's
            share is. Without it a picker finishes their two items and reasonably
            assumes the order can go out.

            Not in the all-items view, where the counter above already covers
            every position and "+2 other" would be counting them twice. */}
        {!readOnly && order.otherDepartmentItems > 0 ? (
          <>
            <span aria-hidden className="text-neutral-400">
              ·
            </span>
            <span>{t("orders.otherItems", { count: order.otherDepartmentItems })}</span>
          </>
        ) : null}

        <span aria-hidden className="text-neutral-400">
          ·
        </span>
        {/*
          A time alone is only unambiguous on the day it happened.

          BR-71 sorts oldest first, so the card at the top of the list is the
          one most likely to have been waiting since another day — and "14:42"
          on it reads as this morning. Found by driving the screen against real
          seeded data: every order on it was one to three days old and the list
          said nothing about that at all. So a date replaces the time once the
          order is no longer today's, which is also the moment it stops being a
          detail and starts being the point.
        */}
        {isToday(order.receivedAt) ? (
          <span className="tabular-nums">{formatTime(order.receivedAt)}</span>
        ) : (
          <span className="font-medium text-attention-700 tabular-nums">
            {formatDate(order.receivedAt)}
          </span>
        )}
      </p>

      {(groupedWith.length > 0 || otherTeam) && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {groupedWith.length > 0 ? (
            /* Capped, and the cap is load-bearing rather than tidiness.
               `Badge` is `whitespace-nowrap`, so an uncapped list does not
               clip — it makes the card wider than the phone. Seven grouped
               orders measured a 399 px page inside a 375 px viewport, which
               scrolled the whole app sideways and carried the fixed bottom
               navigation with it: the fifth tab sat off the screen.

               Two, matching the manager's list (`orders/page.tsx`), so the
               same group reads the same in both applications. The full list
               is a tap away on the detail screen and is what `title` carries
               here — which is the use `BadgeProps.title` was written for. */
            <Badge
              tone="neutral"
              icon={<Icon name="group" />}
              title={groupedWith.join(", ")}
            >
              {t("orders.groupedWithOthers", { numbers: groupedWith.slice(0, 2).join(", ") })}
              {groupedWith.length > 2
                ? ` ${t("orders.andMore", { count: groupedWith.length - 2 })}`
                : ""}
            </Badge>
          ) : null}
          {/* Doc 05 §2.2: grey and a lock is somebody else's, where yellow is
              your own. The lock was the half of that pairing this card never
              drew. */}
          {otherTeam ? (
            <Badge tone="locked" icon={<Icon name="lock" />}>
              {t("orders.otherDepartment")}
            </Badge>
          ) : null}
        </div>
      )}
    </Card>
  );
}
