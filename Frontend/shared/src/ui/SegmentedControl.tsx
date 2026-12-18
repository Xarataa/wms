"use client";

/**
 * A single-select control, written as a row of buttons rather than a `<select>`.
 *
 * Extracted because the manager app drew it four times — the orders status
 * filter, the catalogue's filter tabs, a product's department and a picker's
 * team — and the four copies had already drifted: two set `w-fit` and two did
 * not, one disabled the whole control while another disabled options
 * individually, and none of them gave the group a name a screen reader could
 * announce.
 *
 * **Then the picker turned out to have two more** — the team/all and
 * active/past switches on `/orders`, and the language toggle on `/profile` —
 * which is what `fullWidth` below is for. Six copies of one control, and the
 * pair on `/orders` had already stopped matching the one on `/profile`.
 *
 * **A seventh thing looks like this and is not one.** The report's date presets
 * — this month, last month, last 30 days — sit in the same ring with the same
 * dividers, but nothing there is *selected*: each one sets two dates and no
 * state says which was pressed. Folding it in would have meant inventing a
 * selection the screen does not have. It stays where it is.
 *
 * Buttons rather than a dropdown wherever it is used: there are two or three
 * options, they fit on one line, and the current one is readable without
 * opening anything.
 */

import type { ReactNode } from "react";

export interface SegmentedOption<T extends string> {
  readonly value: T;
  readonly label: ReactNode;
  /**
   * A count beside the label. The catalogue badges its two queues.
   *
   * Styled here rather than by the caller, because it has to invert on the
   * selected option and the caller would otherwise be reaching back into this
   * component's colours to work out how.
   *
   * Falsy is not rendered: a grey zero on every tab is noise, and a badge that
   * is always there stops being read.
   */
  readonly badge?: ReactNode;
  /** This one option cannot be chosen — the team control disables the current one. */
  readonly disabled?: boolean;
}

export interface SegmentedControlProps<T extends string> {
  /**
   * Names the group for a screen reader. Required rather than optional: four
   * of these shipped without one, and "button, pressed" three times in a row
   * says nothing about what is being chosen.
   */
  readonly label: string;
  readonly value: T | null;
  readonly options: ReadonlyArray<SegmentedOption<T>>;
  readonly onChange: (value: T) => void;
  /** The whole control, while a change is in flight. */
  readonly disabled?: boolean;
  /**
   * The selected value is a default nobody has confirmed yet (BR-36).
   *
   * A new article is created as `parts` because something had to be chosen,
   * and until a manager confirms it the oils team never sees an oil. So the
   * selected option renders in `attention` rather than in ink: it is a
   * decision owed, which is exactly what that colour means everywhere else.
   */
  readonly unconfirmed?: boolean;
  /**
   * Fill the width instead of hugging the labels.
   *
   * The picker had a sixth copy of this control — `role="tablist"`, a track,
   * `flex-1` on each option — and the only thing it did that this one could not
   * was stretch. On a phone that is not decoration: doc 05 §2.2 puts every
   * primary action in the bottom third and asks for targets a thumb can find
   * without looking, and two half-width switches stacked above a list is how
   * that screen is laid out.
   *
   * A prop rather than reading the density, because the manager's reports
   * screen would want it too and the desk is not what decides this — the
   * enclosing layout is.
   */
  readonly fullWidth?: boolean;
}

export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
  disabled = false,
  unconfirmed = false,
  fullWidth = false,
}: SegmentedControlProps<T>) {
  return (
    <div
      role="group"
      aria-label={label}
      className={[
        // `control-edge`: the track is this control's boundary, and WCAG
        // 1.4.11 puts a 3:1 floor under it. See theme.css.
        "flex rounded-[var(--radius-control)] ring-1 ring-control-edge ring-inset",
        fullWidth ? "w-full" : "w-fit",
      ].join(" ")}
    >
      {options.map((option) => {
        const current = option.value === value;

        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={current}
            disabled={disabled || option.disabled}
            onClick={() => onChange(option.value)}
            className={[
              // Sizing comes from the density on `<html>`, like every other
              // control — so this is 36 px at a desk and 56 px on a phone
              // without the caller choosing.
              "inline-flex items-center justify-center gap-1.5",
              "min-h-[var(--control-h)] px-[var(--control-px)]",
              "text-[length:var(--control-text)] leading-[var(--control-leading)]",
              "first:rounded-l-[var(--radius-control)] last:rounded-r-[var(--radius-control)]",
              "transition-colors disabled:cursor-not-allowed",
              /*
               * `flex-auto`, not `flex-1`, and `min-w-0` beside it.
               *
               * `flex-1` is `flex: 1 1 0%` — every segment gets an equal share
               * of the track regardless of what it says. Two Georgian labels
               * are rarely the same length, so the longer one is handed the
               * same width as the shorter one and takes the difference out of
               * the page: measured on the picker's status switch at 375 px,
               * a 343 px track gave each segment 171.6 px where the second
               * needed 193.4, and the button hung 17 px past its own container.
               *
               * `flex-auto` is `flex: 1 1 auto` — each segment starts at its
               * content width and the slack is shared out from there, so the
               * control still fills the width and a long label is no longer
               * charged for a short one.
               *
               * `min-w-0` is the guarantee behind it. A flex item's automatic
               * minimum size is its content, so without this a segment cannot
               * shrink at all and a label long enough to beat the whole track
               * widens the page instead — which on a phone drags the fixed
               * navigation off the screen with it.
               */
              fullWidth ? "min-w-0 flex-auto" : "",
              current
                ? unconfirmed
                  ? "bg-attention-100 font-semibold text-attention-900"
                  : "bg-neutral-900 font-semibold text-white"
                : "text-neutral-700 hover:bg-neutral-50 disabled:opacity-50",
            ].join(" ")}
          >
            {/* `min-w-0` above lets the segment shrink, so something has to say
                what the text does when it has to give way. It wraps, and only
                breaks a word when the word itself is wider than the segment.

                Not `truncate`. That was tried and measured: it sets
                `whitespace-nowrap`, which took the picker's two-word Georgian
                labels — `ჩემი განყოფილება`, wrapping quietly onto two lines
                inside a 56 px control that is a *min* height — and clipped
                them instead, 16 px off one and 13 px off the other. Georgian
                runs long and its labels here are phrases, not words: wrapping
                is what this control has always relied on. */}
            <span className="min-w-0 break-words">{option.label}</span>
            {option.badge ? (
              <span
                className={[
                  // `shrink-0` is the other half of the line above: the label
                  // can only give way if the badge refuses to.
                  "min-w-5 shrink-0 rounded-full px-1.5 text-center text-meta font-semibold tabular-nums",
                  current ? "bg-black/25 text-white" : "bg-neutral-200 text-neutral-700",
                ].join(" ")}
              >
                {option.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
