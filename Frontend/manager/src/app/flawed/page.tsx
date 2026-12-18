"use client";

/**
 * The flawed-goods register. Doc 05 §3.6, BR-29, BR-30, BR-56, BR-79, BR-93.
 *
 * Cards rather than a table, because the photo **is** the record. BR-29 makes
 * it mandatory for a reason: a written reason alone is one person's word about
 * a bottle nobody else will ever see again.
 *
 * **Write-off is the only disposition, and it is terminal.** There is no
 * vendor-return, repair, or discount-resale — not in this screen, not in the
 * API, and not in the business (D-12). So the confirmation is explicit and the
 * comment is mandatory (BR-56): once it is done, the only remaining record of
 * why is what the manager typed.
 *
 * **The source badge matters more than it looks** (BR-30). A customer return
 * arrived from outside and does not touch stock. Something found damaged on the
 * shelf was already counted as sellable, so writing it off *reduces* what the
 * warehouse thinks it has. Same card, different consequence.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  dismissFlawed,
  flawedPhotoUrl,
  listFlawed,
  writeOffFlawed,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatDateTime } from "@wms/shared/lib";
import type { FlawedItem } from "@wms/shared/types";
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Spinner,
  usePollInterval,
} from "@wms/shared/ui";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";

export default function FlawedPage() {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  // Hidden by default so the list is only what still needs a decision.
  // Both outcomes are covered — a write-off and a dismissal are equally done.
  const [showDecided, setShowDecided] = useState(false);
  const [confirming, setConfirming] = useState<{
    item: FlawedItem;
    outcome: "write_off" | "not_flawed";
  } | null>(null);
  const [comment, setComment] = useState("");

  const register = useQuery({
    queryKey: ["manager", "flawed"],
    queryFn: ({ signal }) => listFlawed(undefined, signal),
    refetchInterval: usePollInterval(10_000),
  });

  const decide = useMutation({
    mutationFn: ({
      id,
      note,
      outcome,
    }: {
      id: number;
      note: string;
      outcome: "write_off" | "not_flawed";
    }) => (outcome === "write_off" ? writeOffFlawed(id, note) : dismissFlawed(id, note)),
    onSuccess: async () => {
      setConfirming(null);
      setComment("");
      // The dashboard's "needs attention" count and the sidebar badge both move.
      await queryClient.invalidateQueries({ queryKey: ["manager"] });
    },
  });

  const items = (register.data?.items ?? []).filter(
    (item) => showDecided || item.status === "recorded",
  );

  return (
    <AppShell>
      <div className="mb-6 flex items-center justify-between">
        <h1 className="font-display text-title font-semibold">{t("flawed.title")}</h1>

        <label className="flex items-center gap-2 text-label text-neutral-600">
          <input
            type="checkbox"
            checked={showDecided}
            onChange={(event) => setShowDecided(event.target.checked)}
            className="size-4"
          />
          {t("flawed.showWrittenOff")}
        </label>
      </div>

      {register.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : register.isError ? (
        <p className="text-red-700">
          {register.error instanceof ApiError
            ? register.error.text(language)
            : t("network.failed")}
        </p>
      ) : items.length === 0 ? (
        <EmptyState message={t("flawed.empty")} />
      ) : (
        <div className="grid grid-cols-2 gap-4">
          {items.map((item) => (
            <FlawedCard
              key={item.id}
              item={item}
              onDecide={(outcome) => {
                setConfirming({ item, outcome });
                setComment("");
              }}
            />
          ))}
        </div>
      )}

      {/*
        Doc 08 §3.5's write-off, off its hand-rolled `Modal`.

        The two outcomes share a dialog because they are the same decision —
        a manager has looked at the item and is saying what it is — and only
        one of them is `destructive`. BR-30 is why: a shelf-found item was
        already counted as sellable, so writing it off reduces stock in 1C and
        cannot be undone. Marking something undamaged takes nothing away — it
        raises a task to put the unit back (BR-93) and, for a customer return,
        credits 1C once it is shelved — and doc 05 §3.6's red on that would
        teach managers to hesitate over the safe outcome.

        BR-56's mandatory comment moves into `reason`, which is the whole point
        of that prop existing: the disabled-until-typed rule was written out
        here and again on the issue queue, and a rule implemented twice is a
        rule implemented differently twice.
      */}
      <ConfirmDialog
        open={confirming !== null}
        onClose={() => setConfirming(null)}
        title={
          confirming?.outcome === "not_flawed"
            ? `${t("flawed.notFlawedTitle")} — ${confirming.item.itemName}`
            : `${t("flawed.writeOffTitle")} — ${confirming?.item.itemName ?? ""}`
        }
        confirmLabel={
          confirming?.outcome === "not_flawed"
            ? t("flawed.notFlawed")
            : t("flawed.writeOffTitle")
        }
        cancelLabel={t("common.cancel")}
        destructive={confirming?.outcome !== "not_flawed"}
        busy={decide.isPending}
        onConfirm={() =>
          confirming &&
          decide.mutate({
            id: confirming.item.id,
            note: comment,
            outcome: confirming.outcome,
          })
        }
        reason={{
          label: t("manager.comment"),
          value: comment,
          onChange: setComment,
        }}
        error={
          decide.isError
            ? decide.error instanceof ApiError
              ? decide.error.text(language)
              : t("network.failed")
            : undefined
        }
      >
        {confirming?.outcome === "not_flawed" ? (
          <>
            {/* BR-93. The item is not where it belongs: reporting damage means
                the picker picked it up, so clearing the register leaves a
                sellable unit standing in the damaged-goods corner. Saying so
                here rather than nowhere — a manager who has just called
                something undamaged should know a picker is about to be asked
                to carry it back. */}
            {t("flawed.notFlawedExplain")}
            {/* BR-30 again, and the same asymmetry the source badge carries.
                This unit left 1C's count when it sold, so clearing it puts
                stock back that 1C does not know about; a shelf-found unit never
                left, because BR-57's deduction happens on write-off and this
                one is not being written off. Only the half with a consequence
                is stated. */}
            {confirming.item.source === "customer_return" ? (
              <span className="mt-2 block text-neutral-600">
                {t("flawed.notFlawedCredits1c")}
              </span>
            ) : null}
          </>
        ) : (
          t("flawed.writeOffIrreversible")
        )}
      </ConfirmDialog>

    </AppShell>
  );
}

// --------------------------------------------------------------------------

function FlawedCard({
  item,
  onDecide,
}: {
  item: FlawedItem;
  onDecide: (outcome: "write_off" | "not_flawed") => void;
}) {
  const t = useT();
  const written = item.status === "written_off";
  const dismissed = item.status === "not_flawed";
  const settled = written || dismissed;

  return (
    <Card as="article" tone={settled ? "muted" : "default"}>
      {/* The photo and the record side by side. `Card` owns the shell and
          nothing else, so the layout stays here where it belongs. */}
      <div className="flex gap-4">
        <PhotoOrPlaceholder item={item} />

        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span className="flex items-start justify-between gap-2">
          <span className="min-w-0">
            <span className="block font-medium">{item.itemName}</span>
            {/* BR-90: brand and article, where this printed the key that
                joins them. */}
            <span className="text-meta text-neutral-500">
              {item.brand} · {item.article}
            </span>
          </span>

          {/* BR-30. Not decoration: a shelf-found item was already counted as
              sellable, so writing it off reduces stock. A customer return
              never was. */}
          <Badge tone={item.source === "shelf_found" ? "warning" : "neutral"}>
            {item.source === "shelf_found"
              ? t("returns.shelfFoundBadge")
              : t("returns.customerReturn")}
          </Badge>
        </span>

        <span className="text-body text-neutral-700">
          {t("flawed.qty")}: <span className="tabular-nums">{item.qty}</span>
        </span>

        {/* BR-29: mandatory, and in the picker's own words. */}
        <p className="text-body text-neutral-700">{item.reason}</p>

        <span className="text-meta text-neutral-500">
          {item.reportedBy} · {formatDateTime(item.reportedAt)}
        </span>

        {settled ? (
          <div className="mt-1 flex flex-col gap-1">
            <span className="flex items-center gap-2">
              {/* Two different outcomes, and an audit has to tell them apart:
                  one removed stock, the other never touched it. */}
              <Badge tone={written ? "neutral" : "done"}>
                {written ? t("flawed.writtenOff") : t("flawed.dismissedAt")}
              </Badge>
              <span className="text-meta text-neutral-500">
                {formatDateTime(written ? item.writtenOffAt : item.dismissedAt)}
              </span>
            </span>
            {/* Once settled, this comment is the only surviving explanation. */}
            {item.managerComment ? (
              <p className="text-body text-neutral-500">{item.managerComment}</p>
            ) : null}
          </div>
        ) : (
          <div className="mt-2 flex items-center justify-between gap-2">
            <Badge tone="urgent">{t("flawed.awaiting")}</Badge>
            <span className="flex gap-2">
              {/* The safe outcome first and in a quiet style. A manager who has
                  just looked at the item and found it fine should not have to
                  pick past a red button to say so. */}
              <Button variant="secondary" onClick={() => onDecide("not_flawed")}>
                {t("flawed.notFlawed")}
              </Button>
              {/* Neither outcome writes — both open the dialog below, where the
                  decision is sent. Gating only the red one would also split a
                  pair that is one decision. */}
              <Button variant="danger" worksOffline onClick={() => onDecide("write_off")}>
                {t("flawed.writeOffTitle")}
              </Button>
            </span>
          </div>
        )}

        </div>
      </div>
    </Card>
  );
}

function PhotoOrPlaceholder({ item }: { item: FlawedItem }) {
  const t = useT();

  // BR-79: photos last fourteen days, the record lasts forever. A designed
  // placeholder rather than a broken image — the photo is *supposed* to be gone,
  // and an empty frame reads as a fault.
  if (!item.photoAvailable) {
    return (
      <div className="flex size-28 shrink-0 items-center justify-center rounded-[var(--radius-control)] border border-dashed border-neutral-300 p-2 text-center text-meta text-neutral-500">
        {t("returns.photoPurged")}
      </div>
    );
  }

  return (
    // Not `next/image`: there is no public URL to optimise. `MEDIA_URL` is
    // `None` and every photo streams through a session-checked view (doc 02
    // §5.8), so this is a plain authenticated GET.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={flawedPhotoUrl(item.id)}
      alt={t("flawed.photoAlt")}
      loading="lazy"
      className="size-28 shrink-0 rounded-[var(--radius-control)] object-cover"
    />
  );
}
