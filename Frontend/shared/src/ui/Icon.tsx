/**
 * The drawn set. Doc 05 §2.2, §6.
 *
 * Two visual languages were running side by side: hand-drawn line icons in the
 * picker's bottom bar, and **emoji** on the order cards — 🚚 🏪 ⇄ ● ▲. Emoji are
 * not a design decision. They render as whatever the phone's font happens to
 * carry, they cannot be restyled, they cannot take `currentColor`, and the
 * warehouse's Androids do not all agree on what they look like.
 *
 * One grid, one stroke, one file:
 *
 * - **24 × 24, 1.75 stroke, round caps and joins, no fills.** Reads at 16 px in
 *   a table cell and at 24 px in the picker's tab bar without a second drawing.
 * - **Always `currentColor`.** An icon inside a danger badge is red because the
 *   badge is; no icon carries its own palette.
 * - **`aria-hidden` unless told otherwise.** Doc 05 §6's "never colour alone"
 *   has a twin: never *shape* alone. An icon accompanies a word, and the word
 *   is what a screen reader reads. Where one genuinely stands by itself — a
 *   back arrow, a close cross — `title` gives it a name and it stops being
 *   decorative.
 *
 * Inline paths rather than a `<use>` sprite: both applications are static
 * exports served from one origin, and two sprites on one page is a fragment-id
 * collision waiting to happen.
 */

import type { ReactNode } from "react";

export type IconName =
  | "order"
  | "oils"
  | "parts"
  | "driver"
  | "shop"
  | "scan"
  | "barcode"
  | "return"
  | "shelf"
  | "search"
  | "picker"
  | "team"
  | "group"
  | "clock"
  | "report"
  | "print"
  | "flawed"
  | "urgent"
  | "high"
  | "warning"
  | "blocked"
  | "lock"
  | "done"
  | "doneAll"
  | "chevron"
  | "back"
  | "forward"
  | "close"
  | "plus"
  | "minus";

const PATHS: Record<IconName, ReactNode> = {
  order: (
    <>
      <path d="M8 6h11M8 12h11M8 18h11" />
      <path d="M4 6h.01M4 12h.01M4 18h.01" />
    </>
  ),
  oils: <path d="M12 3.6c3.4 3.9 5.4 6.5 5.4 9.4a5.4 5.4 0 0 1-10.8 0c0-2.9 2-5.5 5.4-9.4Z" />,
  parts: (
    <>
      <path d="M12 3.8 19 7.9v8.2L12 20.2 5 16.1V7.9Z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  driver: (
    <>
      <path d="M3 16.5V7h10v9.5" />
      <path d="M13 11h3.6l3.4 3.4v2.1H13" />
      <circle cx="7" cy="17.5" r="1.9" />
      <circle cx="16.6" cy="17.5" r="1.9" />
      <path d="M8.9 17.5h5.8" />
    </>
  ),
  shop: (
    <>
      <path d="M4.5 10v9h15v-9" />
      <path d="M3 10 5 4.8h14L21 10" />
      <path d="M9.8 19v-4.6h4.4V19" />
    </>
  ),
  scan: (
    <>
      <path d="M4 8.5V6a2 2 0 0 1 2-2h2.5" />
      <path d="M20 8.5V6a2 2 0 0 0-2-2h-2.5" />
      <path d="M4 15.5V18a2 2 0 0 0 2 2h2.5" />
      <path d="M20 15.5V18a2 2 0 0 1-2 2h-2.5" />
      <path d="M3.5 12h17" />
    </>
  ),
  barcode: <path d="M4 5.5v13M7.2 5.5v13M10.2 5.5v13M13.6 5.5v13M17 5.5v13M20 5.5v13" />,
  return: (
    <>
      <path d="M9 14.5 4 9.5l5-5" />
      <path d="M4 9.5h10.5a5 5 0 0 1 0 10H9" />
    </>
  ),
  shelf: (
    <>
      <path d="M3 4v16M21 4v16M3 8.5h18M3 15.5h18" />
      <path d="M7.5 8.5V6h4v2.5M12.5 15.5V13h4v2.5" />
    </>
  ),
  search: (
    <>
      <circle cx="10.8" cy="10.8" r="6" />
      <path d="m19.5 19.5-4.4-4.4" />
    </>
  ),
  picker: (
    <>
      <circle cx="12" cy="8" r="3.4" />
      <path d="M5.2 20a6.8 6.8 0 0 1 13.6 0" />
    </>
  ),
  team: (
    <>
      <circle cx="9" cy="8.4" r="3" />
      <path d="M3.5 19.5a5.5 5.5 0 0 1 11 0" />
      <path d="M16 6.2a3 3 0 0 1 0 5.9" />
      <path d="M17.4 14.6a5.5 5.5 0 0 1 3.1 4.9" />
    </>
  ),
  /** BR-10, BR-11: several orders for one distributor, one trip for a picker. */
  group: (
    <>
      <path d="M7.5 9h9M7.5 9l3-3M7.5 9l3 3" />
      <path d="M16.5 15h-9M16.5 15l-3-3M16.5 15l-3 3" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 7.4V12l3.2 2" />
    </>
  ),
  report: (
    <>
      <path d="M6 3.5h7.5L18 8v12.5H6Z" />
      <path d="M13.2 3.5V8H18" />
      <path d="M9 13h6M9 16.5h4" />
    </>
  ),
  print: (
    <>
      <path d="M7 8.5V3.8h10v4.7" />
      <path d="M7 17.5H5a1.5 1.5 0 0 1-1.5-1.5v-5A1.5 1.5 0 0 1 5 9.5h14a1.5 1.5 0 0 1 1.5 1.5v5a1.5 1.5 0 0 1-1.5 1.5h-2" />
      <path d="M7 14.5h10v5.7H7Z" />
    </>
  ),
  /** A damaged box, not a warning triangle — the triangle is every warning. */
  flawed: (
    <>
      <path d="M4.5 7.6 12 4l7.5 3.6v8.8L12 20l-7.5-3.6Z" />
      <path d="M12 9v3.6M12 15.8h.01" />
    </>
  ),
  /**
   * Two chevrons against `high`'s one, so the pair reads as a scale rather
   * than as two unrelated marks. BR-71 sorts urgent above high above normal,
   * and the shapes say the same thing.
   */
  urgent: (
    <>
      <path d="m6 12.5 6-6 6 6" />
      <path d="m6 18.5 6-6 6 6" />
    </>
  ),
  high: <path d="m6 15.5 6-6 6 6" />,
  /**
   * The triangle, and it is the only one — `flawed` gives up the shape for
   * exactly this reason.
   *
   * The picker's lock banner and the shelf-found warning both drew a `⚠`
   * character. That is the same trap the emoji were: it renders in whatever
   * face the phone reaches for, at whatever weight, and beside a drawn icon it
   * reads as a different hand.
   */
  warning: (
    <>
      <path d="M12 4.4 21 19.8H3Z" />
      <path d="M12 10v4.1M12 17.2h.01" />
    </>
  ),
  blocked: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="m6.6 6.6 10.8 10.8" />
    </>
  ),
  /**
   * BR-01: somebody else holds this position, and doc 05 §2.2 makes the pairing
   * explicit — grey **and a lock** is another picker's work, where yellow is
   * your own. The lock is half of that signal, so it cannot be a character the
   * device supplies.
   */
  lock: (
    <>
      <path d="M6.2 10.6h11.6v9.2H6.2Z" />
      <path d="M8.7 10.6V7.9a3.3 3.3 0 0 1 6.6 0v2.7" />
      <path d="M12 14.1v2.3" />
    </>
  ),
  done: <path d="m5 12.6 4.8 4.8L19 6.8" />,
  /**
   * Two ticks, for the end of a position rather than the end of a scan.
   *
   * Doc 05 §2.7 finishes on `12 / 12` and a green screen, and that green means
   * something different from the one before it: not "counted" but "stop
   * scanning and take this to the order". A second tick is the smallest way to
   * say a different thing in the same voice.
   */
  doneAll: (
    <>
      <path d="m2.5 12.6 4.3 4.3L15.3 8.4" />
      <path d="m10.2 16.9 1.8 1.8 8.5-8.5" />
    </>
  ),
  chevron: <path d="m6 9 6 6 6-6" />,
  back: <path d="M19 12H5M11 18l-6-6 6-6" />,
  /** `back`'s mirror. The lock banner's way out of the lock (BR-02). */
  forward: <path d="M5 12h14M13 6l6 6-6 6" />,
  /**
   * Dismissal, and deliberately not `blocked`.
   *
   * A cross inside a circle is a refusal — it is what a rejected scan wears.
   * A bare cross closes a sheet. Two marks because they are two meanings, and
   * the collection sheet had one character doing both jobs.
   */
  close: <path d="M6.4 6.4 17.6 17.6M17.6 6.4 6.4 17.6" />,
  /**
   * The steppers on the discrepancy and returns screens.
   *
   * BR-03 is why these exist at all and why they are not a number field: there
   * is no manual quantity input anywhere a scan could happen. Where a picker
   * genuinely counts by hand — how many they found, how many came back — the
   * control is two large targets, because the phone is in one hand.
   */
  plus: <path d="M12 5.5v13M5.5 12h13" />,
  minus: <path d="M5.5 12h13" />,
};

export interface IconProps {
  readonly name: IconName;
  /**
   * `inline` follows the text it sits beside, so an icon in a 12 px badge and
   * one in a 16 px button need no separate sizes. `standalone` is a fixed 24 px
   * for the places an icon is the thing rather than an accompaniment — the
   * picker's tab bar, the manager's sidebar.
   *
   * `feedback` is the full-screen confirmation, and it exists so those two
   * screens stop sizing a mark by setting a font size on its wrapper. The scan
   * flash was `text-7xl` and the returns screen `text-6xl`, which is 90 px
   * against 60 px for the same gesture — the app confirming something big — and
   * nobody chose the difference. One size, because there is one gesture.
   */
  readonly size?: "inline" | "standalone" | "feedback";
  /**
   * A name, for an icon carrying meaning on its own.
   *
   * Leaving it off is the common and correct case: the icon sits next to a
   * word, and announcing both says everything twice.
   */
  readonly title?: string;
}

export function Icon({ name, size = "inline", title }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      className={
        size === "feedback"
          ? "size-20 shrink-0"
          : size === "standalone"
            ? "size-6 shrink-0"
            : "inline-block size-[1.25em] shrink-0 align-[-0.2em]"
      }
    >
      {PATHS[name]}
    </svg>
  );
}
