"use client";

/**
 * Ask before doing it, with one rule about when.
 *
 * **Anything that changes another person's work, or that a picker standing at
 * a shelf would notice, is confirmed.** The manager app currently applies that
 * unevenly, and the pairs sit a click apart:
 *
 * | Confirmed today | Not confirmed today |
 * |---|---|
 * | A picker releasing **their own** position | A manager force-releasing **someone else's** |
 * | Writing off flawed goods | Removing a barcode — that code stops scanning at once |
 * | Completing a position by hand | Issuing a warehouse code |
 * | Deactivating somebody | Assigning an order · moving a picker between teams |
 *
 * The right-hand column is not a list of safe actions. It is a list of actions
 * nobody happened to wrap in a dialog. This component is the import that makes
 * the rule cheaper to follow than to skip.
 *
 * **A mandatory reason is part of the same decision.** Writing off is terminal
 * and the comment is the only surviving explanation (BR-56); completing by hand
 * is an override and the manager's name goes on it (BR-88). Where `reason` is
 * asked for, the confirming button stays disabled until it is typed — refusing
 * afterwards teaches people the rule by failing at them.
 */

import type { ReactNode } from "react";

import { Button } from "./Button";
import { Modal } from "./Modal";
import { inputSurface } from "./surfaces";

export interface ConfirmDialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly title: string;
  /** What this will do, in the words of its consequence. */
  readonly children: ReactNode;
  readonly confirmLabel: string;
  readonly cancelLabel: string;
  readonly onConfirm: () => void;
  /**
   * Terminal and irreversible, so it never shares a colour with an ordinary
   * action. Doc 05 §3.6 — and the inverse matters as much: marking something
   * *undamaged* moves no stock, and dressing that in red would teach a manager
   * to hesitate over the safe outcome.
   */
  readonly destructive?: boolean;
  readonly busy?: boolean;
  /** The server's refusal, shown inside the dialog rather than behind it. */
  readonly error?: ReactNode;
  /**
   * A reason the action cannot proceed without. Omit where none is required.
   *
   * The dialog owns the field so the disabled-until-typed rule is not
   * re-implemented, and mis-implemented, at each call site.
   */
  readonly reason?: {
    readonly label: string;
    readonly value: string;
    readonly onChange: (value: string) => void;
    readonly hint?: ReactNode;
  };
}

export function ConfirmDialog({
  open,
  onClose,
  title,
  children,
  confirmLabel,
  cancelLabel,
  onConfirm,
  destructive = false,
  busy = false,
  error,
  reason,
}: ConfirmDialogProps) {
  const missingReason = reason !== undefined && reason.value.trim() === "";

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} worksOffline>
            {cancelLabel}
          </Button>
          <Button
            variant={destructive ? "danger" : "primary"}
            busy={busy}
            disabled={missingReason}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className={destructive ? "font-medium text-red-800" : undefined}>{children}</div>

        {reason ? (
          <label className="flex flex-col gap-1.5">
            <span className="text-label font-medium text-neutral-800">
              {reason.label}
              <span aria-hidden className="ml-0.5 text-red-700">
                *
              </span>
            </span>
            <textarea
              value={reason.value}
              onChange={(event) => reason.onChange(event.target.value)}
              rows={3}
              className={[
                inputSurface,
                "resize-y px-3 py-2",
                "text-[length:var(--control-text)] leading-[var(--control-leading)]",
              ].join(" ")}
            />
            {reason.hint ? <span className="text-label text-neutral-500">{reason.hint}</span> : null}
          </label>
        ) : null}

        {error ? <p className="text-label text-red-700">{error}</p> : null}
      </div>
    </Modal>
  );
}
