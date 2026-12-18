"use client";

/**
 * One issue queue. Doc 05 §3.5, BR-16, BR-17, BR-87.
 *
 * Doc 05 §3.5 asks for **two separate pages** rather than one with a filter,
 * because the business asked for them separate and they genuinely read
 * differently: a shortage carries quantities, a missing item does not. This
 * component is the shared body; each page fixes the type.
 *
 * The three states a row moves through, and why each is visible:
 *
 * | State | Means |
 * |---|---|
 * | **ღია** | Nobody has looked at it yet |
 * | **რიგში** | Forwarded, but 1C has not collected it — the operator has seen nothing |
 * | **გაგზავნილია 1C-ში** | 1C has it. The operator can act |
 * | **დახურული** | BR-17 closed it automatically when the corrected order arrived |
 *
 * The middle two matter. 1C **polls us**, so forwarding and 1C knowing are
 * different moments, and a manager who assumes otherwise waits on an operator
 * who was never told.
 *
 * **There is no resolve button, and there should not be one.** BR-17 makes
 * resolution automatic when the matching order update lands. A manual close
 * would let somebody mark something fixed that 1C never corrected.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, forwardIssue, type IssueType, listIssues } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatDateTime } from "@wms/shared/lib";
import type { Discrepancy } from "@wms/shared/types";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Spinner,
  inputSurface,
  usePollInterval,
} from "@wms/shared/ui";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";

export function IssueQueue({ type, titleKey }: { type: IssueType; titleKey: "issues.notFound" | "issues.insufficient" }) {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const [showResolved, setShowResolved] = useState(false);

  const issues = useQuery({
    queryKey: ["manager", "issues", type, { showResolved }],
    queryFn: ({ signal }) => listIssues({ type }, signal),
    // Doc 05 §3.1: 10 s for the queues. BR-17 can close a row on its own when a
    // corrected order arrives from 1C, so this screen changes without anybody
    // touching it.
    refetchInterval: usePollInterval(10_000),
  });

  const rows = (issues.data?.issues ?? []).filter(
    (issue) => showResolved || issue.status !== "resolved",
  );

  return (
    <AppShell>
      <div className="mb-6 flex items-center justify-between">
        <h1 className="font-display text-title font-semibold">{t(titleKey)}</h1>

        <label className="flex items-center gap-2 text-label text-neutral-600">
          <input
            type="checkbox"
            checked={showResolved}
            onChange={(event) => setShowResolved(event.target.checked)}
            className="size-4"
          />
          {t("issues.showResolved")}
        </label>
      </div>

      {issues.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : issues.isError ? (
        <p className="text-red-700">
          {issues.error instanceof ApiError ? issues.error.text(language) : t("network.failed")}
        </p>
      ) : rows.length === 0 ? (
        <EmptyState message={t("issues.emptyOpen")} />
      ) : (
        <div className="flex flex-col gap-3">
          {rows.map((issue) => (
            <IssueCard
              key={issue.id}
              issue={issue}
              showQuantities={type === "insufficient_qty"}
              onForwarded={() =>
                queryClient.invalidateQueries({ queryKey: ["manager"] })
              }
            />
          ))}
        </div>
      )}

      {/* This one is a work queue, so a cap that says nothing is worse here than
          anywhere: the rows past it are open problems nobody is ever shown, and
          the dashboard badge counts them all. Compared against the server's
          unpaged total rather than the filtered rows, because hiding resolved
          ones is the manager's own choice and not a truncation. */}
      {!issues.isPending && !issues.isError
        && issues.data.total > issues.data.issues.length ? (
        <p className="mt-4 text-label text-neutral-500">
          {t("catalog.showingOf", {
            shown: issues.data.issues.length,
            total: issues.data.total,
          })}
        </p>
      ) : null}
    </AppShell>
  );
}

// --------------------------------------------------------------------------

function IssueCard({
  issue,
  showQuantities,
  onForwarded,
}: {
  issue: Discrepancy;
  showQuantities: boolean;
  onForwarded: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();

  const [comment, setComment] = useState(issue.managerComment ?? "");

  const forward = useMutation({
    mutationFn: () => forwardIssue(issue.id, comment),
    onSuccess: onForwarded,
  });

  const resolved = issue.status === "resolved";
  const forwarded = issue.status === "forwarded";

  /**
   * BR-87: forwarding again is for an **edited** comment. Sending the same text
   * twice is not a further event — it is the same one twice, and the operator
   * in 1C sees one problem reported repeatedly with no way to tell which
   * message is current.
   *
   * The server refuses it. Disabling the button is what stops a manager
   * discovering that by being refused, and it is the state a double-tap on a
   * slow connection lands in.
   */
  const unchanged = forwarded && comment.trim() === (issue.managerComment ?? "").trim();
  const cannotSend = comment.trim().length === 0 || unchanged;
  // Doc 05 §3.5: forwarded but not yet collected. 1C polls us.
  const queued = forwarded && issue.sentToOneCAt === null;

  return (
    <Card as="article" tone={resolved ? "muted" : "default"}>
      <div className="flex items-start justify-between gap-6">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="flex items-center gap-2">
            <span className="font-medium">{issue.itemName ?? "—"}</span>
            {/* BR-90: the brand, then the number. Two manufacturers stamp the
                same article, so the number alone does not name a product —
                and this printed the internal `FEBI~1234` key instead of
                either. */}
            <span className="text-meta text-neutral-500">
              {issue.brand ? `${issue.brand} · ` : ""}
              {issue.article}
            </span>
          </span>

          <span className="text-body text-neutral-600">
            {issue.orderNumber} · {issue.customerName}
          </span>

          <span className="text-meta text-neutral-500">
            {issue.reportedBy} · {formatDateTime(issue.reportedAt)}
          </span>
        </div>

        <div className="flex shrink-0 flex-col items-end gap-2">
          <IssueState issue={issue} queued={queued} />

          {/* BR-18: on a shortage the picker takes nothing and records what was
              on the shelf. The gap is the whole point of the row. */}
          {showQuantities ? (
            <span className="text-body tabular-nums text-neutral-700">
              {t("issues.required")} {issue.qtyRequired} · {t("issues.found")} {issue.qtyFound}
            </span>
          ) : null}

          {issue.forwardCount > 1 ? (
            <span className="text-meta text-neutral-500">
              {t("issues.forwardCount", { count: issue.forwardCount })}
            </span>
          ) : null}
        </div>
      </div>

      {/* BR-17 closed it. Nothing left to do, and no button that could undo it. */}
      {resolved ? (
        issue.managerComment ? (
          <p className="mt-3 text-body text-neutral-500">{issue.managerComment}</p>
        ) : null
      ) : (
        <div className="mt-4 flex items-end gap-3">
          <label className="flex min-w-0 flex-1 flex-col gap-1">
            <span className="text-label font-medium text-neutral-800">{t("manager.comment")}</span>
            <textarea
              value={comment}
              onChange={(event) => setComment(event.target.value)}
              rows={2}
              placeholder={t("issues.commentHint")}
              className={`w-full resize-y px-3 py-2 text-body ${inputSurface}`}
            />
          </label>

          {/* BR-16: the comment is mandatory. The button stays disabled rather
              than letting somebody discover the rule by being refused. */}
          <Button
            busy={forward.isPending}
            disabled={cannotSend}
            title={
              comment.trim().length === 0
                ? t("issues.commentRequired")
                : unchanged
                  ? t("issues.editToForwardAgain")
                  : undefined
            }
            onClick={() => forward.mutate()}
          >
            {forwarded ? t("issues.forwardAgain") : t("manager.forward")}
          </Button>
        </div>
      )}

      {unchanged && !forward.isPending ? (
        <p className="mt-2 text-label text-neutral-500">{t("issues.editToForwardAgain")}</p>
      ) : null}

      {forward.isError ? (
        <p className="mt-3 text-label text-red-700">
          {forward.error instanceof ApiError
            ? forward.error.text(language)
            : t("network.failed")}
        </p>
      ) : null}

      {forward.isSuccess ? (
        <p className="mt-3 rounded-[var(--radius-control)] bg-neutral-100 px-3 py-2 text-body text-neutral-800">
          {t("manager.forwarded")}
        </p>
      ) : null}
    </Card>
  );
}

function IssueState({ issue, queued }: { issue: Discrepancy; queued: boolean }) {
  const t = useT();

  if (issue.status === "resolved") {
    return (
      <span className="flex items-center gap-2">
        <Badge tone="done">{t("issues.resolved")}</Badge>
        {/* BR-17: it closed itself when 1C sent the corrected order. Saying so
            stops a manager wondering who marked it done. */}
        {issue.resolvedBySource ? (
          <span className="text-meta text-neutral-500">{t("manager.resolvedFrom1C")}</span>
        ) : null}
      </span>
    );
  }

  if (issue.status === "forwarded") {
    return (
      <span className="flex items-center gap-2">
        {/*
          The same amber-means-one-thing correction as the dashboard.

          These two were both amber, so "1C has not collected it yet" and "the
          operator can act on it" looked the same. Queued is the one a manager
          may have to chase — 1C polls us, so forwarding and 1C knowing are
          different moments — and sent is simply where it should be.
        */}
        <Badge tone={queued ? "warning" : "neutral"}>
          {queued ? t("manager.queued") : t("manager.sentTo1C")}
        </Badge>
        <span className="text-meta text-neutral-500">
          {formatDateTime(queued ? issue.forwardedAt : issue.sentToOneCAt)}
        </span>
      </span>
    );
  }

  return <Badge tone="urgent">{t("issues.open")}</Badge>;
}
