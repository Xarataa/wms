"use client";

/**
 * The report. Doc 05 §3.10, doc 01 §14, BR-33 and BR-43.
 *
 * **The screen with money on it, and the one that decides whether managers
 * trust the app.** Doc 05 §3.10 is explicit: these figures have to reconcile
 * line-for-line against a 1C printout. A single number that disagrees, once,
 * and every other number on every other screen becomes suspect.
 *
 * Two rules follow from that, and both are about arithmetic this screen does
 * **not** do:
 *
 * - **Nothing is added up here.** Every amount arrives whole, including the
 *   grand total, computed by the backend from the same rows in the same decimal
 *   arithmetic as the exported spreadsheet. A total summed in a browser
 *   eventually differs by a minor unit, and what a manager notices is the
 *   disagreement, never its cause.
 * - **Money is parsed with a decimal library, never `parseFloat`.**
 *   `formatMoney` does it with `bigint` minor units. Floating point cannot hold
 *   `0.1`, so a column of prices summed as floats drifts — quietly, and only on
 *   some data.
 *
 * BR-42 is why an issued report is stable: the amounts come from the price
 * snapshot taken when each order arrived, so a price 1C changes tomorrow cannot
 * alter a report printed today.
 */

import { useQuery } from "@tanstack/react-query";
import type { ReportRange } from "@wms/shared/api";
import {
  ApiError,
  exportReportPdf,
  exportReportXlsx,
  getReport,
  saveBlob,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatMoney } from "@wms/shared/lib";
import type { Channel, MovementRow, Report, RevenueRow } from "@wms/shared/types";
import { Badge, Button, EmptyState, Spinner, Table, Td, Th, Tr, inputSurface } from "@wms/shared/ui";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";

/**
 * Keyed off the generated union rather than `string`, so a third channel added
 * on the backend fails this build instead of printing `distributor` to a
 * Georgian manager — doc 06 §4.5.
 */
const CHANNEL_LABEL: Record<Channel, "reports.channelShop" | "reports.channelDistributor"> = {
  shop: "reports.channelShop",
  distributor: "reports.channelDistributor",
};

/** `YYYY-MM-DD` in the warehouse's own day, not the browser's UTC one (BR-50). */
function warehouseToday(): Date {
  return new Date();
}

function isoDay(date: Date): string {
  // `toISOString` would convert to UTC first, which puts a Tbilisi morning into
  // the previous day for four hours of every night.
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function startOfMonth(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function daysAgo(date: Date, count: number): Date {
  const copy = new Date(date);
  copy.setDate(copy.getDate() - count);
  return copy;
}

export default function ReportsPage() {
  const t = useT();
  const { language } = useLanguage();

  const today = warehouseToday();
  // The current month, because that is the one a manager is reconciling. It is
  // also the range the export buttons act on, so what is exported is always
  // what is on screen.
  const [range, setRange] = useState<ReportRange>({
    from: isoDay(startOfMonth(today)),
    to: isoDay(today),
  });
  const [pdfUnavailable, setPdfUnavailable] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  /**
   * Changing the range clears the last export's outcome.
   *
   * It said "PDF unavailable" beside a report for a different month otherwise,
   * which reads as a fresh failure for a range nobody has tried to export.
   */
  const changeRange = (next: ReportRange) => {
    setRange(next);
    setPdfUnavailable(false);
    setExportError(null);
  };

  const invalid = range.from > range.to;

  const report = useQuery({
    queryKey: ["manager", "report", range],
    queryFn: ({ signal }) => getReport(range, signal),
    // A report is a document, not a live screen: it is read, checked against a
    // printout, and exported. Re-fetching under the cursor would change figures
    // somebody is halfway through reconciling.
    refetchOnWindowFocus: false,
    enabled: !invalid,
  });

  const download = async (kind: "xlsx" | "pdf") => {
    setExportError(null);
    setPdfUnavailable(false);
    try {
      if (kind === "xlsx") {
        saveBlob(await exportReportXlsx(range), `report-${range.from}-${range.to}.xlsx`);
      } else {
        saveBlob(await exportReportPdf(range), `report-${range.from}-${range.to}.pdf`);
      }
    } catch (error) {
      // The PDF renderer needs system libraries that are absent on Windows, so
      // this is expected on a manager's desktop and works on the server. Point
      // them at the spreadsheet rather than reporting a failure: it carries the
      // same numbers.
      if (error instanceof ApiError && error.code === "PDF_RENDERER_UNAVAILABLE") {
        setPdfUnavailable(true);
        return;
      }
      setExportError(error instanceof ApiError ? error.text(language) : t("network.failed"));
    }
  };

  const preset = (from: Date, to: Date) => () =>
    changeRange({ from: isoDay(from), to: isoDay(to) });

  const lastMonthStart = startOfMonth(new Date(today.getFullYear(), today.getMonth() - 1, 1));
  const lastMonthEnd = new Date(today.getFullYear(), today.getMonth(), 0);

  return (
    <AppShell>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <h1 className="font-display text-title font-semibold">{t("reports.title")}</h1>

        {/* Not printed: the page a manager prints is the report, not the
            controls that produced it. */}
        <div className="flex flex-wrap items-end gap-3 print:hidden">
          <label className="flex flex-col gap-1 text-label">
            <span className="font-medium text-neutral-700">{t("reports.from")}</span>
            <input
              type="date"
              value={range.from}
              max={range.to}
              onChange={(event) => changeRange({ ...range, from: event.target.value })}
              className={`min-h-[var(--field-h)] px-3 text-body ${inputSurface}`}
            />
          </label>

          <label className="flex flex-col gap-1 text-label">
            <span className="font-medium text-neutral-700">{t("reports.to")}</span>
            <input
              type="date"
              value={range.to}
              min={range.from}
              onChange={(event) => changeRange({ ...range, to: event.target.value })}
              className={`min-h-[var(--field-h)] px-3 text-body ${inputSurface}`}
            />
          </label>

          {/* Deliberately not a `SegmentedControl`, and that component's own
              header says why: nothing here is *selected*. Each button sets two
              dates and no state records which was pressed, so folding it in
              would mean inventing a selection this screen does not have. It
              borrows the tokens and stops there. */}
          <div className="flex rounded-[var(--radius-control)] border border-neutral-300">
            {(
              [
                [t("reports.thisMonth"), startOfMonth(today), today],
                [t("reports.lastMonth"), lastMonthStart, lastMonthEnd],
                [t("reports.last30"), daysAgo(today, 30), today],
              ] as const
            ).map(([label, from, to]) => (
              <button
                key={label}
                type="button"
                onClick={preset(from, to)}
                className={[
                  "min-h-[var(--control-h)] px-[var(--control-px)]",
                  "text-[length:var(--control-text)] leading-[var(--control-leading)]",
                  "first:rounded-l-[var(--radius-control)] last:rounded-r-[var(--radius-control)]",
                  "text-neutral-700 hover:bg-neutral-50",
                ].join(" ")}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {invalid ? (
        <p className="rounded-[var(--radius-control)] bg-red-50 px-3 py-2 text-body text-red-800">
          {t("reports.rangeInvalid")}
        </p>
      ) : report.isPending ? (
        <Spinner label={t("common.loading")} />
      ) : report.isError ? (
        <p className="text-red-700">
          {report.error instanceof ApiError ? report.error.text(language) : t("network.failed")}
        </p>
      ) : (
        <ReportBody
          report={report.data}
          onExport={download}
          pdfUnavailable={pdfUnavailable}
          exportError={exportError}
        />
      )}
    </AppShell>
  );
}

// --------------------------------------------------------------------------

function ReportBody({
  report,
  onExport,
  pdfUnavailable,
  exportError,
}: {
  report: Report;
  onExport: (kind: "xlsx" | "pdf") => void;
  pdfUnavailable: boolean;
  exportError: string | null;
}) {
  const t = useT();
  const empty = report.completedOrders === 0;

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-wrap items-center gap-3 print:hidden">
        <Button variant="secondary" onClick={() => window.print()}>
          {t("reports.print")}
        </Button>
        <Button variant="secondary" onClick={() => onExport("xlsx")}>
          {t("reports.excel")}
        </Button>
        <Button variant="secondary" onClick={() => onExport("pdf")}>
          {t("reports.pdf")}
        </Button>

        {pdfUnavailable ? (
          <p className="text-label text-attention-900">{t("reports.pdfUnavailable")}</p>
        ) : null}
        {exportError ? <p className="text-label text-red-700">{exportError}</p> : null}
      </div>

      {/* The range, on the page itself: a printed report with no dates on it is
          a page of numbers nobody can file. */}
      <p className="text-body text-neutral-600">
        {report.from} — {report.to}
      </p>

      {empty ? (
        <EmptyState message={t("reports.empty")} />
      ) : (
        <>
          <section className="flex flex-wrap gap-10">
            <Tile label={t("reports.completedOrders")} value={String(report.completedOrders)} />
            <Tile label={t("reports.itemsSold")} value={String(report.itemsSold)} />
            {/* BR-88, and the question this report could not answer.
                Deliberately shown even at zero: it is not a queue to empty but
                a number that should stay near zero, and a figure that appears
                only when it is bad is a figure nobody learns to read. A run of
                them means the scanner, the labels or the catalogue is failing
                and the warehouse is working around it one phone call at a
                time. */}
            <Tile
              label={t("reports.unscanned")}
              value={String(report.manuallyCompleted.units)}
              note={t("reports.unscannedNote", {
                positions: report.manuallyCompleted.positions,
              })}
              muted={report.manuallyCompleted.units === 0}
            />
            {/* Whole from the server, never summed here. */}
            <Tile label={t("reports.total")} value={formatMoney(report.totals.net, { withSymbol: true })} />
            <Tile
              label={t("reports.vat")}
              value={formatMoney(report.totals.vat, { withSymbol: true })}
              muted
            />
          </section>

          <section>
            <h2 className="mb-3 text-heading font-semibold">{t("reports.revenue")}</h2>
            <RevenueTable rows={report.revenueByChannel} totals={report.totals} />
            <p className="mt-2 max-w-3xl text-label text-neutral-500">{t("reports.vatNote")}</p>
          </section>

          <section>
            <h2 className="mb-3 text-heading font-semibold">{t("reports.movements")}</h2>
            <MovementTable rows={report.movements} />
          </section>
        </>
      )}
    </div>
  );
}

function Tile({
  label,
  value,
  note,
  muted = false,
}: {
  label: string;
  value: string;
  /** A second line under the figure, where the figure alone would be a riddle. */
  note?: string;
  muted?: boolean;
}) {
  return (
    <div>
      <p className="text-label text-neutral-500">{label}</p>
      <p
        className={[
          "text-display font-semibold tabular-nums",
          muted ? "text-neutral-600" : "text-neutral-900",
        ].join(" ")}
      >
        {value}
      </p>
      {note ? <p className="mt-0.5 text-meta text-neutral-500">{note}</p> : null}
    </div>
  );
}

function RevenueTable({
  rows,
  totals,
}: {
  rows: readonly RevenueRow[];
  totals: Report["totals"];
}) {
  const t = useT();

  return (
    <Table>
      <thead>
        <tr>
          <Th>{t("reports.channel")}</Th>
          <Th>{t("reports.driver")}</Th>
          <Th align="right">{t("reports.net")}</Th>
          <Th align="right">{t("reports.vat")}</Th>
        </tr>
      </thead>

      <tbody>
        {rows.map((row) => (
          <Tr key={`${row.channel}-${row.driverName ?? ""}`}>
            <Td>
              <Badge tone={row.channel === "distributor" ? "neutral" : "locked"}>
                {t(CHANNEL_LABEL[row.channel])}
              </Badge>
            </Td>
            {/* BR-09: shop orders never group and have no driver, so the cell
                is a dash rather than an empty gap somebody reads as missing
                data. */}
            <Td>{row.driverName ?? "—"}</Td>
            <Td align="right" numeric>
              {formatMoney(row.net)}
            </Td>
            <Td align="right" numeric muted>
              {formatMoney(row.vat)}
            </Td>
          </Tr>
        ))}
      </tbody>

      <tfoot>
        {/* Heavier than a row rule and heavier than the header's, because a
            total is the one line on this screen that must not be mistaken for
            another row of figures. `Tr` draws the hairline, so this keeps its
            own. */}
        <tr className="border-t-2 border-neutral-300 font-semibold">
          <Td colSpan={2}>{t("reports.total")}</Td>
          {/* From the server. Summing the column above would be one line of
              code and the beginning of every disagreement this screen exists to
              avoid. */}
          <Td align="right" numeric>
            {formatMoney(totals.net)}
          </Td>
          <Td align="right" numeric>
            {formatMoney(totals.vat)}
          </Td>
        </tr>
      </tfoot>
    </Table>
  );
}

function MovementTable({ rows }: { rows: readonly MovementRow[] }) {
  const t = useT();

  return (
    <Table>
      <thead>
        <tr>
          <Th>{t("catalog.article")}</Th>
          <Th>{t("orders.item")}</Th>
          <Th align="right">{t("reports.qtySent")}</Th>
          <Th align="right">{t("reports.qtyReturnedGood")}</Th>
          <Th align="right">{t("reports.qtyFlawed")}</Th>
        </tr>
      </thead>

      <tbody>
        {rows.map((row) => (
          <Tr key={row.key}>
            <Td mono muted>
              {row.brand ? `${row.brand} · ${row.article}` : row.article}
            </Td>
            <Td>{row.itemName}</Td>
            {/* Zero is a dash in all three, or the row disagrees with itself:
                it read `0 — —` before this, where the first column shouted a
                nought and the other two whispered. A column of noughts also
                hides the handful of rows that are not zero, which are the only
                ones worth reading. */}
            <Td align="right" numeric>
              {row.qtySent || "—"}
            </Td>
            <Td align="right" numeric muted>
              {row.qtyReturnedGood || "—"}
            </Td>
            <Td align="right" numeric muted>
              {row.qtyFlawed || "—"}
            </Td>
          </Tr>
        ))}
      </tbody>
    </Table>
  );
}
