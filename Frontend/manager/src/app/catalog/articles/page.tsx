"use client";

/**
 * The catalogue's two work lists. Doc 05 §3.8, BR-36 and BR-61.
 *
 * This is the screen that unblocks pickers, and both of its first two tabs are
 * queues to be emptied rather than lists to be browsed:
 *
 * - **To review** — an article 1C has never sent before is created as `parts`
 *   (BR-36). That default is a placeholder, not an assertion, so until somebody
 *   confirms it a new oil is routed to the parts team and the oils team never
 *   sees it.
 * - **No barcode** — BR-03 forbids completing a position without a scan, so an
 *   article with no barcode cannot be collected at all (BR-61). Risk R-10 is
 *   that nobody notices until a picker is standing at the shelf. There is no
 *   fix from this screen by design: the barcodes are 1C's (BR-37), and a
 *   missing one is added there.
 *
 * The export lives here too, since the barcode screen it used to sit on went
 * with the import: the department mapping is the warehouse's own record
 * (BR-46), and the file carries it beside the codes held from 1C.
 *
 * The department control is three buttons rather than a dropdown. Setting it
 * **is** the review — including choosing the `parts` the article already had,
 * which is a decision somebody made rather than a default nobody looked at.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ArticleFilter } from "@wms/shared/api";
import {
  ApiError,
  exportCatalog,
  listArticles,
  saveBlob,
  setArticleDepartment,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { Article, Department } from "@wms/shared/types";
import {
  Badge,
  Button,
  EmptyState,
  SegmentedControl,
  Spinner,
  Table,
  Td,
  Th,
  Tr,
  inputSurface,
  usePollInterval,
} from "@wms/shared/ui";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";

import { AppShell } from "@/components/AppShell";
import { BarcodeDialog } from "@/components/BarcodeDialog";
import { RenumberDialog } from "@/components/RenumberDialog";
import { DASHBOARD_KEY, useDashboard } from "@/lib/dashboard";

const ARTICLES_KEY = ["manager", "articles"] as const;

/**
 * Keyed off the generated union, not `string`. A fourth department added on the
 * backend fails this build rather than reaching a manager as `oils` — doc 06
 * §4.5, where a status map keyed off the wrong enum put raw identifiers on a
 * Georgian screen.
 */
const DEPARTMENT_LABEL: Record<Department, "catalog.oils" | "catalog.parts" | "catalog.both"> = {
  oils: "catalog.oils",
  parts: "catalog.parts",
  both: "catalog.both",
};

const DEPARTMENTS: readonly Department[] = ["oils", "parts", "both"];

/**
 * The screen, under a `Suspense` boundary because of the line below it.
 *
 * `useSearchParams` suspends during the static export, where there is no
 * request to read one from — the same reason `people` is wrapped. Without the
 * boundary the build fails.
 */
export default function CatalogArticlesPage() {
  const t = useT();
  return (
    <AppShell>
      <Suspense
        fallback={
          <div className="flex justify-center py-16">
            <Spinner label={t("common.loading")} />
          </div>
        }
      >
        <CatalogArticlesScreen />
      </Suspense>
    </AppShell>
  );
}

function CatalogArticlesScreen() {
  const t = useT();
  const { language } = useLanguage();

  const download = useMutation({
    mutationFn: () => exportCatalog(),
    onSuccess: (blob) => saveBlob(blob, "catalog.xlsx"),
  });
  const queryClient = useQueryClient();

  // The review queue first. It is the one that silently misroutes work, and a
  // manager opening this screen is almost always here to empty it.
  /**
   * The tab, and the dashboard can now name it.
   *
   * "No barcode — 2" on the dashboard used to be a number with nowhere to go:
   * a manager read it, came here, and landed on the review queue instead. That
   * count links to `?filter=no-barcode`, and this is what makes it land.
   *
   * Read once into local state rather than driven by the URL, so pressing a
   * tab does not push a history entry for every glance at the catalogue.
   */
  const params = useSearchParams();
  const requested = params.get("filter");
  const [filter, setFilter] = useState<ArticleFilter>(
    requested === "no-barcode" || requested === "shared-article" || requested === "all"
      ? requested
      : "unreviewed",
  );
  const [search, setSearch] = useState("");
  /**
   * The article whose barcodes are being managed, as the row it was opened
   * from.
   *
   * **The dialog closes when the manager closes it, and at no other time.**
   * This held only the id at first, with the row looked up in the list on every
   * render — which followed the poll, and also meant the dialog vanished
   * mid-task the moment the article stopped matching the filter behind it.
   * Giving a product its first barcode on the "no barcode" tab does exactly
   * that: the row leaves the list, and the dialog went with it while somebody
   * was still reading what they had just done.
   *
   * The row is still re-read from the list below, so the contents follow the
   * poll while it is there; this is only what keeps the dialog on screen once
   * it is not.
   */
  const [managing, setManaging] = useState<Article | null>(null);
  /** BR-89, and rare — a product is renumbered every few months, not daily. */
  const [renumbering, setRenumbering] = useState<Article | null>(null);

  const articles = useQuery({
    queryKey: [...ARTICLES_KEY, { filter, search }],
    queryFn: ({ signal }) => listArticles(filter, search, signal),
    // Slower than the dashboard's three seconds: the catalogue changes when 1C
    // sends a new product or somebody runs an import, not second by second, and
    // a row moving under the cursor mid-click is worse than data ten seconds
    // old.
    refetchInterval: usePollInterval(10_000),
  });

  /**
   * The tab counts, read from the dashboard the sidebar is already polling.
   *
   * `poll: false` — the shell owns the interval and this only reads what lands
   * in the cache, so the two never show different numbers and the endpoint is
   * not fetched twice. They are counts of the **whole** queue, which is the
   * point: the list below is capped at one page and a search narrows it
   * further, so its length answers a different question.
   */
  const dashboard = useDashboard({ poll: false });

  const confirm = useMutation({
    mutationFn: ({ article, department }: { article: string; department: Department }) =>
      setArticleDepartment(article, department),
    // Both lists move when an article is confirmed, and so does the sidebar.
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ARTICLES_KEY });
      void queryClient.invalidateQueries({ queryKey: DASHBOARD_KEY });
    },
  });

  const tabs: ReadonlyArray<{ value: ArticleFilter; label: string; count: number | null }> = [
    {
      value: "unreviewed",
      label: t("catalog.unreviewed"),
      count: dashboard.data?.attention.articlesUnreviewed ?? null,
    },
    {
      value: "no-barcode",
      label: t("catalog.noBarcode"),
      count: dashboard.data?.attention.articlesWithoutBarcode ?? null,
    },
    // BR-90. No badge: this is not a queue and nothing here is owed a
    // manager's action — a count would read as work outstanding.
    { value: "shared-article", label: t("catalog.sharedArticle"), count: null },
    { value: "all", label: t("catalog.all"), count: null },
  ];

  /**
   * An empty list means two different things, and saying the wrong one is worse
   * than saying nothing.
   *
   * With the search box empty, the queue itself is clear, and "every product
   * has a barcode" is the reassurance a manager came for. With a search active
   * the same sentence is **false** — it was read on this screen with three
   * barcodeless articles sitting behind the filter and the tab badge saying so
   * two lines above. A filtered list can only report that the filter matched
   * nothing.
   */
  // BR-90: matched on `key`, not `article`. Two brands may share an article,
  // and matching on it would reopen whichever of the two the list happened to
  // return first — a barcode dialog quietly pointed at the wrong product.
  const managed = articles.data?.articles.find((row) => row.key === managing?.key) ?? managing;
  const renumbered =
    articles.data?.articles.find((row) => row.key === renumbering?.key) ?? renumbering;

  const emptyMessage =
    search.trim() !== ""
      ? t("catalog.emptyAll")
      : filter === "unreviewed"
        ? t("catalog.emptyUnreviewed")
        : filter === "no-barcode"
          ? t("catalog.emptyNoBarcode")
          : filter === "shared-article"
            ? t("catalog.emptyShared")
            : t("catalog.emptyAll");

  return (
    <>
      <div className="mb-4 flex items-center justify-between gap-4">
        <h1 className="font-display text-title font-semibold">{t("catalog.articles")}</h1>

        <div className="flex items-center gap-3">
        <Button variant="secondary" busy={download.isPending} onClick={() => download.mutate()}>
          {t("catalog.export")}
        </Button>

        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder={t("catalog.searchPlaceholder")}
          aria-label={t("common.search")}
          // `--field-h` and `--radius-control`, so the search box matches every
          // other input in the application without knowing its height.
          className={`min-h-[var(--field-h)] w-72 px-3 text-body ${inputSurface}`}
        />
        </div>
      </div>

      {download.error ? (
        <p className="mb-4 rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
          {download.error instanceof ApiError
            ? download.error.text(language)
            : t("network.failed")}
        </p>
      ) : null}

      {/* The badge is only drawn when there is something to count — a grey zero
          on every tab is noise, and the number stops meaning anything. That
          rule now lives in `SegmentedControl` rather than here. */}
      <div className="mb-4">
        <SegmentedControl
          label={t("catalog.articles")}
          value={filter}
          onChange={setFilter}
          options={tabs.map((tab) => ({
            value: tab.value,
            label: tab.label,
            badge: tab.count,
          }))}
        />
      </div>

      {filter === "unreviewed" ? (
        <p className="mb-4 max-w-3xl text-body text-neutral-600">{t("catalog.reviewHint")}</p>
      ) : filter === "no-barcode" ? (
        <p className="mb-4 max-w-3xl text-body text-neutral-600">{t("catalog.blocksPickingHint")}</p>
      ) : filter === "shared-article" ? (
        <p className="mb-4 max-w-3xl text-body text-neutral-600">
          {t("catalog.sharedArticleHint")}
        </p>
      ) : null}

      {confirm.isError ? (
        <p className="mb-4 rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
          {confirm.error instanceof ApiError ? confirm.error.text(language) : t("network.failed")}
        </p>
      ) : null}

      {articles.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : articles.isError ? (
        <p className="text-red-700">
          {articles.error instanceof ApiError
            ? articles.error.text(language)
            : t("network.failed")}
        </p>
      ) : articles.data.articles.length === 0 ? (
        <EmptyState message={emptyMessage} />
      ) : (
        <>
          <ArticleTable
            articles={articles.data.articles}
            onConfirm={(article, department) => confirm.mutate({ article, department })}
            onManageBarcodes={setManaging}
            onRenumber={setRenumbering}
            busyArticle={confirm.isPending ? confirm.variables?.article : undefined}
          />

          {/* The server answers with at most one page. Without this line a
              manager reads a cut-off list as the whole catalogue and concludes
              an article is not in the system. */}
          {articles.data.total > articles.data.articles.length ? (
            <p className="mt-4 text-label text-neutral-500">
              {t("catalog.showingOf", {
                shown: articles.data.articles.length,
                total: articles.data.total,
              })}{" "}
              {t("catalog.narrowSearch")}
            </p>
          ) : null}
        </>
      )}

      <BarcodeDialog
        article={managed}
        // Driven by what the manager opened, never by whether the row survived
        // the filter it was opened from.
        open={managing !== null}
        onClose={() => setManaging(null)}
      />

      <RenumberDialog
        article={renumbered}
        open={renumbering !== null}
        onClose={() => setRenumbering(null)}
      />
    </>
  );
}

// --------------------------------------------------------------------------

function ArticleTable({
  articles,
  onConfirm,
  onManageBarcodes,
  onRenumber,
  busyArticle,
}: {
  articles: readonly Article[];
  onConfirm: (article: string, department: Department) => void;
  onManageBarcodes: (article: Article) => void;
  onRenumber: (article: Article) => void;
  busyArticle?: string;
}) {
  const t = useT();

  return (
    <Table>
      <thead>
        <tr>
          {/* BR-90: the brand leads, because the article beside it is not
              unique and two rows reading `1234` with nothing between them is
              worse than the bug this replaced. */}
          <Th>{t("catalog.brand")}</Th>
          <Th>{t("catalog.article")}</Th>
          {/* The product's own name. Not a label borrowed from another screen:
              "full name" over a column of oils reads as a person. */}
          <Th>{t("orders.item")}</Th>
          <Th>{t("catalog.unit")}</Th>
          <Th>{t("catalog.department")}</Th>
          {/* The column carries whichever of three badges applies, so its
              header cannot be named after one of them: a screen reader was
              announcing "blocks picking" over a cell reading "unconfirmed". */}
          <Th>
            <span className="sr-only">{t("catalog.state")}</span>
          </Th>
          <Th align="right">{t("catalog.manageBarcodes")}</Th>
        </tr>
      </thead>

      <tbody>
        {articles.map((article) => (
          <Tr key={article.key}>
            <Td>
              <span className="font-medium text-neutral-700">{article.brand}</span>
            </Td>
            {/* `mono`: an article code is read digit by digit against a box on
                a shelf, not as a word. */}
            <Td mono muted>
              {article.article}
            </Td>
            <Td>
              <span className="font-medium">{article.itemName}</span>
            </Td>
            <Td muted>{article.unit}</Td>
            <Td>
              <DepartmentControl
                article={article}
                busy={busyArticle === article.key}
                onConfirm={onConfirm}
              />
            </Td>
            <Td>
              <span className="flex items-center gap-2">
                {article.departmentReviewed ? null : (
                  <Badge tone="warning">{t("catalog.notConfirmed")}</Badge>
                )}
                {/* BR-61, and never colour alone: the words say what it costs,
                    because this is the row that stops a picker at the shelf. */}
                {article.hasBarcodes ? null : (
                  <Badge tone="urgent">{t("catalog.blocksPicking")}</Badge>
                )}
                {article.isDiscontinued ? (
                  <Badge tone="neutral">{t("catalog.discontinued")}</Badge>
                ) : null}
                {/* BR-89. Without this the old number looks like a product
                    with a missing barcode rather than one that has moved. */}
                {article.replacedBy ? (
                  <Badge tone="warning">
                    {t("catalog.renumberedTo", { article: article.replacedBy })}
                  </Badge>
                ) : null}
              </span>
            </Td>
            {/* On every row: a picker on the phone saying a box will not scan
                is answered by seeing which codes 1C has given for it. */}
            <Td align="right">
              <span className="flex justify-end gap-2">
                <Button variant="secondary" onClick={() => onManageBarcodes(article)}>
                  {t("catalog.manageBarcodes")}
                </Button>
                {/* Quiet, because it is needed every few months rather than
                    every day — but on every row, since which product 1C
                    renumbers is not something a manager can predict. */}
                <Button variant="ghost" onClick={() => onRenumber(article)}>
                  {t("catalog.renumber")}
                </Button>
              </span>
            </Td>
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}

/**
 * Three buttons, one of which is already the article's department.
 *
 * An unreviewed article still shows `parts` as current, because that is where
 * pickers see it today and hiding it would misrepresent the system. What the
 * control does not do is present it as *settled*: the current value is outlined
 * in amber rather than filled until somebody confirms it, and the row carries
 * the word "unconfirmed" beside it.
 *
 * Pressing the value it already has is a real action and sends a real request.
 * Confirming that a new product really does belong to parts is a decision, and
 * BR-36's flag is the record that somebody made it.
 */
function DepartmentControl({
  article,
  busy,
  onConfirm,
}: {
  article: Article;
  busy: boolean;
  onConfirm: (article: string, department: Department) => void;
}) {
  const t = useT();

  return (
    /* BR-36: the department an article arrives with is a placeholder, not an
       assertion, so "chosen" and "confirmed" are two different states and the
       control has to show which one it is in. `unconfirmed` renders the
       selected option in `attention` — a decision somebody owes — which is
       what that colour means on every other screen. */
    <SegmentedControl
      label={t("catalog.department")}
      value={article.department}
      onChange={(department) => onConfirm(article.key, department)}
      disabled={busy}
      unconfirmed={!article.departmentReviewed}
      options={DEPARTMENTS.map((department) => ({
        value: department,
        label: t(DEPARTMENT_LABEL[department]),
      }))}
    />
  );
}
