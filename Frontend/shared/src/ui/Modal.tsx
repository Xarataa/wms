"use client";

/**
 * Modal. Doc 05 §3.6, §6.
 *
 * Built on the browser's own `<dialog>` rather than a div with a high z-index,
 * because `showModal()` gives three things for free that are laborious and
 * easy to get subtly wrong by hand: focus moves into the dialog and is trapped
 * there, everything behind it becomes inert to a screen reader, and Escape
 * closes it. Doc 05 §6 asks for full keyboard navigation in the manager app,
 * and this is most of it.
 *
 * `destructive` exists for one reason: doc 05 §3.6 says writing off is terminal
 * and irreversible, so it confirms explicitly. Deactivating somebody is the
 * same shape of decision (BR-86).
 */

import { useEffect, useRef } from "react";
import type { ReactNode } from "react";

export interface ModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: string;
  readonly children: ReactNode;
  /** Buttons. The confirming one goes last, where the eye lands. */
  readonly footer?: ReactNode;
}

export function Modal({ open, onClose, title, children, footer }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  /**
   * Whether the press that began this click landed on the backdrop.
   *
   * A click's target is the nearest common ancestor of where the press started
   * and where it ended, so selecting text in a field by dragging — and
   * releasing anywhere past the edge of that field — produces a click whose
   * target is the dialog itself. Reading that as a backdrop click closed the
   * dialog on somebody halfway through selecting a number to retype, which is
   * exactly when they least expect to lose their work.
   */
  const pressedOnBackdrop = useRef(false);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;

    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;

    // Escape and the backdrop both fire `cancel`/`close` on the element itself,
    // bypassing React. Without this the dialog closes visually while the state
    // that opened it stays true, and it cannot be reopened.
    const handleClose = () => onClose();
    dialog.addEventListener("close", handleClose);
    return () => dialog.removeEventListener("close", handleClose);
  }, [onClose]);

  return (
    <dialog
      ref={ref}
      aria-labelledby="modal-title"
      className={[
        /*
         * `hidden open:flex`, not `flex`.
         *
         * The UA stylesheet hides a closed dialog with `dialog:not([open])`,
         * and an author `display: flex` beats it whatever its specificity —
         * so a plain `flex` here leaves every dialog in the app permanently on
         * screen. The layout only applies while it is open, which is also the
         * only time it is needed.
         */
        "m-auto hidden w-full max-w-lg flex-col overflow-hidden open:flex",
        "max-h-[min(90vh,44rem)] rounded-[var(--radius-overlay)] bg-white p-0",
        "text-neutral-900 shadow-xl backdrop:bg-neutral-900/40",
      ].join(" ")}
      onMouseDown={(event) => {
        pressedOnBackdrop.current = event.target === ref.current;
      }}
      onClick={(event) => {
        // A click on the dialog element itself is a click on the backdrop; the
        // content sits inside and stops it. **Both ends of the click have to
        // be out there** — otherwise a drag that starts in a text field and
        // ends outside it closes the dialog.
        if (pressedOnBackdrop.current && event.target === ref.current) onClose();
        pressedOnBackdrop.current = false;
      }}
    >
      {/*
        Three regions, and only the middle one scrolls.

        The barcode dialog is what made this necessary: with **three** barcodes
        on a 1280×720 screen its content ran to 729 px inside a 667 px box, so
        the footer scrolled with it and the Close button's bottom edge sat at
        724 px — four pixels below the viewport, on open. The way out of the
        dialog was off screen. On a product with twenty barcodes the product's
        own name went with it.
      */}
      <h2
        id="modal-title"
        className="shrink-0 border-b border-neutral-200 px-6 py-4 text-title font-semibold"
      >
        {title}
      </h2>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4 text-neutral-700">{children}</div>

      {footer ? (
        <div className="flex shrink-0 justify-end gap-3 border-t border-neutral-200 px-6 py-4">
          {footer}
        </div>
      ) : null}
    </dialog>
  );
}
