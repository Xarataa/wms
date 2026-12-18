"use client";

/**
 * The full-screen flash after every scan. Doc 05 §2.2, §6, BR-84.
 *
 * This is the app's primary feedback channel, and three of its properties are
 * rules rather than styling:
 *
 * - **Green or red, full screen, for at least 400 ms.** A picker is looking at
 *   a shelf, not at a phone. A toast in a corner is not seen.
 * - **No sound** (BR-84). A warehouse is loud and a chime is either inaudible
 *   or infuriating, and it is the one feedback a colleague two aisles away also
 *   hears.
 * - **Never colour alone** (doc 05 §6). Red and green are the most common
 *   colour-blindness pairing, and this is the channel that carries "counted"
 *   versus "wrong product" — so each state has a mark and words as well.
 *
 * It overlays rather than reflows. Doc 05 §6: no layout shift on feedback, so
 * the counter underneath does not jump while a thumb is heading for it.
 *
 * **The marks are drawn now.** They were `✓`, `✕` and `✓✓` typed as text, which
 * is the emoji problem wearing a quieter coat: at 90 px the phone's own font
 * decides the weight, the terminals and the optical size, and a warehouse
 * Android does not necessarily agree with the next one about any of it. This is
 * the one screen in the app where a mark carries meaning on its own for the
 * 400 ms before anybody has read the words, so it is the last place to let a
 * font decide what it looks like. Doc 08 §2 also keeps the serif off this
 * screen — nothing here is a name, it is a verdict.
 */

import { Icon } from "@wms/shared/ui";
import type { IconName } from "@wms/shared/ui";
import type { ReactNode } from "react";

export type FeedbackTone = "accepted" | "rejected" | "done";

export interface ScanFeedbackProps {
  readonly tone: FeedbackTone;
  readonly title: string;
  /** The server's own words for a refusal — it knows the excess, we do not. */
  readonly detail?: ReactNode;
}

const TONES: Record<FeedbackTone, { background: string; icon: IconName }> = {
  accepted: { background: "bg-done-600", icon: "done" },
  /**
   * `blocked`, not `close`. A cross on its own is what dismisses a sheet, and
   * the two must not wear the same mark on a screen where one means "that box
   * is wrong" and the other means "put this away".
   */
  rejected: { background: "bg-red-700", icon: "blocked" },
  // Completion is its own state rather than a louder green: it means "stop
  // scanning and take this to the order", which is a different instruction.
  done: { background: "bg-done-700", icon: "doneAll" },
};

export function ScanFeedback({ tone, title, detail }: ScanFeedbackProps) {
  const shown = TONES[tone];

  return (
    <div
      // `alert` so a screen reader announces the refusal too — the flash is
      // useless to somebody who cannot see it, and this is the only place the
      // reason is said.
      role="alert"
      className={[
        "fixed inset-0 z-50 flex flex-col items-center justify-center gap-4 px-8 text-center",
        shown.background,
        "text-white",
      ].join(" ")}
    >
      {/* `feedback`, the one size the two full-screen confirmations share.
          This was `text-7xl` and the returns screen `text-6xl` — 90 px against
          60 px for the same gesture, which nobody had chosen. */}
      <Icon name={shown.icon} size="feedback" />
      <p className="text-display font-semibold">{title}</p>
      {detail ? <p className="text-title">{detail}</p> : null}
    </div>
  );
}
