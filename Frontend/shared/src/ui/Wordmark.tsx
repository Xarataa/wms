/**
 * The product wordmark: "WMS" as real text.
 *
 * Everything is sized in `em`, so this inherits whatever type size it is
 * dropped into: 30 px on the picker's sign-in, 18 px in the manager's sidebar.
 */

export interface WordmarkProps {
  readonly className?: string;
}

export function Wordmark({ className }: WordmarkProps) {
  return (
    <span className={["inline-flex items-center gap-[0.3em]", className].join(" ")}>
      <span className="font-extrabold tracking-tight text-neutral-900">WMS</span>
    </span>
  );
}
