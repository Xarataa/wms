"use client";

/**
 * One person, in full. Doc 05 §3.7, framed by doc 01 §14.
 *
 * **What is deliberately not on this screen is the point of it.** Doc 01 §14
 * says so plainly: because BR-03 makes a wrong pick impossible, a mis-pick rate
 * reads zero by construction. Putting that figure on a manager's screen would
 * tell them their warehouse is flawless and their pickers beyond question,
 * which is a lie the system's own design produces. It is not here, and the
 * screen says why rather than leaving its absence to be noticed and "fixed".
 *
 * The three signals that do carry information are all here: **how often
 * somebody raises a problem**, **how long they take over a position**, and —
 * from the dashboard rather than this screen — how often a position has to be
 * force-released.
 *
 * This replaced a dialog that showed twelve months and nothing else. The months
 * are still here; they were never the whole question.
 */

import { useQuery } from "@tanstack/react-query";
import { ApiError, getPerson, pickerActivity } from "@wms/shared/api";
import type { MessageKey, Translator } from "@wms/shared/i18n";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatDateTime } from "@wms/shared/lib";
import type { DiscrepancyType } from "@wms/shared/types";
import {
  Badge,
  Card,
  EmptyState,
  Icon,
  Spinner,
  Table,
  Td,
  Tr,
} from "@wms/shared/ui";
import Link from "next/link";

const DISCREPANCY_LABEL: Record<DiscrepancyType, MessageKey> = {
  not_found: "issues.notFound",
  insufficient_qty: "issues.insufficient",
};

/**
 * Seconds as a person reads them.
 *
 * Written out rather than `Intl.RelativeTimeFormat`, for the same reason month
 * names are: the Georgian locale data is not reliably present, and it fails by
 * silently answering in English (doc 06 §5).
 */
function duration(seconds: number, t: Translator): string {
  if (seconds < 60) return `${seconds} ${t("common.second")}`;

  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    const rest = seconds % 60;
    return rest === 0
      ? `${minutes} ${t("common.minute")}`
      : `${minutes} ${t("common.minute")} ${rest} ${t("common.second")}`;
  }

  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest === 0
    ? `${hours} ${t("common.hour")}`
    : `${hours} ${t("common.hour")} ${rest} ${t("common.minute")}`;
}

/**
 * `"2026-08"` as a month a person reads. Moved here with the months themselves.
 */
function monthLabel(key: string, t: Translator): string {
  const [year, month] = key.split("-");
  return `${t(`month.${Number(month)}` as MessageKey)} ${year}`;
}

export function PersonDetail({ userId }: { userId: number }) {
  const t = useT();
  const { language } = useLanguage();

  const person = useQuery({
    queryKey: ["manager", "person", userId],
    queryFn: ({ signal }) => getPerson(userId, signal),
  });

  const activity = useQuery({
    queryKey: ["picker-activity", userId],
    queryFn: ({ signal }) => pickerActivity(userId, 12, signal),
    // A month's total does not change while somebody reads it.
    staleTime: 60_000,
  });

  if (person.isPending) {
    return (
      <div className="flex justify-center py-16">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  if (person.isError) {
    return (
      <p className="text-red-700">
        {person.error instanceof ApiError ? person.error.text(language) : t("network.failed")}
      </p>
    );
  }

  const detail = person.data;
  const months = activity.data?.months ?? [];
  const busiest = Math.max(1, ...months.map((m) => m.completed));
  const team =
    detail.team === "oils"
      ? t("pickers.teamOils")
      : detail.team === "parts"
        ? t("pickers.teamParts")
        : null;

  return (
    <div className="flex flex-col gap-8">
      <div>
        <Link
          href="/people"
          className="inline-flex min-h-[var(--control-h)] items-center gap-1.5 text-label text-red-700 underline underline-offset-4"
        >
          {/* The last typed arrow in either application. `back` is the drawn
              one every other screen uses. */}
          <Icon name="back" />
          {t("pickers.backToPeople")}
        </Link>

        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-title font-semibold">{detail.fullName}</h1>
          {team ? <Badge tone="neutral">{team}</Badge> : null}
          {/* BR-86: closed, never deleted. The badge is how a manager tells a
              person who left from one who is simply off shift. */}
          {detail.isActive ? null : <Badge tone="warning">{t("pickers.deactivated")}</Badge>}
          {detail.clockedIn ? <Badge tone="done">{t("pickers.stillOnShift")}</Badge> : null}
        </div>
      </div>

      {/* BR-51: positions finished, never units. A ten-unit position scores 1. */}
      <section className="flex flex-wrap gap-10">
        <Figure label={t("common.today")} value={detail.stats.today} />
        <Figure label={t("common.week")} value={detail.stats.week} />
        <Figure label={t("common.month")} value={detail.stats.month} />
      </section>

      <Card as="section" tone="muted">
        <p className="text-body text-neutral-700">{t("pickers.whyNoMispickRate")}</p>
      </Card>

      <div className="grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-3 font-semibold">{t("pickers.discrepanciesRaised")}</h2>
          {/* Counted over the same windows as the positions above, so the two
              read side by side: "eleven positions today, two problems" is a
              sentence a manager can act on. */}
          <div className="flex flex-wrap gap-8">
            <Figure label={t("common.today")} value={detail.discrepancyStats.today} small />
            <Figure label={t("common.week")} value={detail.discrepancyStats.week} small />
            <Figure label={t("common.month")} value={detail.discrepancyStats.month} small />
          </div>

          {detail.discrepancies.length === 0 ? (
            <p className="mt-4 text-body text-neutral-500">{t("pickers.noDiscrepancies")}</p>
          ) : (
            <ul className="mt-4 flex flex-col gap-2">
              {detail.discrepancies.map((raised) => (
                <li
                  key={raised.id}
                  className="rounded-[var(--radius-control)] border border-neutral-300 bg-white p-3"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="font-medium">{raised.itemName}</span>
                    <span className="text-meta text-neutral-500 tabular-nums">
                      {formatDateTime(raised.reportedAt)}
                    </span>
                  </div>
                  <p className="mt-1 text-body text-neutral-600">
                    {t(DISCREPANCY_LABEL[raised.type])} · {raised.orderNumber}
                    {raised.type === "insufficient_qty"
                      ? ` · ${raised.qtyFound} / ${raised.qtyRequired}`
                      : ""}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section>
          <h2 className="mb-3 font-semibold">{t("pickers.timePerPosition")}</h2>
          {detail.timing.sample === 0 || detail.timing.medianSeconds === null ? (
            <p className="text-body text-neutral-500">{t("pickers.noTiming")}</p>
          ) : (
            <>
              <div className="flex flex-wrap gap-8">
                <div>
                  <p className="text-label text-neutral-500">{t("pickers.median")}</p>
                  <p className="text-display font-semibold">
                    {duration(detail.timing.medianSeconds, t)}
                  </p>
                </div>
                {/* R-12, and the uncomfortable one. Every bottle of a product
                    carries the same barcode, so seven scans of one bottle look
                    exactly like seven bottles — implausibly fast is the only
                    detectable signal there is. It is a prompt to go and look,
                    never a verdict: a one-unit position genuinely is quick. */}
                <div>
                  <p className="text-label text-neutral-500">{t("pickers.fastest")}</p>
                  <p className="text-display font-semibold text-neutral-600">
                    {detail.timing.fastestSeconds === null
                      ? "—"
                      : duration(detail.timing.fastestSeconds, t)}
                  </p>
                </div>
              </div>
              <p className="mt-2 text-meta text-neutral-500">
                {t("pickers.sample", { count: detail.timing.sample })}
              </p>
            </>
          )}

          <h2 className="mt-8 mb-3 font-semibold">{t("profile.byMonth")}</h2>
          <p className="mb-2 text-meta text-neutral-500">{t("profile.positionsDone")}</p>
          {activity.isPending ? (
            <Spinner label={t("common.loading")} size="sm" />
          ) : months.every((m) => m.completed === 0) ? (
            <EmptyState message={t("profile.noActivity")} />
          ) : (
            <ul className="flex flex-col gap-2">
              {months.map((month) => (
                <li key={month.month} className="flex flex-col gap-1">
                  <div className="flex items-baseline justify-between gap-4 text-body">
                    <span>{monthLabel(month.month, t)}</span>
                    <span className="font-semibold tabular-nums">{month.completed}</span>
                  </div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-neutral-100">
                    <div
                      className="h-full rounded-full bg-neutral-900"
                      style={{ width: `${Math.round((month.completed / busiest) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <div className="grid gap-8 lg:grid-cols-2">
        <section>
          <h2 className="mb-3 font-semibold">{t("pickers.recentPositions")}</h2>
          {detail.recentPositions.length === 0 ? (
            <p className="text-body text-neutral-500">{t("profile.noActivity")}</p>
          ) : (
            /* No header row, deliberately. Four columns whose meaning is
               obvious from the values — a name, an order number, a count, a
               time — and the heading above the section already says what the
               list is. `label` announces it for a screen reader, which is what
               the headings would otherwise have been doing. */
            <Table label={t("pickers.recentPositions")}>
              <tbody>
                {detail.recentPositions.map((row) => (
                  <Tr key={row.id}>
                    <Td>{row.itemName}</Td>
                    <Td muted numeric>
                      {row.orderNumber}
                    </Td>
                    <Td align="right" numeric>
                      {row.qty}
                    </Td>
                    <Td align="right" numeric muted>
                      {row.completedAt ? formatDateTime(row.completedAt) : "—"}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </section>

        <section>
          <h2 className="mb-3 font-semibold">{t("pickers.shiftHistory")}</h2>
          {detail.shifts.length === 0 ? (
            <p className="text-body text-neutral-500">{t("profile.noActivity")}</p>
          ) : (
            <Table label={t("pickers.shiftHistory")}>
              <tbody>
                {detail.shifts.map((shift) => (
                  <Tr key={shift.id}>
                    <Td numeric>{formatDateTime(shift.clockedInAt)}</Td>
                    <Td align="right" numeric>
                      {shift.clockedOutAt ? (
                        formatDateTime(shift.clockedOutAt)
                      ) : (
                        // BR-04 keeps a shift open while a position is held, so
                        // an open row is ordinary rather than a fault.
                        <span className="text-neutral-500">{t("pickers.stillOnShift")}</span>
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </section>
      </div>
    </div>
  );
}

function Figure({ label, value, small = false }: { label: string; value: number; small?: boolean }) {
  return (
    <div>
      <p className="text-label text-neutral-500">{label}</p>
      <p className={[small ? "text-title" : "text-display", "font-semibold tabular-nums"].join(" ")}>
        {value}
      </p>
    </div>
  );
}
