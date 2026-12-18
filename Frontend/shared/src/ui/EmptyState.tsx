/**
 * Empty state. Doc 05 §6: every list has a designed one.
 *
 * An empty list rendered as nothing is indistinguishable from a list that
 * failed to load, and a picker cannot tell whether there is no work or whether
 * the app is broken. That distinction is the entire point of this component,
 * which is why `message` is required and there is no default.
 */

import type { ReactNode } from "react";

export interface EmptyStateProps {
  readonly message: string;
  /** An action that would fill it — "Add a person" on an empty people list. */
  readonly action?: ReactNode;
}

export function EmptyState({ message, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 rounded-[var(--radius-surface)] border border-dashed border-neutral-300 px-6 py-12 text-center">
      <p className="text-neutral-600">{message}</p>
      {action}
    </div>
  );
}
