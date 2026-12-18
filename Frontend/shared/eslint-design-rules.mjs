/**
 * The design system, enforced. Doc 08 §3.6.
 *
 * `theme.css` argues for a type scale, a radius scale and a density, and the
 * two applications now use all three throughout. **Nothing stops the next
 * screen from not.** That is the whole risk this file exists to close: the
 * first pass of this redesign found seven card shells and 158 `text-sm` sites,
 * none of which anybody decided on — they are what a codebase drifts into when
 * the rule lives in a document rather than in the build.
 *
 * Four bans, and each one has a replacement that is *easier* than the thing it
 * forbids. A rule you have to work around is a rule that gets worked around.
 *
 * **These fire on string literals, so a comment is invisible to them.** That is
 * deliberate and worth knowing: several files in this repo discuss the classes
 * they used to carry — "this was `min-h-14`, and here is why it is not any
 * more" — and that prose is the most valuable part of the change. A grep will
 * flag it; the linter will not.
 *
 * `shared/src/ui/` is exempt, because it is where the decisions live. `Button`
 * has to write a radius somewhere, and the point of a design system is that it
 * is the *only* place that does.
 */

/**
 * Written with `String.raw` so the patterns read as regular expressions rather
 * than as escaped strings. Each is bounded by `(?<![\w-])` on the left, which
 * is doing real work: without it, `text-lg` matches inside
 * `--control-text-lg` and the rule fires on the token it is supposed to be
 * steering people towards.
 */

/** `text-sm` and friends. The scale in `theme.css` has a name for each job. */
const STOCK_FONT_SIZE = String.raw`(?<![\w-])text-(?:xs|sm|base|lg|xl|[2-9]xl)(?![\w-])`;

/**
 * `rounded`, `rounded-lg`, `rounded-r-xl`.
 *
 * `rounded-full`, `rounded-none` and `rounded-[…]` are allowed, and the
 * trailing `(?![\w-[])` is what lets them through: on `rounded-full` the match
 * stops at `rounded` and the next character is a hyphen, so the assertion
 * fails and nothing is reported. `full` keeps its one meaning — a pill is a
 * number — and `none` is a removal rather than a competing radius, which is
 * what the label sheet's print stylesheet needs.
 */
const STOCK_RADIUS = String.raw`(?<![\w-])rounded(?:-(?:t|b|l|r|tl|tr|bl|br|s|e|ss|se|es|ee))?(?:-(?:sm|md|lg|xl|[2-9]xl))?(?![\w\-[])`;

/**
 * A pixel height in the range a control occupies — `min-h-9` (36 px) and up.
 *
 * Below that is left alone on purpose. Doc 05 §2.2's smallest control is 36 px,
 * so `min-h-6` reserving a line of text or `min-h-0` unlocking a flex child
 * cannot be somebody hard-coding a button, and a rule that shouted at them
 * would only teach people to reach for `h-` instead.
 *
 * `min-h-dvh`, `min-h-screen`, `min-h-full` and `min-h-[…]` never match: the
 * pattern requires a digit.
 */
const CONTROL_HEIGHT = String.raw`(?<![\w-])min-h-(?:9|\d{2,})(?![\w-])`;

/** A neutral ring outside the shared layer. See the message for the rule. */
const NEUTRAL_RING = String.raw`(?<![\w-])ring-neutral-\d`;

/**
 * A control that is *too small*, which is the mirror of `CONTROL_HEIGHT` above.
 *
 * That rule bans a hard-coded height in the range a control occupies, so nobody
 * writes `min-h-11` instead of reading the density. It has no opinion about a
 * control that declares **no height at all**, and that is the hole this closes:
 * `text-label` is 13 px on a 1.45 leading, so a link-styled button with nothing
 * else on it renders **18.8 px**. WCAG 2.2 §2.5.8 asks for 24×24, and the
 * exemption for a link inside a sentence does not reach these — they are
 * standalone controls in list rows, dialogs and a sign-in header.
 *
 * **The picker app already had this right and the manager did not**, which is
 * the argument for a rule rather than six fixes: the two apps carry the same
 * language toggle, and only one of them remembered.
 *
 * Two things about the shape of it.
 *
 * **Padding is not accepted as a substitute**, deliberately. `py-1` on 13 px
 * text reaches 26.8 px and `py-0.5` reaches 22.8, so padding is precisely how a
 * control passes by accident — one of these was already passing that way, and
 * a rule that blesses it teaches the wrong lesson. `min-h-[var(--control-h)]`
 * is 36 px at a desk and 56 on a phone, it never *shrinks* a control that is
 * already taller, and it is the same token every other control in both
 * applications reads.
 *
 * **`sr-only` is exempt** because the skip link is not on the page until it is
 * focused, and it grows real padding at that point.
 *
 * Either height token satisfies it, because there are two honest answers.
 * `--control-h` is the usual one. `--target-min` is 24 px and exists for a
 * pill in a dense table whose non-interactive twin sits beside it at 20.8 px;
 * see the argument in `theme.css`. Both are a declared floor, which is the
 * whole of what this rule asks for — `min-h-` matches either.
 */
const TARGET_TOO_SMALL = String.raw`^(?!.*(?:min-h-|sr-only)).*(?<![\w-])text-(?:label|meta)(?![\w-])`;

const BANS = [
  {
    pattern: STOCK_FONT_SIZE,
    message:
      "Use the type scale, not a Tailwind size. Seven roles named by job: " +
      "display · title · heading · body-lg · body · label · meta, plus count " +
      "for doc 05 §2.7's scan counter. See theme.css.",
  },
  {
    pattern: STOCK_RADIUS,
    message:
      "Use a radius token: rounded-[var(--radius-control)] for controls, " +
      "--radius-surface for cards, --radius-overlay for dialogs. " +
      "rounded-full and rounded-none are allowed.",
  },
  {
    pattern: CONTROL_HEIGHT,
    message:
      "Never write a pixel height on a control (doc 08 §2). Use " +
      "min-h-[var(--control-h)], --control-h-lg for the screen's primary " +
      "action, or --field-h for an input — the density decides, not the caller.",
  },
  {
    pattern: NEUTRAL_RING,
    message:
      "Rings belong to controls, borders to surfaces. Import `inputSurface` " +
      "for an input, or use `border border-neutral-300` for a surface — a " +
      "border is what survives the manager's print stylesheet.",
  },
];

/**
 * Both node types, because a class list is written either way in this codebase:
 * `className="…"` is a `Literal`, and the `` `${a} b` `` form the search boxes
 * use is a `TemplateElement`. Missing the second would have exempted every
 * call site that composes `inputSurface`, which is most of them.
 *
 * Exported for `design-rules.test.ts`, which lints sample strings through the
 * real ESLint rather than re-implementing the patterns beside it — a test that
 * reimplements its subject passes when the subject is broken.
 */
export const restrictions = BANS.flatMap(({ pattern, message }) => [
  { selector: `Literal[value=/${pattern}/]`, message },
  { selector: `TemplateElement[value.raw=/${pattern}/]`, message },
]);

/**
 * The elements a target-size rule is allowed to have an opinion about.
 *
 * `Link` is next/link and `a` and `button` are themselves; a `div` with an
 * `onClick` is not on the list because this codebase does not write one, and a
 * rule that guesses at interactivity would start firing on labels and table
 * cells — `text-label` is, after all, mostly used on labels.
 */
const INTERACTIVE = ["button", "a", "Link"];

/**
 * Scoped rather than global, which is the difference between this ban and the
 * four above.
 *
 * Those four are true of any class string anywhere: a stock font size is wrong
 * on a `<span>` for the same reason it is wrong on a `<button>`. This one is
 * only true of something you can press, so the selector has to say so — and it
 * is why a grep could not have found these. Three of the six sites write
 * `onClick={() => …}` above their `className`, and the `>` inside the arrow
 * ends any `<button[^>]*className=` search before it reaches the attribute.
 * The AST does not have that problem.
 *
 * `JSXAttribute` in the middle keeps it off the other attributes, so an
 * `aria-label` that happens to contain one of these words is not a finding.
 * The `Literal`/`TemplateElement` pair is the same reason as above: a class
 * list in this codebase is written both ways, and the `[…].join(" ")` form is
 * most of the interesting ones.
 */
export const targetSizeRestrictions = INTERACTIVE.flatMap((element) => {
  const scope = `JSXOpeningElement[name.name="${element}"] JSXAttribute[name.name="className"]`;
  const message =
    "This control is smaller than a finger. `text-label` is 13 px on a 1.45 " +
    "leading, so with no height of its own it renders 18.8 px — under WCAG " +
    "2.2 §2.5.8's 24×24 floor. Add min-h-[var(--control-h)] (36 px at a desk, " +
    "56 on a phone; it never shrinks a taller control), and `inline-flex " +
    "items-center` with it if the element is still inline. Padding is not the " +
    "fix — that is how the ones that pass today pass by accident.";

  return [
    { selector: `${scope} Literal[value=/${TARGET_TOO_SMALL}/]`, message },
    { selector: `${scope} TemplateElement[value.raw=/${TARGET_TOO_SMALL}/]`, message },
  ];
});

/**
 * @param {{ ignores?: string[] }} options
 *   `ignores` is how `shared` exempts its own `src/ui/`. The two applications
 *   pass nothing: everything in them is a caller.
 */
export function designTokens({ ignores = [] } = {}) {
  return {
    name: "wms/design-tokens",
    ...(ignores.length > 0 ? { ignores } : {}),
    rules: {
      "no-restricted-syntax": ["error", ...restrictions, ...targetSizeRestrictions],
    },
  };
}
