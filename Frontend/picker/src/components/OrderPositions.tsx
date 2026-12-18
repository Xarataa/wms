"use client";

/**
 * One order, and the positions in it. Doc 05 §2.6.
 *
 * Rows, not a table — doc 05 §2.2 rules out anything a picker has to scroll
 * sideways while holding a bottle.
 *
 * Three rules decide what each row looks like, and all three are decided by the
 * server rather than here:
 *
 * - **BR-01: a position somebody else holds stays visible, with their name.**
 *   Hiding it would read as data loss, and a picker who cannot see that a
 *   colleague already has the item goes looking for it.
 * - **BR-02: while this picker holds anything, nothing else is claimable.** The
 *   server refuses, and the lock banner above this screen explains why — so a
 *   greyed-out row here is never the only account of what is happening.
 * - **BR-61: a product with no barcode cannot be picked at all.** The row says
 *   so in words rather than simply refusing, because "no barcode" is a
 *   catalogue problem a manager has already been told about, not the picker's
 *   mistake.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, claimPosition, getOrder, releasePosition } from "@wms/shared/api";
import type { MessageKey } from "@wms/shared/i18n";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { PositionRow } from "@wms/shared/types";
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Icon,
  Spinner,
  usePollInterval,
} from "@wms/shared/ui";
import Link from "next/link";
import { useState } from "react";

import { CollectionSheet } from "@/components/CollectionSheet";
import { ME_QUERY_KEY, POLL_INTERVAL_MS, useSession } from "@/lib/session";

/**
 * Every position status gets a label, and the type is a union so leaving one
 * out fails the build.
 *
 * This exact lookup is where the manager app once shipped `blocked_not_found`
 * to a Georgian manager's screen: the map was keyed off the discrepancy-type
 * enum rather than the position-status one, and a loose `string` accepted it.
 */
const STATUS: Record<
  PositionRow["status"],
  { key: MessageKey; tone: "neutral" | "mine" | "locked" | "done" | "warning" }
> = {
  vacant: { key: "position.vacant", tone: "neutral" },
  pending: { key: "position.pending", tone: "mine" },
  completed: { key: "position.completed", tone: "done" },
  blocked_not_found: { key: "position.blockedNotFound", tone: "warning" },
  blocked_short: { key: "position.blockedShort", tone: "warning" },
  return_to_shelf: { key: "position.returnToShelf", tone: "warning" },
  returned: { key: "position.returned", tone: "neutral" },
};

const DEPARTMENT: Record<PositionRow["department"], MessageKey> = {
  oils: "pickers.teamOils",
  parts: "pickers.teamParts",
  both: "catalog.both",
};

function PositionCard({
  position,
  isMine,
  busy,
  onClaim,
  onRelease,
  onCollect,
}: {
  position: PositionRow;
  isMine: boolean;
  busy: boolean;
  onClaim: () => void;
  onRelease: () => void;
  onCollect: () => void;
}) {
  const t = useT();
  const status = STATUS[position.status];

  return (
    /*
     * `Card`, and the yellow is `attention` now rather than stock amber.
     *
     * Doc 05 §2.2's vocabulary is unchanged — yellow is mine, grey and a lock
     * is somebody else's — and doc 08 §2 gives that yellow one job everywhere
     * in both applications: a person owes a decision. On this row the person is
     * the picker reading it, and the decision is finish it or report it.
     */
    <Card as="article" tone={isMine ? "attention" : "default"}>
      {/* Doc 05 §2.2: the item name is the glanceable thing, at least 20 px —
          which is what `title` is. It is what the picker matches against a
          label on a shelf, so doc 08 §2 puts the serif on it. */}
      <p className="font-display text-title font-semibold">{position.itemName}</p>

      <div className="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-body text-neutral-600">
        {/* BR-90: the brand, then the article. Two manufacturers stamp the same
            part number, so the number on its own does not tell a picker which
            box on the shelf is the right one. */}
        {position.brand ? <span className="font-medium">{position.brand}</span> : null}
        <span className="tabular-nums">{position.article}</span>
        <span aria-hidden className="text-neutral-400">
          ·
        </span>
        <span>{t(DEPARTMENT[position.department])}</span>
      </div>

      <div className="mt-3 flex items-center justify-between gap-3">
        {/*
          The quantity sits level with the item name rather than above it.

          Doc 05 §2.2 makes the quantity the largest element **on the scan
          screen**, where it is the whole job. Here the picker is choosing which
          row to take, and the thing they are choosing by is the name. Both at
          `title` says they matter equally, which on this screen they do.
        */}
        <span className="text-title font-semibold tabular-nums">
          {position.qtyRequired}{" "}
          <span className="text-body font-normal text-neutral-500">
            {t("common.units", { count: position.qtyRequired })}
          </span>
        </span>
        <Badge tone={status.tone}>{t(status.key)}</Badge>
      </div>

      {/* BR-61. Said in words, and deliberately not as a disabled button with no
          explanation: the picker has done nothing wrong and there is nothing
          they can do about it from here. */}
      {!position.hasBarcodes ? (
        <p className="mt-3 rounded-[var(--radius-control)] bg-neutral-100 px-3 py-2 text-body text-neutral-700">
          {t("position.noBarcode")}
        </p>
      ) : null}

      {/* BR-01: whoever holds it is named, and doc 05 §2.2 pairs that name with
          a lock. A drawn one — this was a `🔒` character, which is exactly the
          emoji the order cards gave up a commit earlier. */}
      {position.holderName && !isMine ? (
        <p className="mt-3 flex items-center gap-2 text-body-lg text-neutral-700">
          <Icon name="lock" />
          {t("position.heldBy", { name: position.holderName })}
        </p>
      ) : null}

      {isMine ? (
        <div className="mt-3 flex flex-col gap-2">
          {/* The way on. Releasing sits underneath it and quieter, because
              finishing the job is the expected move and giving it back is the
              exception (BR-06). */}
          <Button prominent onClick={onCollect} fullWidth>
            {t("lock.continue")}
          </Button>
          <Button variant="secondary" busy={busy} onClick={onRelease} fullWidth>
            {t("position.release")}
          </Button>
        </div>
      ) : position.claimable ? (

        // Doc 05 §2.2: the primary action, at least 72 px.
        <div className="mt-3">
          <Button prominent busy={busy} onClick={onClaim} fullWidth>
            {t("position.start")}
          </Button>
        </div>
      ) : null}
    </Card>
  );
}

export function OrderPositions({ orderId, view }: { orderId: number; view: "team" | "all" }) {
  const t = useT();
  const { language } = useLanguage();
  const { heldPosition } = useSession();
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  /**
   * Releasing asks first, and the question is not "are you sure".
   *
   * Unlike a shortage or a not-found report (BR-75), releasing does **not**
   * cancel the units already scanned — they are physically off the shelf, and
   * the count stays so the next picker carries on from where this one stopped.
   * That is only true if the picker leaves those units with the order, so the
   * dialog says so. Silently putting the position back would send the next
   * person looking for seven bottles while five sit on somebody's trolley.
   *
   * Decided with the user, against the two alternatives: cancelling the scans
   * (safe, but throws away real work) and refusing to release once scanning has
   * started (removes the ambiguity, and strands anyone called away).
   */
  const [confirming, setConfirming] = useState<PositionRow | null>(null);
  /**
   * Doc 05 §2.7: the collection sheet opens on claim.
   *
   * It is a screen rather than a route, because closing it must leave the
   * picker exactly where they were — still holding the position (BR-02), lock
   * banner still up. A back button that released the position would be a very
   * expensive misreading of "close".
   */
  const [collecting, setCollecting] = useState<PositionRow | null>(null);
  /**
   * The sheet is closing itself, having finished.
   *
   * Completing a position or reporting a discrepancy releases the picker, so
   * `heldPosition` goes null immediately — and without this the sheet would be
   * unmounted by its own success, taking the confirmation flash with it. A
   * position taken away *without* this set is a manager's force-release (BR-06),
   * and that must close the sheet at once.
   */
  const [finishing, setFinishing] = useState(false);

  const order = useQuery({
    queryKey: ["order", orderId, view],
    queryFn: ({ signal }) => getOrder(orderId, view, signal),
    refetchInterval: usePollInterval(POLL_INTERVAL_MS),
  });

  /**
   * After either action, both the order and `/me` are re-read.
   *
   * `/me` is what the lock banner is built from (doc 05 §4), and the order is
   * what this screen is built from. Refreshing only one of them would leave the
   * two halves of the same screen disagreeing about the same position for up to
   * three seconds.
   */
  const settle = async () => {
    setProblem(null);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["order", orderId] }),
      queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
    ]);
  };

  const fail = (error: unknown) =>
    setProblem(error instanceof ApiError ? error.text(language) : t("network.failed"));

  const claim = useMutation({
    mutationFn: (position: PositionRow) => claimPosition(position.id),
    // The second argument is what was passed to `mutate`, which is how the row
    // that was tapped reaches here — the claim response carries ids and
    // quantities but no item name, and the sheet needs one for its header.
    onSuccess: async (_result, position) => {
      await settle();
      // Doc 05 §2.7: claiming *is* starting to collect. Making the picker tap a
      // second time would be a step that exists only because the code is in two
      // pieces.
      setFinishing(false);
      setCollecting(position);
    },
    onError: fail,
  });

  const release = useMutation({
    mutationFn: releasePosition,
    onSuccess: async () => {
      setConfirming(null);
      await settle();
    },
    onError: (error: unknown) => {
      setConfirming(null);
      fail(error);
    },
  });

  const busy = claim.isPending || release.isPending;

  if (order.isPending) {
    return (
      <div className="flex justify-center py-16">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  if (order.isError) {
    return (
      <div className="rounded-[var(--radius-surface)] border border-red-300 bg-white p-6 text-center">
        <p className="text-body-lg text-red-700">
          {order.error instanceof ApiError ? order.error.text(language) : t("network.failed")}
        </p>
      </div>
    );
  }

  const detail = order.data;
  const groupedWith = detail.groupOrderNumbers.filter((n) => n !== detail.orderNumber);

  return (
    <div>
      {/* Sized from the density token like every other control rather than from
          a `min-h-14` typed here, so doc 05 §2.2's 56 px floor is the
          application's property and not this line's. */}
      <Link
        href="/orders"
        className="inline-flex min-h-[var(--control-h)] items-center gap-2 text-body-lg text-neutral-600"
      >
        <Icon name="back" />
        {t("common.back")}
      </Link>

      <header className="mt-1">
        <p className="text-label text-neutral-500 tabular-nums">{detail.orderNumber}</p>
        {/* BR-38: the name goes on the goods, so it is the heading — and being
            the page title, it is the one place on this screen `display` and the
            serif both belong (doc 08 §2). */}
        <h1 className="font-display text-display font-semibold">{detail.customerName}</h1>

        <p className="mt-2 flex flex-wrap items-center gap-2 text-body text-neutral-600">
          {detail.channel === "distributor" ? (
            <span className="inline-flex items-center gap-1">
              <Icon name="driver" />
              {detail.driverName ?? t("orders.distributor")}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              <Icon name="shop" />
              {t("orders.shop")}
            </span>
          )}
          {groupedWith.length > 0 ? (
            /* Complete here, and wrapping so that it can be. This is the
               screen the card's capped chip defers to, so truncating again
               would leave the full BR-11 group readable nowhere on the phone.
               `wrap` is the escape hatch for exactly this shape — see
               `BadgeProps.wrap`. */
            <Badge tone="neutral" icon={<Icon name="group" />} wrap>
              {t("orders.groupedWithOthers", { numbers: groupedWith.join(", ") })}
            </Badge>
          ) : null}
        </p>

        {/* BR-41: 1C's comment is shown and never acted on. It carries things
            like an agreed price, which is the customer's business and not a
            picking instruction. */}
        {detail.comment ? (
          <p className="mt-3 rounded-[var(--radius-control)] bg-neutral-100 px-3 py-2 text-body text-neutral-700">
            {detail.comment}
          </p>
        ) : null}
      </header>

      {problem ? (
        <p className="mt-4 rounded-[var(--radius-control)] border border-red-300 bg-red-50 px-3 py-3 text-body-lg text-red-700">
          {problem}
        </p>
      ) : null}

      <div className="mt-5 flex flex-col gap-3">
        {detail.positions.length === 0 ? (
          <EmptyState message={t("orders.noPositions")} />
        ) : (
          detail.positions.map((position) => (
            <PositionCard
              key={position.id}
              position={position}
              isMine={heldPosition?.positionId === position.id}
              busy={busy}
              onClaim={() => claim.mutate(position)}
              onRelease={() => setConfirming(position)}
              onCollect={() => {
                setFinishing(false);
                setCollecting(position);
              }}
            />
          ))
        )}
      </div>

      {/*
        BR-47's other half, and BR-48's point.

        The rows above are this picker's department only — that is the rule, and
        showing another team's items here gave them things they could neither
        act on nor had asked to see. But the count has to stay, because BR-48
        makes order completion depend on **every** department: a picker who
        finishes their own two items and sees nothing else would reasonably
        conclude the order can go out of the door.
      */}
      {detail.otherDepartmentItems > 0 ? (
        <div className="mt-4 rounded-[var(--radius-surface)] bg-neutral-100 px-4 py-3">
          <p className="text-body-lg font-medium text-neutral-800">
            {t("position.otherDepartmentItems", { count: detail.otherDepartmentItems })}
          </p>
          <p className="mt-1 text-body text-neutral-600">{t("position.orderNeedsBoth")}</p>
        </div>
      ) : null}

      {/* Still driven by `heldPosition`, so a manager's force-release (BR-06)
          closes this within one poll rather than leaving a picker scanning into
          a position that is not theirs any more — but not while the sheet is
          finishing under its own steam, which also clears the held position and
          would otherwise destroy the confirmation it is in the middle of
          showing. `collecting` carries the row itself so the header still has a
          name once the held position has gone. */}
      {collecting && (heldPosition || finishing) ? (
        <CollectionSheet
          held={
            heldPosition ?? {
              positionId: collecting.id,
              orderId: detail.id,
              orderNumber: detail.orderNumber,
              itemName: collecting.itemName,
              // BR-90: carried through, so the header of a sheet that is
              // finishing under its own steam still names the manufacturer.
              key: collecting.key,
              brand: collecting.brand,
              article: collecting.article,
              qtyRequired: collecting.qtyRequired,
              qtyPicked: collecting.qtyPicked,
            }
          }
          onFinishing={() => setFinishing(true)}
          onClose={() => {
            setCollecting(null);
            setFinishing(false);
          }}
        />
      ) : null}

      {/*
        `ConfirmDialog` rather than a `Modal` with two buttons under it.

        Doc 08 §3.5 lists the hand-rolled ones left to migrate, and this is the
        picker's. It is not a behaviour change — the same question, the same two
        buttons — but it stops this screen from being a fourth place that
        decides for itself what a confirmation looks like, and the component
        carries the rule about when one is owed.

        Not `destructive`: releasing gives the position back and nothing is
        lost. The scanned units stay counted, which is what the body text is
        about, and dressing that in red would teach a picker to hesitate over
        the safe way out of a job they cannot finish.
      */}
      <ConfirmDialog
        open={confirming !== null}
        onClose={() => setConfirming(null)}
        title={t("position.releaseTitle")}
        confirmLabel={t("position.release")}
        cancelLabel={t("common.cancel")}
        busy={release.isPending}
        onConfirm={() => confirming && release.mutate(confirming.id)}
      >
        {confirming ? (
          <div className="flex flex-col gap-3">
            <p className="text-body-lg font-semibold text-neutral-900">{confirming.itemName}</p>
            <p className="text-body-lg">
              {confirming.qtyPicked > 0
                ? // The instruction that keeps the count honest. The units are
                  // already off the shelf and they stay counted, so they have to
                  // stay with the order.
                  t("position.releaseWithScans", { count: confirming.qtyPicked })
                : t("position.releasePlain")}
            </p>
          </div>
        ) : null}
      </ConfirmDialog>
    </div>
  );
}
