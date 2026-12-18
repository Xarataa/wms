/**
 * Both apps must tell Tailwind to scan this package. Doc 05 §1, §6.
 *
 * Tailwind 4 discovers the classes it generates by scanning source files, and
 * it starts from the project containing the stylesheet — skipping
 * `node_modules`, where the `@wms/shared` workspace link lives. Without an
 * explicit `@source`, every class used **only** in `shared/src/ui/` is simply
 * absent from the built CSS.
 *
 * It fails silently, and asymmetrically, which is what made it expensive:
 * The primary button's colour worked, because the manager's sidebar uses it, while
 * `bg-red-700` did not. The write-off button rendered as white text on no
 * background and read as **a button with no label** — reported as a missing
 * button, twice, before the cause was found. Every `Badge` tone was flat too.
 *
 * This test is cheap and catches the whole class: delete the `@source` line and
 * it fails, rather than a screen quietly losing its colours.
 */

import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");

describe.each(["manager", "picker"])("%s scans the shared package", (app) => {
  const css = readFileSync(join(FRONTEND, app, "src/app/globals.css"), "utf8");

  it("declares an @source for shared/src", () => {
    expect(css).toMatch(/@source\s+"[^"]*shared\/src"/);
  });

  it("declares it after the Tailwind import, where the directive is read", () => {
    expect(css.indexOf('@import "tailwindcss"')).toBeLessThan(css.indexOf("@source"));
  });

  it("points at a path that resolves to this package", () => {
    const match = css.match(/@source\s+"([^"]*)"/);
    // `?? ""` rather than a non-null assertion: with no directive at all,
    // `resolve` returns the base path and the expectation below fails, which is
    // the answer this test exists to give. An assertion would throw instead,
    // and `noUncheckedIndexedAccess` rejects the index outright.
    const declared = resolve(join(FRONTEND, app, "src/app"), match?.[1] ?? "");

    expect(declared).toBe(join(FRONTEND, "shared", "src"));
  });
});
