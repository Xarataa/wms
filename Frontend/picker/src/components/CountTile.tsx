/**
 * A count under a word — today, this week, this month (BR-51).
 *
 * Written twice, once on `/orders` and once on `/profile`, and by the end of
 * the token pass the two had converged on the same radius, the same hairline,
 * the same `title` for the number and `meta` for the word. What was left of the
 * difference was one padding step and an optional note, which is not two
 * components.
 *
 * Not a `Card`, and not in `shared/src/ui` either. A card is `p-4` because it
 * holds a paragraph, and three of those across a phone would push the order
 * list below the fold; and the manager has nothing shaped like this, so a
 * shared component would be a general answer to a question only one application
 * is asking. It lives here until something in the other one wants it.
 */

export function CountTile({
  label,
  value,
  note,
}: {
  readonly label: string;
  readonly value: number;
  /** The qualifier `week` needs and `today` does not — "from Monday". */
  readonly note?: string;
}) {
  return (
    // `px-2`, which was the tighter of the two. Both grids are three across on
    // a phone, and Georgian is the language that has to fit in them.
    <div className="flex flex-col items-center rounded-[var(--radius-surface)] border border-neutral-300 bg-white px-2 py-2 text-center">
      <span className="text-title font-semibold tabular-nums">{value}</span>
      <span className="text-meta text-neutral-500">{label}</span>
      {/* `meta` rather than the 10 px this used to set. A size below the bottom
          of the scale is a size nobody chose, and doc 05 §6 asks for both
          languages to pass a visual review — "ორშაბათიდან" at 10 px does not. */}
      {note ? <span className="text-meta text-neutral-500">{note}</span> : null}
    </div>
  );
}
