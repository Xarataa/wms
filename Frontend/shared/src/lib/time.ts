/**
 * Time. Doc 05 section 1, doc 02 section 5.2, BR-50.
 *
 * The backend stores UTC and sends ISO strings ending in `Z`. Every one of them
 * renders in **Asia/Tbilisi**, never raw UTC and never the browser's guess.
 *
 * The browser's guess is the trap. `new Date(iso).toLocaleTimeString()` uses
 * whatever zone the device is set to, which is Tbilisi on a warehouse phone and
 * therefore looks correct in every test - right up to the laptop that somebody
 * has left on a different zone, or a phone that has not picked up a DST change.
 * BR-50 groups orders by the Tbilisi calendar day, so a clock that disagrees
 * puts an order in the wrong day's work. The zone is named explicitly in one
 * place here, and nothing calls a locale method without it.
 *
 * Georgia has not observed daylight saving since 2005 and sits at UTC+4 all
 * year, so no formatting here has a DST seam to fall into. That is a fact about
 * today, not a guarantee - which is why the zone is named rather than the
 * offset hard-coded.
 */

/** Doc 02 section 5.2. The single source of the zone for the whole frontend. */
export const WAREHOUSE_TIME_ZONE = "Asia/Tbilisi";

/** Shown where a timestamp does not exist - an order never completed, a shift still open. */
export const NO_TIME = "—";

/**
 * Parse an ISO string from the API.
 *
 * Returns `null` rather than an `Invalid Date`, because `Invalid Date` formats
 * as the string "Invalid Date" and would reach a picker's screen looking like a
 * label somebody meant to write.
 */
export function parseInstant(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function partsIn(date: Date): Record<string, string> {
  const formatter = new Intl.DateTimeFormat("en-GB", {
    timeZone: WAREHOUSE_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });

  const parts: Record<string, string> = {};
  for (const { type, value } of formatter.formatToParts(date)) parts[type] = value;
  return parts;
}

/** `"07:21"`. Twenty-four hour, because a warehouse shift crosses noon. */
export function formatTime(iso: string | null | undefined): string {
  const date = parseInstant(iso);
  if (!date) return NO_TIME;

  const { hour = "00", minute = "00" } = partsIn(date);
  return `${hour}:${minute}`;
}

/**
 * `"18.08.2026"`. Day first, dots, which is how dates are written in Georgia.
 *
 * Deliberately not `Intl.DateTimeFormat("ka-GE")`: its output has changed
 * between ICU versions, and a date format that differs between a manager's
 * browser and the exported spreadsheet is a support call.
 */
export function formatDate(iso: string | null | undefined): string {
  const date = parseInstant(iso);
  if (!date) return NO_TIME;

  const { day = "01", month = "01", year = "1970" } = partsIn(date);
  return `${day}.${month}.${year}`;
}

/** `"18.08.2026 07:21"`. */
export function formatDateTime(iso: string | null | undefined): string {
  const date = parseInstant(iso);
  if (!date) return NO_TIME;
  return `${formatDate(iso)} ${formatTime(iso)}`;
}

/**
 * The Tbilisi calendar day an instant falls in, as `"2026-08-18"`.
 *
 * BR-50 groups a distributor's orders by this, so it must be computed in
 * Tbilisi rather than by slicing the UTC string. An order received at 22:30 UTC
 * on the 17th belongs to the 18th here - four hours later, next day - and
 * `iso.slice(0, 10)` would file it under the wrong day's work every evening.
 */
export function warehouseDay(iso: string | null | undefined): string | null {
  const date = parseInstant(iso);
  if (!date) return null;

  const { year = "1970", month = "01", day = "01" } = partsIn(date);
  return `${year}-${month}-${day}`;
}

/** True when an instant falls on today's Tbilisi date. */
export function isToday(iso: string | null | undefined, now: Date = new Date()): boolean {
  const day = warehouseDay(iso);
  return day !== null && day === warehouseDay(now.toISOString());
}

/**
 * Whole minutes between an instant and now, floored, never negative.
 *
 * Clamped at zero because a phone's clock drifts: a position claimed one second
 * ago can arrive with a timestamp a few seconds in the future, and
 * `"held for -1 min"` on a manager's dashboard reads as a bug in the app rather
 * than a wrong clock.
 */
export function minutesSince(iso: string | null | undefined, now: Date = new Date()): number | null {
  const date = parseInstant(iso);
  if (!date) return null;
  return Math.max(0, Math.floor((now.getTime() - date.getTime()) / 60_000));
}

/**
 * How long something has been held, for the dashboard. `"7 წთ"`, `"1:05"`.
 *
 * Doc 05 section 3.3: a position held over fifteen minutes highlights amber, so
 * this has to stay readable at a glance across the whole range a stuck position
 * covers - from a minute to most of a shift.
 */
export function formatDuration(
  iso: string | null | undefined,
  labels: { minute: string; hour: string },
  now: Date = new Date(),
): string {
  const minutes = minutesSince(iso, now);
  if (minutes === null) return NO_TIME;

  if (minutes < 60) return `${minutes} ${labels.minute}`;

  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return `${hours} ${labels.hour} ${String(remainder).padStart(2, "0")} ${labels.minute}`;
}
