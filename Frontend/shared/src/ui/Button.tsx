"use client";

/**
 * Button. Doc 05 §1, §2.2, §6.
 *
 * Sizes are not decoration. Doc 05 §2.2 makes them functional requirements for
 * the picker, who is holding a phone in one hand and a four-litre bottle in the
 * other: every touch target at least 56 px, and the primary action on any
 * screen at least 72 px. The manager is at a desk with a mouse and a keyboard
 * and wants a dense table.
 *
 * **This used to be a `size` prop, and a comment reading "never use `sm` in the
 * picker app".** A comment is not a constraint — it is a thing to remember at
 * fifty-nine call sites, and the compiler has nothing to say when somebody
 * forgets. The size now comes from `data-density` on `<html>`, set once per
 * application, so a 36 px button **cannot** reach a phone: nothing in the
 * picker app is able to ask for one.
 *
 * What is left is the only distinction a caller is actually placed to make —
 * whether this is *the* action on the screen or one of several. `prominent` is
 * the screen's primary action; the default is everything else. Doc 05 §2.2's
 * two numbers per device follow from that:
 *
 * | | default | `prominent` |
 * |---|---|---|
 * | compact — manager | 36 px | 56 px |
 * | touch — picker | 56 px | 72 px |
 *
 * `busy` rather than a separate spinner prop, because the two states people
 * actually get wrong are "pressed twice" and "looks dead". A busy button keeps
 * its label and its width so nothing reflows underneath a thumb, and stops
 * accepting presses.
 */

import type { ButtonHTMLAttributes, ReactNode } from "react";

import { useIsOffline } from "./OfflineBanner";

/**
 * `done` is the only green control in either application, and it exists because
 * doc 05 §2.8 asks for it by name.
 *
 * The returns screen is one question — is this stock good, or is it damaged —
 * and the spec draws it as a green button beside a red one. That pairing is not
 * decoration: BR-26 puts good stock back on a shelf to sell again and BR-27
 * never will, and the picker is answering with a bottle in the other hand.
 *
 * It was already on screen, hand-built, at a hard-coded 72 px. Naming it here
 * is what stops the next green button being a slightly different green.
 *
 * Everything the palette says about red still holds: `danger` is rejection and
 * write-off, and this is the other end of the same question rather than a
 * second way to say "primary".
 */
export type ButtonVariant = "primary" | "secondary" | "danger" | "done" | "ghost";

export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "className"> {
  readonly variant?: ButtonVariant;
  /**
   * The primary action on this screen. One per screen, or none.
   *
   * Not a size — the size is the application's, from `data-density`. This says
   * which of the two the caller is asking for, and doc 05 §2.2's "primary
   * action ≥ 72 px" is what it means on a phone.
   */
  readonly prominent?: boolean;
  /** In flight. Disables the button and shows it, without changing its size. */
  readonly busy?: boolean;
  readonly fullWidth?: boolean;
  /**
   * This action needs no server, so leave it alone when the network is down.
   *
   * Doc 05 §5 disables every action button while offline, and `primary`,
   * `danger` and `done` are this codebase's three action colours — everything
   * that changes state on the server wears one of them. The exceptions are the buttons that
   * are the *answer* to being offline: a retry, a dismissal, anything that only
   * moves the screen around. Those either use a quieter variant already or set
   * this.
   */
  readonly worksOffline?: boolean;
  readonly children: ReactNode;
}

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-neutral-900 text-white hover:bg-black focus-visible:outline-red-600",
  // The ring is `control-edge` rather than `neutral-300`: a secondary button is
  // a white surface on the page, and its ring is the only thing saying where
  // the control is. WCAG 1.4.11 asks 3:1 of that; `neutral-300` gave 1.42:1.
  //
  // Doc 08 §3.9 guessed this ring was *heavier* than it needed to be, on the
  // reading that `neutral-300` is the card-edge grey used on white. Measured,
  // it was the same 1.42:1 as a card edge — and the floor it actually has to
  // clear is not the card's, because a card is decoration and this is a
  // control.
  secondary:
    "bg-white text-neutral-900 ring-1 ring-inset ring-control-edge hover:bg-neutral-50 " +
    "focus-visible:outline-neutral-500",
  // Doc 05 §3.6: writing off is terminal and irreversible, so it never shares a
  // colour with an ordinary action.
  danger: "bg-red-700 text-white hover:bg-red-800 focus-visible:outline-red-700",
  // White on `done-700` measures **5.48:1**, clear of doc 05 §6's 4.5:1 floor.
  // White on the lighter `done-600` is 3.77:1 and fails it, which is why that
  // shade carries fills, rules and rings and never text.
  done: "bg-done-700 text-white hover:bg-done-900 focus-visible:outline-done-700",
  ghost: "bg-transparent text-neutral-700 hover:bg-neutral-100 focus-visible:outline-neutral-500",
};

/**
 * Height, padding and type all move together, and all three come from the
 * density block in `theme.css` rather than from here — so this file has no
 * opinion about how big a button is on any given device, which is the point.
 */
const SIZES = {
  base:
    "min-h-[var(--control-h)] px-[var(--control-px)] " +
    "text-[length:var(--control-text)] leading-[var(--control-leading)]",
  prominent:
    "min-h-[var(--control-h-lg)] px-[var(--control-px-lg)] " +
    "text-[length:var(--control-text-lg)] leading-[var(--control-leading-lg)]",
} as const;

export function Button({
  variant = "primary",
  prominent = false,
  busy = false,
  fullWidth = false,
  worksOffline = false,
  disabled,
  children,
  ...rest
}: ButtonProps) {
  // Doc 05 §5, and D-3 behind it: claiming and scanning require the network,
  // so a live button over a dead connection can only produce a spinner and a
  // failure. The banner above says why this is grey.
  const offline = useIsOffline();
  // `done` joins the two action colours rather than sitting outside them: it
  // records a return, which is a write like any other.
  const needsServer =
    !worksOffline && (variant === "primary" || variant === "danger" || variant === "done");

  return (
    <button
      {...rest}
      // A busy button must refuse a second press. Relying on the caller to also
      // pass `disabled` is how a claim gets sent twice on a slow connection.
      disabled={disabled || busy || (offline && needsServer)}
      aria-busy={busy || undefined}
      className={[
        "inline-flex items-center justify-center gap-2 font-semibold",
        // The token, not `rounded-lg`. They are the same eight pixels today,
        // which is exactly why this one was never noticed — and why it would
        // have silently stopped matching the day the scale moved.
        "rounded-[var(--radius-control)]",
        "transition-colors focus-visible:outline-2 focus-visible:outline-offset-2",
        // Doc 05 §6: full keyboard navigation in the manager app.
        "disabled:cursor-not-allowed disabled:opacity-50",
        VARIANTS[variant],
        prominent ? SIZES.prominent : SIZES.base,
        fullWidth ? "w-full" : "",
      ].join(" ")}
    >
      {busy ? (
        <span
          aria-hidden
          className="size-4 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent"
        />
      ) : null}
      {children}
    </button>
  );
}
