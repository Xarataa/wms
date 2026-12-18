"use client";

/**
 * Recording that 1C renumbered a product. BR-89.
 *
 * 1C gives the same product a new article number every three to six months,
 * and the warehouse keeps boxes under the old number long afterwards. The
 * article is the join key (BR-60), so without this the renumbered product
 * arrives as a stranger — unreviewed, with no barcodes — while its codes stay
 * on a number nobody orders any more. A picker then stands at the shelf,
 * scans the right goods, and is told they have the wrong product.
 *
 * **This is the one screen in the manager app that changes what a scan will
 * accept**, so it is built to be deliberate rather than convenient. The
 * replacement is chosen from a search of real articles — never typed free-hand,
 * because a mistyped number here would link two unrelated products and the
 * system would believe a picker who scanned either. The warning says what it
 * means in plain words, and the link can be undone.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, linkRenumbered, listArticles } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { Article } from "@wms/shared/types";
import { Badge, Button, Modal, Spinner, inputSurface } from "@wms/shared/ui";
import { useState } from "react";

import { DASHBOARD_KEY } from "@/lib/dashboard";

const ARTICLES_KEY = ["manager", "articles"] as const;

/** Enough to recognise the right product, few enough to read at a glance. */
const MAX_MATCHES = 6;

export function RenumberDialog({
  article,
  open,
  onClose,
}: {
  article: Article | null;
  open: boolean;
  onClose: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const [search, setSearch] = useState("");

  /**
   * Candidates for the replacement.
   *
   * Only runs once somebody has typed something: the whole catalogue is not a
   * useful list to pick a renumbering from, and offering it invites a click on
   * whatever happens to be first.
   */
  const matches = useQuery({
    queryKey: ["manager", "articles", "renumberSearch", search],
    queryFn: ({ signal }) => listArticles("all", search, signal),
    enabled: open && search.trim().length >= 2,
  });

  const link = useMutation({
    mutationFn: (replacedBy: string | null) => linkRenumbered(article!.key, replacedBy),
    onSuccess: () => {
      // The old number leaves the review and no-barcode queues, so both the
      // list and the sidebar counts move.
      void queryClient.invalidateQueries({ queryKey: ARTICLES_KEY });
      void queryClient.invalidateQueries({ queryKey: DASHBOARD_KEY });
      close();
    },
  });

  const close = () => {
    setSearch("");
    link.reset();
    onClose();
  };

  if (!article) return null;

  const candidates = (matches.data?.articles ?? [])
    // An article cannot replace itself, and offering it as a choice invites the
    // one click the server will refuse.
    .filter((row) => row.key !== article.key)
    .slice(0, MAX_MATCHES);

  const failure = link.error;

  return (
    <Modal
      open={open}
      onClose={close}
      title={t("catalog.renumberTitle")}
      footer={
        <Button variant="secondary" onClick={close}>
          {t("common.close")}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <div>
          <p className="font-medium">{article.itemName}</p>
          <p className="text-body font-medium text-neutral-700">{article.brand}</p>
          <p className="font-mono text-meta text-neutral-600">{article.article}</p>
        </div>

        <p className="text-body">{t("catalog.renumberWhen")}</p>

        {failure ? (
          <p className="rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
            {failure instanceof ApiError ? failure.text(language) : t("network.failed")}
          </p>
        ) : null}

        {/* Already linked: say so, and offer the way back. A manager who linked
            the wrong two products has to be able to undo it. */}
        {article.replacedBy ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-control)] bg-neutral-50 px-3 py-2">
            <Badge tone="warning">
              {t("catalog.renumberedTo", { article: article.replacedBy })}
            </Badge>
            <Button
              variant="ghost"
              busy={link.isPending && link.variables === null}
              onClick={() => link.mutate(null)}
            >
              {t("catalog.renumberClear")}
            </Button>
          </div>
        ) : (
          <>
            <p className="rounded-[var(--radius-control)] bg-attention-50 px-3 py-2 text-body text-attention-900">
              {t("catalog.renumberWarning")}
            </p>

            <label className="flex flex-col gap-1.5">
              <span className="text-label font-medium text-neutral-800">
                {t("catalog.renumberSearch")}
              </span>
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={t("catalog.searchPlaceholder")}
                className={`min-h-[var(--field-h)] px-3 text-body ${inputSurface}`}
              />
            </label>

            {search.trim().length >= 2 ? (
              matches.isPending ? (
                <Spinner label={t("common.loading")} size="sm" />
              ) : candidates.length === 0 ? (
                <p className="text-body text-neutral-500">{t("catalog.renumberNoMatch")}</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {candidates.map((row) => (
                    <li key={row.key}>
                      {/* Chosen from real articles, never typed: a mistyped
                          number would link two unrelated products, and every
                          scan of either would then be accepted. */}
                      <button
                        type="button"
                        disabled={link.isPending}
                        onClick={() => link.mutate(row.key)}
                        // `neutral-200`: this is a control on white, inside a
                        // `Modal`. Doc 08 §2's rule is about what a line sits
                        // on, and a card edge's `neutral-300` is for a surface
                        // against the *page*. It was briefly 300 here, swept up
                        // with the card edges in 160b846.
                        className="flex w-full items-baseline justify-between gap-3 rounded-[var(--radius-control)] border border-neutral-200 px-3 py-2 text-left hover:bg-neutral-50 disabled:opacity-50"
                      >
                        <span className="text-body">{row.itemName}</span>
                        <span className="text-meta text-neutral-700">{row.brand}</span>
                        <span className="font-mono text-meta text-neutral-600">{row.article}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )
            ) : null}
          </>
        )}
      </div>
    </Modal>
  );
}
