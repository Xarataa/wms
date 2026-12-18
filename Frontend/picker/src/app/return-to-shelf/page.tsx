"use client";

/**
 * Putting units back. Doc 05 §2.9, BR-19, BR-49, BR-75.
 *
 * This is the other end of BR-75, and the reason it exists at all: reporting a
 * shortage on a partly scanned position **voids the scans**, and those units are
 * already off the shelf and on somebody's trolley. Without a task they stay
 * there, counted by nobody and standing in the wrong place.
 *
 * Two rules shape the whole screen and both are absences:
 *
 * - **No team filter** (BR-49). A bottle in the wrong place is a problem for
 *   whoever walks past it, and making it wait for the oils picker to come back
 *   from lunch is how it stays there all day. This is the one list in the app
 *   that is deliberately not routed by department.
 * - **No scanning** (BR-19). The units were counted when they were picked; this
 *   is a physical chore, not a stock movement, and a scan to confirm putting a
 *   bottle back would be ceremony with nothing behind it.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, completeReturnTask, listReturnTasks } from "@wms/shared/api";
import type { MessageKey } from "@wms/shared/i18n";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatTime } from "@wms/shared/lib";
import type { ReturnTaskReason } from "@wms/shared/types";
import { Button, Card, EmptyState, skeletonBar, usePollInterval } from "@wms/shared/ui";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";
import { POLL_INTERVAL_MS } from "@/lib/session";

/**
 * Why these units are loose, in words rather than an identifier.
 *
 * Not always 1C changing its mind any more: two of these come from a manager
 * clearing a flawed report (BR-93), and one from a customer at the counter
 * (BR-26). What every row has in common is only that the units are off a shelf
 * and need putting back.
 *
 * Caught while driving this screen: the raw `qty_reduced` was rendering
 * straight to the picker. The type is a union so a missing case fails the
 * build, and the Georgian is taken verbatim from the backend's own
 * `ReturnReason` enum, which a Georgian speaker wrote (doc 06 §8).
 */
const REASON: Record<ReturnTaskReason, MessageKey> = {
  line_removed: "returnToShelf.lineRemoved",
  qty_reduced: "returnToShelf.qtyReduced",
  order_deleted: "returnToShelf.orderDeleted",
  // BR-26, and the only one that did not come from 1C changing its mind: a
  // customer handed a sellable bottle back over the counter and it needs
  // carrying to a shelf. Adding this to the enum broke the build here until it
  // was handled, which is what the union is for.
  good_return: "returns.customerReturn",
  // BR-93, and **one sentence for two reasons on purpose.** A manager looked at
  // something a picker had reported as damaged and found it fine; the unit is
  // wherever damaged goods are kept, not at the counter, and saying so is what
  // tells the picker where to go and find it.
  //
  // What the two values differ over is invisible from here: a cleared customer
  // return credits 1C's stock when it is shelved and a cleared shelf-found unit
  // does not, because that one never left 1C's count. The picker carries the
  // same bottle to the same shelf either way, so the screen does not invent a
  // distinction they cannot act on.
  not_flawed_return: "returnToShelf.notFlawed",
  not_flawed_shelf: "returnToShelf.notFlawed",
};

function ReturnToShelfScreen() {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  /** Which row is in flight, so only its own button shows a spinner. */
  const [working, setWorking] = useState<number | null>(null);

  const tasks = useQuery({
    queryKey: ["return-to-shelf"],
    queryFn: ({ signal }) => listReturnTasks(signal),
    // BR-49 makes this a shared list, so two pickers can be looking at it at
    // once and one of them is about to take a row away from the other.
    refetchInterval: usePollInterval(POLL_INTERVAL_MS),
  });

  const complete = useMutation({
    mutationFn: completeReturnTask,
    onSuccess: async () => {
      setProblem(null);
      await queryClient.invalidateQueries({ queryKey: ["return-to-shelf"] });
    },
    onError: (error: unknown) =>
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed")),
    onSettled: () => setWorking(null),
  });

  const rows = tasks.data?.tasks ?? [];

  return (
    <div className="mx-auto max-w-lg p-4">
      <h1 className="font-display text-display font-semibold">{t("returnToShelf.title")}</h1>
      {rows.length > 0 ? (
        <p className="mt-1 text-body text-neutral-600">{t("returnToShelf.hint")}</p>
      ) : null}

      {problem ? (
        <p className="mt-4 rounded-[var(--radius-control)] border border-red-300 bg-red-50 px-3 py-3 text-body-lg text-red-700">
          {problem}
        </p>
      ) : null}

      <div className="mt-5 flex flex-col gap-3">
        {tasks.isPending ? (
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
        ) : rows.length === 0 ? (
          // Doc 05 §2.9's own words. An empty list here is good news, and it
          // should read like good news rather than like a screen that failed.
          <EmptyState message={t("returnToShelf.empty")} />
        ) : (
          rows.map((task) => (
            <Card as="article" key={task.id}>
              {/* Doc 05 §2.2: the item name is what the picker matches against a
                  shelf, so it is the glanceable thing — `title`, in the serif,
                  the same as it is on every other card in this app. */}
              <p className="font-display text-title font-semibold">{task.itemName}</p>

              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-body text-neutral-600">
                {/* BR-90, and doc 08 §3.7 did not list this one: the picker's own
                    screen was printing `FEBI~1234` where every other card in
                    this app shows the brand above the number. */}
                {task.brand ? <span className="font-medium">{task.brand}</span> : null}
                <span className="tabular-nums">{task.article}</span>
                <span aria-hidden className="text-neutral-400">
                  ·
                </span>
                {/* Null for a customer's good return, which has no order
                    behind it. */}
                {task.orderNumber ? (
                  <>
                    <span>{t("returnToShelf.fromOrder", { order: task.orderNumber })}</span>
                    <span aria-hidden className="text-neutral-400">
                      ·
                    </span>
                  </>
                ) : null}
                <span className="tabular-nums">{formatTime(task.createdAt)}</span>
              </div>

              <p className="mt-3 text-title font-semibold tabular-nums">
                {task.qty}{" "}
                <span className="text-body font-normal text-neutral-500">
                  {t("common.units", { count: task.qty })}
                </span>
              </p>

              {/* Why these units are loose in the first place. Never the
                  picker's mistake — 1C changing its mind after the work was
                  done, a customer at the counter, or a manager clearing a
                  flawed report — and the row should not read as though it
                  were. */}
              <p className="mt-2 rounded-[var(--radius-control)] bg-neutral-100 px-3 py-2 text-body text-neutral-700">
                {t(REASON[task.reason])}
              </p>

              {/* BR-19: one button, and no scan behind it. */}
              <div className="mt-4">
                <Button
                  prominent
                  busy={working === task.id && complete.isPending}
                  onClick={() => {
                    setWorking(task.id);
                    complete.mutate(task.id);
                  }}
                  fullWidth
                >
                  {t("returnToShelf.done")}
                </Button>
              </div>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}

export default function ReturnToShelfPage() {
  return (
    <AppShell>
      <ReturnToShelfScreen />
    </AppShell>
  );
}
