"use client";

/**
 * A quantity, set by thumb. Doc 05 §2.2, §2.7, §2.8.
 *
 * **This is not the manual quantity input BR-03 forbids, and the distinction is
 * the whole reason it is allowed to exist.** BR-03 rules out typing a number
 * where a *scan* decides it — there is no such field anywhere on the scan tab,
 * and none to disable, because the count comes from the server one barcode at a
 * time. What is left are the three places a picker genuinely counts by hand:
 * how many they found when the shelf was short (BR-18), how many units of good
 * stock came back (BR-26), and how many were damaged (BR-27). None of those has
 * a barcode to read the answer off.
 *
 * It was written three times — twice on the returns screen and once in the
 * collection sheet — and the three had already drifted apart in the way copies
 * do: two clamped their `+` against a maximum and one did not, and the typed
 * digit went through a different guard in each. One of those gaps was a real
 * defect, fixed in `de38c19` and only in the copy that had it.
 *
 * The clamping lives here now, on **both** paths into the value:
 *
 * - the buttons, which is the easy half, and
 * - **the typed digit**, which is the half that gets missed. A browser applies
 *   `min` and `max` to the spinner arrows and to form validation, and not to a
 *   number somebody types — so an input that trusts them is unbounded in
 *   practice.
 *
 * The marks are drawn (`plus`, `minus`) rather than typed. The minus was a
 * U+2212 character, which was the right character and still the wrong approach:
 * it left the phone's font deciding how heavy it looked next to a `+` from the
 * same face at the same size, and the two rarely agree.
 */

import { useState } from "react";

import { Icon } from "./Icon";
import { inputSurface } from "./surfaces";

export interface StepperProps {
  readonly value: number;
  readonly onChange: (value: number) => void;
  /** Names the number for a screen reader — the buttons say only ±1. */
  readonly label: string;
  readonly min: number;
  /**
   * Absent means unbounded, which is the returns case: a customer can bring
   * back more than one delivery's worth and the warehouse still has to record
   * what is on the counter.
   */
  readonly max?: number;
  readonly disabled?: boolean;
}

/** Both entry points clamp, and this is the only place either of them does. */
function clamp(next: number, min: number, max: number | undefined) {
  const floored = Math.max(min, Math.floor(Number.isFinite(next) ? next : min));
  return max === undefined ? floored : Math.min(max, floored);
}

export function Stepper({ value, onChange, label, min, max, disabled = false }: StepperProps) {
  /**
   * Whether the box is empty *because somebody is retyping it*.
   *
   * `Number("")` is `0`, not `NaN`, so a cleared field clamps to `min` — and
   * where the value already is `min`, that sets identical state, React skips
   * the render, and the box stays visibly blank while the form holds a number.
   * A picker backspacing to type `12` saw an empty field and no way to tell
   * what would be submitted.
   *
   * Held here rather than by lifting the whole field to a string: the number is
   * still the state, this is only the one keystroke where the two legitimately
   * disagree, and it is resolved on blur.
   */
  const [retyping, setRetyping] = useState(false);

  const commit = (next: number) => {
    setRetyping(false);
    onChange(clamp(next, min, max));
  };

  /**
   * Square, and sized from `--control-h-lg` like the screen's primary action.
   *
   * It was `min-h-16 min-w-16` — 64 px, from nowhere in particular. Doc 05 §2.2
   * asks for 56 px on any target and 72 px on the primary one; a picker adjusting
   * a count is doing the main thing on that screen, one-handed, so it takes the
   * larger of the two and takes it from the density rather than from a number
   * typed here.
   */
  const button = [
    "flex shrink-0 items-center justify-center rounded-[var(--radius-control)]",
    "min-h-[var(--control-h-lg)] min-w-[var(--control-h-lg)]",
    "bg-neutral-200 text-neutral-900 transition-colors hover:bg-neutral-300",
    // The focus ring the two buttons never had. Red, and offset, to match the
    // one `inputSurface` draws on the box between them — a keyboard crossing
    // this control should not change its mind about what focus looks like
    // halfway across.
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600",
    "disabled:cursor-not-allowed disabled:opacity-50",
  ].join(" ");

  return (
    /*
     * Named, because the buttons inside it are not.
     *
     * `aria-label="-1"` says what the button does and nothing about what it
     * does it to, and a screen reader arriving at one has no other way to find
     * out — the name is on the box, and the box is a sibling. This is the same
     * omission `SegmentedControl` was extracted to fix, in a component written
     * the same week.
     */
    <div role="group" aria-label={label} className="flex items-center gap-3">
      <button
        type="button"
        // ±1 rather than the field's name: a screen reader reading the group
        // has already said what the number is, and "decrease quantity found,
        // quantity found" is how that ends up sounding twice.
        aria-label="-1"
        disabled={disabled || value <= min}
        onClick={() => commit(value - 1)}
        className={button}
      >
        <Icon name="minus" size="standalone" />
      </button>

      <input
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        value={retyping ? "" : value}
        disabled={disabled}
        aria-label={label}
        onChange={(event) => {
          const raw = event.target.value;
          // Empty is somebody midway through a number, not a zero. Nothing is
          // committed until there is a digit to commit.
          if (raw === "") setRetyping(true);
          else commit(Number(raw));
        }}
        // Whatever they were in the middle of, they have left. The box goes
        // back to showing the number the form is actually holding.
        onBlur={() => setRetyping(false)}
        className={[
          inputSurface,
          "min-h-[var(--control-h-lg)] w-full",
          "text-center text-display font-bold tabular-nums",
        ].join(" ")}
      />

      <button
        type="button"
        aria-label="+1"
        disabled={disabled || (max !== undefined && value >= max)}
        onClick={() => commit(value + 1)}
        className={button}
      >
        <Icon name="plus" size="standalone" />
      </button>
    </div>
  );
}
