/**
 * Two shells that are not components, because their callers are not the same
 * shape.
 *
 * `Field` is the right answer wherever a form control has a visible label, and
 * most of them do. What is left are the ones that legitimately cannot be it: a
 * search box whose placeholder is its label, a `<textarea>`, a `<select>`, a
 * number box two columns wide inside a table cell. Fourteen of those were
 * written out by hand across the two applications, and they had drifted in
 * every way a hand-written shell does — three radii, two heights, and one that
 * had forgotten the focus ring entirely.
 *
 * A class string rather than a component, because the element differs at every
 * call site and a component wrapping four element types is a worse abstraction
 * than a shared decision about what they look like. Doc 08 §2's rule is
 * "import these, never rebuild them"; this is importable.
 *
 * **Rings belong to controls, borders to surfaces**, and that is the line the
 * lint rule draws. A ring is drawn outside the box model, so a control can grow
 * one on focus without the row under it moving; a surface has its hairline all
 * the time and a border is what survives the manager's print stylesheet (doc 08
 * §2). Every remaining `ring-neutral-*` outside `shared/src/ui/` was one of
 * these controls or a surface that should have been using a border.
 */

/**
 * The input shell: radius, hairline, focus.
 *
 * Deliberately carries **no height and no width**. Height comes from
 * `--field-h` where the control is a field and from `--control-h` where it sits
 * in a row of buttons, and the caller is the only one placed to know which; the
 * width is always the layout's business.
 *
 * The focus outline is red on purpose. Doc 08 §2 keeps red for rejection and
 * danger and borrows it for brand accent only where nothing can be mistaken for
 * a warning — the focus ring is named there explicitly.
 */
export const inputSurface = [
  "rounded-[var(--radius-control)] bg-white text-neutral-900",
  // `control-edge`, not `neutral-300`. An input's ring is the boundary of an
  // interactive component, so WCAG 1.4.11 puts a 3:1 floor under it that
  // `neutral-300` missed at 1.48:1 — see `--color-control-edge` in theme.css.
  "ring-1 ring-control-edge ring-inset",
  "focus:outline-2 focus:outline-offset-0 focus:outline-red-600",
  "disabled:cursor-not-allowed disabled:bg-neutral-50 disabled:text-neutral-500",
].join(" ");

/**
 * A loading placeholder bar. Doc 05 §6: every list has a designed loading state.
 *
 * Eight of these were `rounded`, Tailwind's bare 4 px — the one radius the
 * scale in `theme.css` has no name for, which is exactly how it survived being
 * looked at. They are `--radius-control` now, like everything else that is not
 * a card, an overlay or a pill.
 *
 * The caller sets width and height, because a skeleton is a drawing of the
 * particular thing that is loading and a shared one would be a drawing of
 * nothing.
 */
export const skeletonBar = "animate-pulse rounded-[var(--radius-control)] bg-neutral-200";
