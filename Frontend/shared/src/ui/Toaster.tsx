"use client";

/**
 * What just happened, said once — on screen and to a screen reader.
 *
 * The manager app had **no live region anywhere**. Assigning an order, moving
 * somebody between teams, force-releasing a position and changing a priority
 * all fired on the first click and then said nothing: the only evidence was the
 * row quietly re-rendering after the next poll, up to ten seconds later. To a
 * screen reader they were silent outright.
 *
 * **One element does both jobs**, rather than a toast plus a hidden live
 * region. A visible `role="status"` is announced when its content changes and
 * read by everyone else at the same moment, and two copies of the same sentence
 * is how they drift apart.
 *
 * `aria-live="polite"`, never `assertive`: this is confirmation of something
 * the person just did, and interrupting them to say a thing went to plan is
 * worse than waiting for a gap. Failures do not come through here — they belong
 * beside the control that failed, which is doc 02 §5.4's rule and why `Field`
 * carries its own error slot.
 *
 * The store is a module, read through `useSyncExternalStore`, matching
 * `api/connection.ts` and the language provider. Doc 05 §4's "no global store"
 * is about **server state** — which position a picker holds is owned by the
 * server and never mirrored. A sentence on its way to a status line is not that.
 */

import { useEffect, useSyncExternalStore } from "react";

export interface Announcement {
  /** Bumped on every call, so the same sentence twice still re-announces. */
  readonly id: number;
  readonly message: string;
}

let current: Announcement | null = null;
let sequence = 0;
const listeners = new Set<() => void>();

function emit(): void {
  for (const notify of listeners) notify();
}

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  return () => {
    listeners.delete(onChange);
  };
}

function snapshot(): Announcement | null {
  return current;
}

/**
 * The build has nothing to announce, and it has to be a stable reference.
 *
 * Returning a fresh object here would make `useSyncExternalStore` see a new
 * value on every server render and loop.
 */
function serverSnapshot(): Announcement | null {
  return null;
}

/**
 * Say that something worked.
 *
 * Callable from anywhere, including outside React — a mutation's `onSuccess`
 * is not a hook, and threading a context through every one of them is how half
 * of them end up not doing it.
 *
 * Already interpolated by the caller: only it knows the picker's name or the
 * order number, and only it knows which language the person is reading.
 */
export function announce(message: string): void {
  current = { id: ++sequence, message };
  emit();
}

/** Clears whatever is showing. The shell does this on a timer. */
export function clearAnnouncement(): void {
  if (current === null) return;
  current = null;
  emit();
}

export function useAnnouncement(): Announcement | null {
  return useSyncExternalStore(subscribe, snapshot, serverSnapshot);
}

export interface ToasterProps {
  /** How long it stays. Long enough to read a name, short enough to ignore. */
  readonly durationMs?: number;
}

/**
 * Mounted once per application, inside the shell.
 *
 * Rendered `fixed` at the bottom so it never displaces the row somebody is
 * still working in — doc 05 §6 asks for no layout shift on feedback, and a
 * toast that pushes a table down is the same fault as a scan flash that
 * reflows.
 */
export function Toaster({ durationMs = 4000 }: ToasterProps) {
  const announcement = useAnnouncement();

  useEffect(() => {
    if (announcement === null) return;
    const timer = setTimeout(clearAnnouncement, durationMs);
    return () => clearTimeout(timer);
  }, [announcement, durationMs]);

  return (
    <div
      // The region is always mounted, even with nothing in it. A live region
      // added to the page at the same moment as its first message is a race
      // some screen readers lose, and the announcement is simply dropped.
      role="status"
      aria-live="polite"
      className="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex justify-center p-4 print:hidden"
    >
      {announcement ? (
        <p
          key={announcement.id}
          className={[
            "pointer-events-auto max-w-md rounded-[var(--radius-control)] bg-neutral-900",
            "px-4 py-3 text-label font-medium text-white shadow-lg",
          ].join(" ")}
        >
          {announcement.message}
        </p>
      ) : null}
    </div>
  );
}
