/**
 * The lint rule that holds the design system together. Doc 08 §3.6.
 *
 * A lint rule fails in the one direction nobody notices: it stops matching, the
 * build stays green, and the drift it was written to prevent resumes silently.
 * `tailwind-source.test.ts` next door exists for the same reason — a build
 * concern that is only ever visible when it is already too late.
 *
 * This runs the **real** selectors through the **real** ESLint rather than
 * re-testing the regular expressions beside a copy of them. A test that
 * reimplements its subject agrees with itself, which is not the same as being
 * right.
 *
 * The samples are plain JavaScript rather than TSX on purpose: the rule matches
 * `Literal` and `TemplateElement`, which are the same nodes whatever the parser
 * produces around them, and the default parser needs no configuration.
 */

import { Linter } from "eslint";
import { describe, expect, it } from "vitest";

// @ts-expect-error -- a plain .mjs config module with no type declarations.
import { restrictions, targetSizeRestrictions } from "../../eslint-design-rules.mjs";

const linter = new Linter();

/** The classes a caller would write, linted exactly as the two apps lint them. */
function complaintsAbout(classes: string): string[] {
  const messages = linter.verify(
    // Both spellings, because both appear in the codebase and the rule has to
    // catch each: a quoted attribute and a template that composes a shared
    // constant into it.
    `const a = ${JSON.stringify(classes)};\nconst b = \`${classes} \${x}\`;`,
    {
      rules: { "no-restricted-syntax": ["error", ...restrictions] },
    },
  );
  return messages.map((message) => message.message);
}

describe("what the rule refuses", () => {
  it.each([
    ["a Tailwind font size", "text-sm", "type scale"],
    ["the smallest one", "text-xs", "type scale"],
    ["the one that reads as a default", "text-base", "type scale"],
    ["a large one", "text-2xl", "type scale"],
    ["a stock radius", "rounded-lg", "radius token"],
    ["a bare radius", "rounded", "radius token"],
    ["a per-side radius", "rounded-r-xl", "radius token"],
    ["a control-sized height", "min-h-14", "pixel height"],
    ["the smallest control height", "min-h-9", "pixel height"],
    ["a neutral ring", "ring-neutral-300", "Rings belong to controls"],
  ])("refuses %s (%s)", (_name, classes, expected) => {
    const complaints = complaintsAbout(classes);

    // Twice — once for the quoted form and once for the template form.
    expect(complaints).toHaveLength(2);
    expect(complaints[0]).toContain(expected);
  });
});

describe("what the rule allows, and each one is deliberate", () => {
  it.each([
    // The scale itself, including the eighth role doc 05 §2.7 asks for.
    ["the type scale", "text-display text-title text-heading text-body-lg text-body"],
    ["the small end of it", "text-label text-meta"],
    ["the scan counter", "text-count"],
    // A pill is a number; `none` is a removal, which the label sheet's print
    // stylesheet needs.
    ["a pill", "rounded-full"],
    ["a removed radius", "print:rounded-none"],
    // The tokens the rule is steering people towards.
    ["a radius token", "rounded-[var(--radius-surface)]"],
    ["a per-side radius token", "first:rounded-l-[var(--radius-control)]"],
    ["a height token", "min-h-[var(--control-h)]"],
    ["a field height token", "min-h-[var(--field-h)]"],
    // Below 36 px cannot be a control (doc 05 §2.2), so these are layout.
    ["a reserved line", "min-h-6"],
    ["a flex child", "min-h-0"],
    ["a borderless select", "min-h-8"],
    // Not pixel heights at all.
    ["a full-height screen", "min-h-dvh min-h-screen min-h-full"],
    ["a viewport fraction", "min-h-[70vh]"],
    // Rings that are not neutral surfaces: focus, error, and the transparent
    // placeholder the assignee select grows on hover.
    ["a ring width", "ring-1 ring-inset"],
    ["an error ring", "ring-red-500"],
    ["a transparent ring", "ring-transparent"],
  ])("allows %s (%s)", (_name, classes) => {
    expect(complaintsAbout(classes)).toEqual([]);
  });

  it("allows the density tokens, which is the case a naive pattern breaks on", () => {
    /**
     * `--control-text-lg` contains the four characters `text-lg`.
     *
     * A word-boundary pattern matches it, because a hyphen is not a word
     * character — so the rule would fire on the exact token it tells people to
     * use, and the only way out would be to stop using it. The left-hand
     * `(?<![\w-])` in every pattern is what stops that, and it is the reason
     * these three lines are tested rather than assumed.
     */
    expect(
      complaintsAbout(
        "text-[length:var(--control-text-lg)] leading-[var(--control-leading-lg)] " +
          "min-h-[var(--control-h-lg)] px-[var(--control-px-lg)]",
      ),
    ).toEqual([]);
  });
});

/**
 * The target-size ban, which needs a different harness from the four above.
 *
 * Those match a class string anywhere, so a bare `const a = "…"` exercises
 * them. This one is scoped to something you can press — that is the whole
 * point of it, because `text-label` is mostly used on *labels* — so the sample
 * has to be real JSX and the parser has to be told about it.
 */
function complaintsAboutElement(jsx: string): string[] {
  return linter
    .verify(`const el = ${jsx};`, {
      languageOptions: { parserOptions: { ecmaFeatures: { jsx: true } } },
      rules: { "no-restricted-syntax": ["error", ...targetSizeRestrictions] },
    })
    .map((message) => message.message);
}

describe("a control has to declare a floor it can be pressed at", () => {
  it.each([
    ["a link-styled button", `<button className="text-label underline">x</button>`],
    ["a next/link", `<Link className="text-label text-red-700">x</Link>`],
    ["an anchor", `<a className="text-label">x</a>`],
    ["the smaller role too", `<button className="text-meta">x</button>`],
    // The one a grep could not reach: the `>` inside the arrow ends any
    // `<button[^>]*className=` search before it gets to the attribute. Three of
    // the six real sites were written this way.
    [
      "one with a handler above the class",
      `<button onClick={() => setOpen((was) => !was)} className="text-meta">x</button>`,
    ],
    // Padding is not a floor. This is 26.8 px and passes today by four pixels
    // nobody chose, which is exactly the shape the rule exists to refuse.
    ["padding standing in for a height", `<button className="px-2 py-1 text-label">x</button>`],
  ])("refuses %s", (_name, jsx) => {
    const complaints = complaintsAboutElement(jsx);

    expect(complaints).toHaveLength(1);
    expect(complaints[0]).toContain("smaller than a finger");
  });

  it.each([
    // The two honest answers, and both are a declared floor.
    ["the control height", `<button className="min-h-[var(--control-h)] text-label">x</button>`],
    ["the target floor", `<button className="min-h-[var(--target-min)] text-meta">x</button>`],
    // Not a control. This is the false positive that matters: `text-label` is
    // named for the thing it is mostly on, and a rule that fired here would be
    // turned off within a day.
    ["a label", `<label className="text-label font-medium">x</label>`],
    ["a table cell", `<td className="text-meta text-neutral-500">x</td>`],
    ["a span", `<span className="text-label">x</span>`],
    // Not small text.
    ["a control at body size", `<button className="text-body">x</button>`],
    // The skip link is not on the page until it is focused, and grows padding
    // at that point.
    [
      "the skip link",
      `<a className="sr-only focus:not-sr-only focus:px-4 focus:py-2 focus:text-label">x</a>`,
    ],
    // The attribute scope: a word in an aria-label is not a class.
    ["a word in another attribute", `<button aria-label="text-label">x</button>`],
  ])("allows %s", (_name, jsx) => {
    expect(complaintsAboutElement(jsx)).toEqual([]);
  });

  /**
   * What it does not catch, written down rather than discovered later.
   *
   * The rule reads one string at a time, so a class list split across an
   * array — `["text-label", "min-h-[var(--control-h)]"].join(" ")` — is judged
   * a fragment at a time and the fragment carrying the text size looks bare.
   * Nothing in either application is written that way today, and keeping the
   * size and its floor in the same string is a fair thing to ask for, but it is
   * a false positive rather than a rule and the next person should know it is
   * there before they spend an afternoon on it.
   */
  it("judges one string at a time, and this is the case that costs", () => {
    expect(
      complaintsAboutElement(
        `<button className={["text-label", "min-h-[var(--control-h)]"].join(" ")}>x</button>`,
      ),
    ).toHaveLength(1);

    // Same classes, one string: no complaint.
    expect(
      complaintsAboutElement(`<button className="text-label min-h-[var(--control-h)]">x</button>`),
    ).toEqual([]);
  });
});

describe("the rule says what to do instead", () => {
  it("names the replacement in every message", () => {
    // A lint error that only says "no" gets suppressed. Each of these points at
    // the thing to reach for, because the alternative is a disable comment.
    const all = [...restrictions, ...targetSizeRestrictions] as ReadonlyArray<{ message: string }>;
    for (const { message } of all) {
      expect(message).toMatch(/var\(--|inputSurface|border |display · title/);
    }
  });
});
