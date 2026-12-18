/**
 * Badge. Doc 05 §2.2, §6.
 *
 * **Never colour alone.** Doc 05 §6 is explicit: red and green are the most
 * common colour-blindness pairing and this app uses them for its primary
 * signals, so every badge carries text, and the ones that mean something
 * carry a shape too. A green dot on its own is invisible to roughly one man in
 * twelve on a warehouse floor.
 */

import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "mine" | "locked" | "done" | "urgent" | "warning";

/*
 * the client's ramps, not Tailwind's stock ones.
 *
 * `amber` and `emerald` were borrowed while there was nothing else to reach
 * for. `attention` and `done` are matched to the red in `theme.css`, so a row
 * carrying a held badge, a done badge and an urgent one stops reading as three
 * unrelated products — which is what a badge column on the manager's orders
 * table actually is.
 *
 * Measured on their own fills rather than estimated, per doc 06 §11:
 * `attention-900` on `attention-100` is **8.84:1** and `done-900` on
 * `done-100` is **7.54:1**, both well clear of doc 05 §6's 4.5:1 — and these
 * are 12 px, which is the size that needed the check.
 */
/**
 * `mine` and `warning` are the same paint, and deliberately so.
 *
 * Doc 08 §2 gives `attention` exactly one job — a person owes a decision — so
 * a held position and a shelf-found return are the same colour by the rule
 * rather than by accident. Two names because the call sites mean two different
 * things by it and should be able to say which; one constant because a reader
 * finding two identical string literals would reasonably assume one of them was
 * meant to be different and go looking for the bug.
 */
const ATTENTION = "bg-attention-100 text-attention-900 ring-attention-300";

const TONES: Record<BadgeTone, string> = {
  neutral: "bg-neutral-100 text-neutral-700 ring-neutral-300",
  // Doc 05 §2.2: yellow = mine, grey + lock = someone else's, green = done.
  mine: ATTENTION,
  locked: "bg-neutral-100 text-neutral-600 ring-neutral-300",
  done: "bg-done-100 text-done-900 ring-done-300",
  urgent: "bg-red-100 text-red-900 ring-red-400",
  warning: ATTENTION,
};

export interface BadgeProps {
  readonly tone?: BadgeTone;
  /** Rendered before the label. Carries the meaning when colour cannot. */
  readonly icon?: ReactNode;
  /**
   * Hover text for a badge that summarises something.
   *
   * Never the *only* place a fact lives — a tooltip is invisible to a keyboard,
   * absent on a touchscreen, and unreadable to a screen reader that is not
   * looking for it. It is a shortcut for detail available elsewhere, such as
   * the order numbers behind a BR-11 group chip.
   */
  readonly title?: string;
  /**
   * Let the label break across lines.
   *
   * A badge is a short token and `whitespace-nowrap` is the contract that keeps
   * it one — so this is an escape hatch, not an option to weigh. It exists for
   * the one shape that legitimately is not a token: a **complete** list on the
   * screen whose job is to carry it, where truncating would lose the fact
   * rather than defer it. The BR-11 group chip on the picker's order detail is
   * that case and currently the only one.
   *
   * On a list or a table, cap the label and hand the rest to `title` instead.
   * An uncapped nowrap badge does not clip — it widens its page, and on a
   * 375 px phone it takes the fixed navigation off the screen with it.
   */
  readonly wrap?: boolean;
  readonly children: ReactNode;
}

export function Badge({ tone = "neutral", icon, title, wrap = false, children }: BadgeProps) {
  return (
    <span
      title={title}
      className={[
        "inline-flex items-center gap-1 rounded-[var(--radius-control)] px-2 py-0.5",
        "text-meta font-medium ring-1 ring-inset",
        wrap ? "text-left" : "whitespace-nowrap",
        TONES[tone],
      ].join(" ")}
    >
      {icon ? <span aria-hidden>{icon}</span> : null}
      {children}
    </span>
  );
}
