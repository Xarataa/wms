"use client";

/**
 * The positions inside one order, expanded under its row. Doc 05 §3.4.
 *
 * This is where **force-release** lives (BR-06) — the manager's answer to the
 * amber card on the dashboard. It returns a held position to the pool and
 * **voids nothing**: whatever was already scanned stays counted, and the picker
 * is notified rather than watching their lock banner vanish with no
 * explanation.
 *
 * It is also where **completing by hand** lives (BR-88) — the answer to a
 * picker standing at a shelf whose product will not scan. That is a narrower
 * case than it sounds: a picker who cannot find the product reports "not
 * found", and one who finds too few reports a shortage, and **neither of those
 * needs a scan**. What had no move left was a damaged label on the right goods
 * in the right quantity.
 *
 * **It is not a quantity override.** No number is typed here or anywhere else;
 * the position closes at the quantity 1C asked for. BR-03 stands — a manager
 * authorises, they do not count.
 *
 * Fetched on expand rather than with the list. Doc 05 §3.4's table can hold 300
 * orders; loading every position for all of them to render eight rows somebody
 * might open is the kind of thing that makes a screen slow for no reason.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, completeByHand, forceRelease, getManagerOrder } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { MessageKey } from "@wms/shared/i18n";
import type { PositionRow } from "@wms/shared/types";
import {
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  Spinner,
  Table,
  Td,
  Th,
  Tr,
  announce,
  inputSurface,
} from "@wms/shared/ui";
import { useState } from "react";

export function OrderPositions({ orderId }: { orderId: number }) {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const detail = useQuery({
    queryKey: ["order", orderId],
    queryFn: ({ signal }) => getManagerOrder(orderId, signal),
  });

  const [completing, setCompleting] = useState<PositionRow | null>(null);
  const [reason, setReason] = useState("");
  /**
   * The position being taken back, held while the manager confirms.
   *
   * **A picker releasing their own position gets a dialog; a manager taking
   * one off them did not.** That is backwards — one is somebody putting down
   * their own work, the other is interrupting a colleague who is mid-aisle
   * holding the goods. The riskier of the two was the unguarded one.
   */
  const [releasing, setReleasing] = useState<PositionRow | null>(null);

  const release = useMutation({
    mutationFn: (positionId: number) => forceRelease(positionId),
    onSuccess: async (_result, positionId) => {
      const position = detail.data?.positions.find((row) => row.id === positionId);
      // BR-06: it voids nothing, and the holder is told. Both are worth saying
      // out loud — a manager who thinks they have just cancelled somebody's
      // scans will go and check.
      announce(t("toast.forceReleased", { name: position?.holderName ?? "" }));
      setReleasing(null);
      await queryClient.invalidateQueries({ queryKey: ["order", orderId] });
      // The dashboard's amber card and the order list's progress both change.
      await queryClient.invalidateQueries({ queryKey: ["manager"] });
    },
  });

  const byHand = useMutation({
    mutationFn: ({ positionId, comment }: { positionId: number; comment: string }) =>
      completeByHand(positionId, comment),
    onSuccess: async () => {
      setCompleting(null);
      setReason("");
      await queryClient.invalidateQueries({ queryKey: ["order", orderId] });
      // The order's progress, and the dashboard's count of these.
      await queryClient.invalidateQueries({ queryKey: ["manager"] });
    },
  });

  if (detail.isPending) return <Spinner label={t("common.loading")} size="sm" />;

  if (detail.isError) {
    return (
      <p className="text-label text-red-700">
        {detail.error instanceof ApiError ? detail.error.text(language) : t("network.failed")}
      </p>
    );
  }

  const failure = release.error ?? byHand.error;

  if (detail.data.positions.length === 0) {
    return <EmptyState message={t("orders.noPositions")} />;
  }

  return (
    <div className="flex flex-col gap-3">
      {failure ? (
        <p className="rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
          {failure instanceof ApiError ? failure.text(language) : t("network.failed")}
        </p>
      ) : null}

      <Table>
        <thead>
          <tr>
            <Th>{t("orders.item")}</Th>
            <Th>{t("catalog.department")}</Th>
            <Th align="right">{t("orders.progress")}</Th>
            <Th>{t("orders.status")}</Th>
            <Th>
              <span className="sr-only">{t("manager.forceRelease")}</span>
            </Th>
          </tr>
        </thead>

        <tbody>
          {detail.data.positions.map((position) => (
            <Tr key={position.id}>
              <Td>
                <span className="flex flex-col">
                  <span>{position.itemName}</span>
                  <span className="text-meta text-neutral-500">
                    {/* BR-90: brand and article, because the article alone is
                        shared between manufacturers. */}
                    {position.brand ? `${position.brand} · ` : ""}
                    {position.article}
                  </span>
                </span>
              </Td>

              <Td muted>
                {position.department === "oils"
                  ? t("pickers.teamOils")
                  : position.department === "parts"
                    ? t("pickers.teamParts")
                    : t("catalog.both")}
              </Td>

              <Td align="right" numeric>
                {position.qtyPicked} {t("common.of")} {position.qtyRequired}
              </Td>

              <Td>
                <PositionStatusBadge position={position} />
              </Td>

              <Td align="right">
                <span className="flex justify-end gap-2">
                  {/* BR-06: only a pending position can be force-released. A
                      completed one has nothing to free, and a vacant one is
                      already free. */}
                  {position.status === "pending" ? (
                    <Button
                      variant="secondary"
                      busy={release.isPending && release.variables === position.id}
                      onClick={() => setReleasing(position)}
                    >
                      {t("manager.forceRelease")}
                    </Button>
                  ) : null}

                  {/* BR-88, offered only where it is the answer: a position
                      still to be collected. Never on one already blocked as
                      not-found or short — those belong to 1C to correct
                      (BR-17), and closing one here would hide a real shortage
                      from the operator who has to fix the order. */}
                  {position.status === "vacant" || position.status === "pending" ? (
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setReason("");
                        byHand.reset();
                        setCompleting(position);
                      }}
                    >
                      {t("manager.completeByHand")}
                    </Button>
                  ) : null}
                </span>
              </Td>
            </Tr>
          ))}
        </tbody>
      </Table>

      {/* BR-06. Not destructive — nothing is voided and the scans are kept —
          so the confirming button stays in the ordinary colour. What it needs
          is a pause, not a warning. */}
      <ConfirmDialog
        open={releasing !== null}
        onClose={() => setReleasing(null)}
        title={t("manager.forceReleaseConfirm", { name: releasing?.holderName ?? "" })}
        confirmLabel={t("manager.forceRelease")}
        cancelLabel={t("common.cancel")}
        busy={release.isPending}
        onConfirm={() => releasing && release.mutate(releasing.id)}
        error={
          release.error instanceof ApiError
            ? release.error.text(language)
            : release.isError
              ? t("network.failed")
              : null
        }
      >
        <p className="font-medium">{releasing?.itemName}</p>
        <p className="mt-2 text-body">
          {t("manager.forceReleaseExplain", { name: releasing?.holderName ?? "" })}
        </p>
      </ConfirmDialog>

      <Modal
        open={completing !== null}
        onClose={() => setCompleting(null)}
        title={t("manager.completeByHand")}
        footer={
          <>
            <Button variant="secondary" onClick={() => setCompleting(null)}>
              {t("common.cancel")}
            </Button>
            <Button
              busy={byHand.isPending}
              // BR-88: the reason is mandatory and the database enforces it too.
              // Disabled rather than refused, so nobody fills in a form that was
              // never going to be accepted.
              disabled={reason.trim() === ""}
              onClick={() =>
                completing && byHand.mutate({ positionId: completing.id, comment: reason })
              }
            >
              {t("manager.completeByHand")}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <p className="font-medium">{completing?.itemName}</p>
          {/* The narrowness is the safeguard, so the dialog states it rather
              than assuming a manager remembers which case is which. */}
          <p className="text-body">{t("manager.completeByHandWhen")}</p>
          <p className="text-body font-medium">
            {t("manager.completeByHandWarning", { qty: completing?.qtyRequired ?? 0 })}
          </p>

          <label className="flex flex-col gap-1.5">
            <span className="text-label font-medium text-neutral-800">
              {t("manager.comment")}
              <span aria-hidden className="ml-0.5 text-red-700">
                *
              </span>
            </span>
            <textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              rows={3}
              className={`px-3 py-2 text-body ${inputSurface}`}
            />
          </label>
        </div>
      </Modal>
    </div>
  );
}

function PositionStatusBadge({ position }: { position: PositionRow }) {
  const t = useT();

  // BR-61: no barcode means the position cannot be picked at all, because
  // BR-03 forbids completing one without a scan. It outranks whatever the
  // status says, since a vacant position nobody can claim looks available.
  if (!position.hasBarcodes) {
    return <Badge tone="warning">{t("catalog.noBarcode")}</Badge>;
  }

  /**
   * Every status a position can hold, keyed by `PositionRow["status"]`.
   *
   * That type is a union generated from Django's `PositionStatus`, so **a
   * status added on the backend fails to compile here**. It used to be
   * `Record<string, ...>` keyed by discrepancy *types* — `not_found` instead of
   * `blocked_not_found` — which compiled happily and rendered the raw
   * identifier to a Georgian manager. Two different enums, similar words, no
   * type to tell them apart.
   */
  const byStatus: Record<
    PositionRow["status"],
    { tone: "neutral" | "mine" | "done" | "warning"; key: MessageKey }
  > = {
    vacant: { tone: "neutral", key: "position.vacant" },
    pending: { tone: "mine", key: "position.pending" },
    completed: { tone: "done", key: "position.completed" },
    // BR-15, BR-18: the picker reported a problem and moved on. The position is
    // blocked until an operator corrects the order in 1C.
    blocked_not_found: { tone: "warning", key: "position.blockedNotFound" },
    blocked_short: { tone: "warning", key: "position.blockedShort" },
    // BR-75: 1C shrank the order below what was already collected, so these
    // units are queued to go back on the shelf.
    return_to_shelf: { tone: "warning", key: "position.returnToShelf" },
    returned: { tone: "neutral", key: "position.returned" },
  };

  const shown = byStatus[position.status];

  return (
    <span className="flex items-center gap-2">
      <Badge tone={shown.tone}>{t(shown.key)}</Badge>
      {/* BR-88. Without this, a position nobody scanned is indistinguishable
          from one that was — which is the only thing that would make the
          override dangerous. The manager's name is on it, and the reason they
          gave is the hover text. */}
      {position.manuallyCompletedBy ? (
        <Badge tone="warning" title={position.manualReason ?? undefined}>
          {t("manager.completedByHandBy", { name: position.manuallyCompletedBy })}
        </Badge>
      ) : null}
      {/* BR-06: how many times a picker has taken this and put it back.
          Shown from two, because one release is a wrong tap on a phone held
          one-handed and two is where a pattern starts. The picker's own app
          deliberately does not draw this — somebody who sees that four
          colleagues have already abandoned an item learns it is not their
          problem, which is the behaviour the number exists to find. */}
      {position.releaseCount >= 2 ? (
        <Badge tone="warning" icon="↩">
          {t("position.dropped", { count: position.releaseCount })}
        </Badge>
      ) : null}
      {/* BR-01: a held position stays visible with the holder's name, so it
          reads as a colleague rather than as data that went missing. */}
      {position.holderName ? (
        <span className="text-meta text-neutral-600">{position.holderName}</span>
      ) : null}
    </span>
  );
}
