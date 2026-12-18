/**
 * Spinner. Doc 05 §6: every list has a designed loading state.
 *
 * `label` is required rather than optional. A bare spinner tells a screen
 * reader nothing, and on a warehouse phone it is often the only thing on the
 * screen — "loading orders" and "signing in" are different situations and the
 * person waiting deserves to know which one they are in.
 */

export interface SpinnerProps {
  readonly label: string;
  readonly size?: "sm" | "md";
}

export function Spinner({ label, size = "md" }: SpinnerProps) {
  return (
    <span role="status" className="inline-flex items-center gap-2 text-neutral-600">
      <span
        aria-hidden
        className={[
          "shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent",
          size === "sm" ? "size-4" : "size-6",
        ].join(" ")}
      />
      <span className={size === "sm" ? "text-label" : ""}>{label}</span>
    </span>
  );
}
