/**
 * The manager's dense tables, given one shape. Doc 05 §3.1, doc 08 §3.4.
 *
 * Eight files hand-roll a `<table>`, and what they disagree about is not
 * interesting — it is `py-2` against `py-2.5` against `py-1.5`, `pr-3` against
 * `pr-4`, a header rule that four of them draw and one does not, and a row rule
 * that appears on some tables and not others. Nothing chose any of it. It is
 * what happens when the same three lines are typed eight times over a month.
 *
 * **This is not a `DataTable`, and doc 08 §3.4 asks for it not to be.** The
 * eight tables genuinely differ: one has expandable rows, one a footer of
 * totals, one grouped headers, one a checkbox column that drives a print job.
 * A configuration object wide enough to describe all of that would be harder to
 * read than the markup it replaced, and every new column would be a new option.
 * So the markup stays where it is and only the *styling* moves here — these are
 * `<th>` and `<td>` with the argument already had.
 *
 * The row rhythm comes from `--row-py`, which is a density token like every
 * control height: 10 px at the manager's desk, 16 px if one of these ever has
 * to be read on a phone.
 *
 * **The size is `body`, and it costs about a row per screenful.** Doc 08 §2 took
 * that trade deliberately when it set `body` to 15 px: Georgian carries more
 * detail per glyph than Latin and 14 px is tight for it, and doc 05 §6 asks for
 * a review in both languages. What doc 08 §3.2 warns against is the *blanket*
 * replacement — which is why the header cells are `label` rather than inheriting
 * this, and why the numbers below still set their own alignment.
 */

import type { ReactNode } from "react";

export interface TableProps {
  readonly children: ReactNode;
  /** Announces the table to a screen reader where no heading above it does. */
  readonly label?: string;
}

export function Table({ children, label }: TableProps) {
  return (
    /*
     * The scroll lives here, on a wrapper, and not on the page.
     *
     * A dense table is the one thing in the manager app that legitimately
     * exceeds its column — the reports movement table has nine — and a page
     * that scrolls sideways takes its own navigation with it. This keeps the
     * overflow inside the table's own box.
     */
    <div className="overflow-x-auto">
      <table aria-label={label} className="w-full border-collapse text-body">
        {children}
      </table>
    </div>
  );
}

interface CellProps {
  readonly children?: ReactNode;
  /** Numbers go right, so their digits line up against each other. */
  readonly align?: "left" | "right";
  readonly colSpan?: number;
  readonly scope?: "col" | "row";
}

const PAD = "py-[var(--row-py)] pr-4 last:pr-0";

/**
 * A header cell.
 *
 * `label` rather than the table's `body`, and `neutral-500` rather than ink: a
 * column heading is read once to find the column and then never again, and
 * setting it at the same weight as the data is how a table starts reading as a
 * form to fill in — which is the note `983afe8` made about the orders screen.
 */
export function Th({ children, align = "left", colSpan, scope = "col" }: CellProps) {
  return (
    <th
      scope={scope}
      colSpan={colSpan}
      className={[
        PAD,
        // A step above the row rules, so the headings still separate from the
        // data now that the rows themselves are visible.
        "border-b border-neutral-300 text-label font-medium text-neutral-500",
        align === "right" ? "text-right" : "text-left",
      ].join(" ")}
    >
      {children}
    </th>
  );
}

export interface TdProps extends CellProps {
  /** `tabular-nums`, so a column of figures does not shuffle as it updates. */
  readonly numeric?: boolean;
  /** Secondary detail — a timestamp, a note beside the thing itself. */
  readonly muted?: boolean;
  /**
   * A raw code rather than language: a barcode's digits, an import filename.
   *
   * Monospaced and a step down, because these are read digit by digit against
   * something printed rather than as words.
   */
  readonly mono?: boolean;
}

export function Td({
  children,
  align = "left",
  colSpan,
  numeric = false,
  muted = false,
  mono = false,
}: TdProps) {
  return (
    <td
      colSpan={colSpan}
      className={[
        PAD,
        align === "right" ? "text-right" : "",
        numeric ? "tabular-nums" : "",
        muted ? "text-neutral-600" : "",
        mono ? "font-mono text-meta" : "",
      ].join(" ")}
    >
      {children}
    </td>
  );
}

export interface TrProps {
  readonly children: ReactNode;
  /**
   * The hairline under the row. Off for the last row of a group, and for the
   * expanded detail that belongs to the row above it.
   */
  readonly divided?: boolean;
  /** A row the eye should skip — resolved, written off, kept for the record. */
  readonly muted?: boolean;
}

export function Tr({ children, divided = true, muted = false }: TrProps) {
  return (
    <tr
      className={[
        /*
         * Lighter than the header's rule, but not invisible.
         *
         * This was `neutral-100` — #f5f5f5 on white, which is a 2% step and
         * reads as no line at all. Driven on the people screen at a normal
         * viewing distance the rows ran together into one block, and the
         * argument below ("a row of equally heavy lines turns a list back into
         * a grid") had been taken one shade too far: the answer to that is a
         * *lighter* rule than the header's, not an absent one.
         *
         * `neutral-200` here against `neutral-300` on the header keeps the
         * hierarchy — the heavy line still separates the headings from the
         * data — and both are values the palette already uses, so this is a
         * step on the existing ramp rather than a new grey.
         */
        divided ? "border-b border-neutral-200" : "",
        muted ? "bg-neutral-50" : "",
      ].join(" ")}
    >
      {children}
    </tr>
  );
}
