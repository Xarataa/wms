/**
 * A raised surface — one shell, where the two applications had seven.
 *
 * They differed in every way a shell can: `border` against `ring-1`,
 * `neutral-200` against `neutral-300`, `p-4` against `p-5`, and `rounded-lg` in
 * the manager against `rounded-xl` in the picker. Nothing chose any of that; it
 * is what happens when the same shape is written seven times months apart.
 *
 * **The radius is `--radius-surface` for both applications now**, so the
 * manager's cards move from 8 px to 12 px and match the picker's. That is the
 * one visible change in adopting this, and it is the point of having a radius
 * rule at all: a card is a card on both screens.
 *
 * **Hairline, never a shadow.** Shadows are reserved for things that float over
 * the page — the modal and the picker's sheet. A card sits *in* the page, it
 * holds up under office lighting, and a border survives the manager's print
 * stylesheet where a shadow silently does not.
 *
 * `tone` is the same four-role vocabulary the badges use, minus the two that
 * make no sense on a surface: nothing is a `done` card, and a whole card
 * turning `danger` would be shouting.
 */

import type { ReactNode } from "react";

export type CardTone = "default" | "attention" | "muted";

/**
 * The edge is `neutral-300`, a step darker than it was.
 *
 * `neutral-200` is a fine rule *on white* — it is what the table rows use. A
 * card edge is not on white: it sits between the card and the page behind it,
 * and the picker's page is `neutral-100`. Measured on the running app that put
 * the outline at **1.16:1 against its own background**, so the cards read as
 * soft patches rather than as objects with edges. The manager's page is a shade
 * lighter and it was only 1.21:1 there.
 *
 * A step along the same ramp, for the same reason the table rows moved: a line
 * nobody can see is not a lighter line, it is an absent one.
 */
const TONES: Record<CardTone, string> = {
  default: "border-neutral-300 bg-white",
  /**
   * A person owes a decision about this one. Doc 05 §3.3's fifteen-minute
   * hold, and the barcode import's "these work but are not in the file yet".
   *
   * Doc 05 §6: never colour alone. The tone is always accompanied — a badge
   * with words, or a duration on screen — and is never the only thing saying
   * that this card is different from the one above it.
   */
  attention: "border-attention-400 bg-attention-50",
  /** Settled, resolved, written off. Done with, kept for the record. */
  muted: "border-neutral-300 bg-neutral-50",
};

export interface CardProps {
  readonly tone?: CardTone;
  /**
   * `article` for a card that stands alone and would make sense lifted out of
   * the list — a flawed item, an issue. `div` for a panel that only means
   * something in place.
   */
  readonly as?: "div" | "article" | "section";
  readonly children: ReactNode;
}

export function Card({ tone = "default", as: Tag = "div", children }: CardProps) {
  return (
    <Tag className={`rounded-[var(--radius-surface)] border p-4 ${TONES[tone]}`}>{children}</Tag>
  );
}
