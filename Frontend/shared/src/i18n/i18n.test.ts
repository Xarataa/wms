/**
 * Interface language. Doc 05 §1, doc 02 §5.7.
 *
 * The tests that matter here are structural: the two files must stay in step,
 * and Georgian must stay the default. A missing translation is not a crash —
 * it is a screen that quietly reads in the wrong language, which nobody
 * reviewing an English-language pull request will notice.
 */

import { describe, expect, it, vi } from "vitest";

import {
  DEFAULT_LANGUAGE,
  en,
  initialLanguage,
  isLanguage,
  ka,
  LANGUAGES,
  translate,
  translatorFor,
} from "./index";
import { syncDocumentLanguage } from "./provider";

describe("the two files stay in step", () => {
  it("has an English string for every Georgian one", () => {
    const missing = Object.keys(ka).filter((key) => !(key in en));
    expect(missing).toEqual([]);
  });

  it("has a Georgian string for every English one", () => {
    // The direction that actually bites: an English-only key ships a screen
    // that reads in English for a Georgian speaker.
    const missing = Object.keys(en).filter((key) => !(key in ka));
    expect(missing).toEqual([]);
  });

  it("leaves nothing blank in either language", () => {
    const blank = [...Object.entries(ka), ...Object.entries(en)]
      .filter(([, value]) => value.trim() === "")
      .map(([key]) => key);

    expect(blank).toEqual([]);
  });

  it("has no Georgian string that is still English", () => {
    // A copy-pasted placeholder left untranslated. Georgian uses its own script,
    // so any `ka` value with no Georgian letters at all is suspect. `common.of`
    // is punctuation and legitimately has none.
    const georgian = /[Ⴀ-ჿ]/;
    // Symbols and numbers only, so there is nothing to translate: `common.of`
    // is a slash, `orders.andMore` is "+3". Anything else in this set should be
    // argued for — it is the escape hatch that would hide a real omission.
    const exempt = new Set(["common.of", "orders.andMore"]);

    const untranslated = Object.entries(ka)
      .filter(([key, value]) => !exempt.has(key) && !georgian.test(value))
      .map(([key]) => key);

    expect(untranslated).toEqual([]);
  });

  it("uses the same placeholders in both languages", () => {
    // `{qty}` present in one and absent in the other means one language loses
    // the number. The discrepancy warning is exactly where that would matter.
    const placeholders = (value: string) => (value.match(/\{\w+\}/g) ?? []).sort();

    const mismatched = Object.keys(ka).filter(
      (key) =>
        JSON.stringify(placeholders(ka[key as keyof typeof ka])) !==
        JSON.stringify(placeholders(en[key as keyof typeof en])),
    );

    expect(mismatched).toEqual([]);
  });
});

describe("plurals", () => {
  it("picks the singular at one and the plural everywhere else", () => {
    // Doc 08 §3.7: "1 units" and "1 more items" were both on screen.
    expect(translate("en", "common.units", { count: 1 })).toBe("unit");
    expect(translate("en", "common.units", { count: 0 })).toBe("units");
    expect(translate("en", "common.units", { count: 2 })).toBe("units");
    expect(translate("en", "common.units", { count: 12 })).toBe("units");
  });

  it("agrees the verb too, not only the noun", () => {
    // The reason this is a whole message per form rather than a suffix: English
    // changes "items belong" to "item belongs", and a library that only
    // pluralises the noun cannot.
    expect(translate("en", "position.otherDepartmentItems", { count: 1 })).toBe(
      "1 more item belongs to another department",
    );
    expect(translate("en", "position.otherDepartmentItems", { count: 3 })).toBe(
      "3 more items belong to another department",
    );
  });

  it("leaves a key with no singular alone", () => {
    // Most keys are not about a count and must not change when one is passed —
    // `catalog.showingOf` carries two numbers and pluralises on neither.
    expect(translate("en", "catalog.showingOf", { shown: 1, total: 9 })).toBe("Showing 1 of 9");
  });

  it("does nothing without a numeric count", () => {
    // `{name}` is not a quantity, and neither is a count that arrived as a
    // string from a query parameter.
    expect(translate("en", "common.units")).toBe("units");
    expect(translate("en", "common.units", { count: "1" })).toBe("units");
  });

  it("is decided by the language, not by comparing with one", () => {
    /**
     * Both languages here have two categories and both split at one, so
     * `count === 1` would pass every assertion above. It is `Intl.PluralRules`
     * anyway, because the next language added is where that stops being true
     * and this is the line nobody would think to come back to.
     */
    for (const language of ["ka", "en"] as const) {
      const categories = new Intl.PluralRules(language).resolvedOptions().pluralCategories;
      expect([...categories].sort()).toEqual(["one", "other"]);
    }
  });

  it("has a plural for every singular", () => {
    // A `.one` whose base is missing is a string nothing can ever reach.
    const orphans = Object.keys(ka)
      .filter((key) => key.endsWith(".one"))
      .filter((key) => !(key.slice(0, -".one".length) in ka));

    expect(orphans).toEqual([]);
  });

  it("keeps the Georgian singular identical to its plural, on purpose", () => {
    /**
     * **A noun after a numeral does not take the plural in Georgian**, so these
     * two forms are the same words. They are written out rather than omitted so
     * the key-for-key rule holds and so the claim is visible to a reviewer —
     * doc 02 §5.7 has a Georgian speaker going over this vocabulary before
     * launch, and this is one of the things for them to confirm.
     *
     * If any of these ever legitimately differ, delete the key from this list
     * rather than the test: the point is that the sameness was decided, not
     * that it is permanent.
     */
    const singulars = Object.keys(ka).filter((key) => key.endsWith(".one"));
    expect(singulars.length).toBeGreaterThan(0);

    const differing = singulars.filter(
      (key) => ka[key as keyof typeof ka] !== ka[key.slice(0, -".one".length) as keyof typeof ka],
    );
    expect(differing).toEqual([]);
  });
});

describe("Georgian is the default, not a fallback", () => {
  it("defaults to ka", () => {
    expect(DEFAULT_LANGUAGE).toBe("ka");
    expect(LANGUAGES[0]).toBe("ka");
  });

  it("ignores the browser's locale", () => {
    // A phone shipped with an English locale must still open in Georgian. Doc
    // 05 §2.2 makes Georgian the default rather than a guess.
    expect(initialLanguage(null)).toBe("ka");
    expect(initialLanguage(undefined)).toBe("ka");
    expect(initialLanguage("de")).toBe("ka");
    expect(initialLanguage("en-GB")).toBe("ka");
  });

  it("honours a choice the person actually made", () => {
    expect(initialLanguage("en")).toBe("en");
    expect(initialLanguage("ka")).toBe("ka");
  });
});

describe("translate", () => {
  it("returns the string for the language asked for", () => {
    expect(translate("en", "shift.clockIn")).toBe("Clock in");
    expect(translate("ka", "shift.clockIn")).toBe("ცვლის დაწყება");
  });

  it("fills placeholders", () => {
    expect(translate("en", "position.heldBy", { name: "Marco Rossi" })).toBe(
      "Marco Rossi is collecting",
    );
    expect(translate("ka", "position.heldBy", { name: "Marco Rossi" })).toContain("Marco Rossi");
  });

  it("fills a placeholder that appears more than once", () => {
    // BR-75's warning names the quantity twice — once for what is voided, once
    // for what goes back on the shelf.
    // `count` rather than `qty`: the variable that decides a plural is named
    // one thing throughout, and this string agrees with it twice.
    const text = translate("en", "discrepancy.willVoidScans", { count: 5 });

    expect(text).toContain("5 units are already scanned");
    expect(text).toContain("those 5 units back");
    expect(text).not.toContain("{count}");
  });

  it("accepts a number without the caller stringifying it", () => {
    expect(translate("en", "catalog.rejectedRows", { count: 12 })).toBe("Rejected rows: 12");
  });

  it("leaves an unfilled placeholder visible rather than blank", () => {
    // A silent gap ships. `{name}` on screen does not.
    expect(translate("en", "position.heldBy")).toContain("{name}");
    expect(translate("en", "position.heldBy", { wrong: "x" })).toContain("{name}");
  });

  it("returns the key itself for a key that does not exist", () => {
    // Impossible through the type system, reachable through a cast or an older
    // build. Visible beats invisible.
    expect(translate("en", "nope.not.a.key" as never)).toBe("nope.not.a.key");
  });

  it("falls back to Georgian rather than to nothing", () => {
    // If a key somehow exists only in `ka`, English shows the Georgian rather
    // than a raw key. The structural tests above stop this from happening, but
    // the fallback decides what a stale build does.
    expect(translate("en", "common.units")).toBe("units");
  });
});

describe("translatorFor", () => {
  it("binds the language so components take t, not a locale", () => {
    const t = translatorFor("ka");

    expect(t("nav.orders")).toBe("შეკვეთები");
    expect(t("position.heldBy", { name: "Nino" })).toContain("Nino");
  });
});

describe("isLanguage", () => {
  it("accepts the two this app has", () => {
    expect(isLanguage("ka")).toBe(true);
    expect(isLanguage("en")).toBe(true);
  });

  it("rejects everything else", () => {
    expect(isLanguage("ru")).toBe(false);
    expect(isLanguage("")).toBe(false);
    expect(isLanguage(null)).toBe(false);
    expect(isLanguage(undefined)).toBe(false);
    expect(isLanguage(2)).toBe(false);
  });
});

describe("the vocabulary a Georgian speaker still has to review", () => {
  it("covers the onboarding screen the user asked for", () => {
    // Doc 05 §3.7 and the note carried forward on 22 August 2026: a manager
    // hires and deactivates. There is no delete, in the API or in these strings
    // (BR-86).
    for (const key of [
      "pickers.add",
      "pickers.deactivate",
      "pickers.reactivate",
      "pickers.deactivateWarning",
      "pickers.temporaryPassword",
    ] as const) {
      expect(ka[key]).toBeTruthy();
      expect(en[key]).toBeTruthy();
    }

    // BR-86 is about **accounts**: people are deactivated, never deleted,
    // because every scan and write-off points at a name the audit trail has to
    // resolve. Scoped to `pickers.*` rather than every key — 1C really does
    // cancel orders (BR-63), and `orders.deleted` is a status a manager needs
    // to see, not an action anybody takes here.
    const deleteWording = Object.keys(ka).filter(
      (key) => key.startsWith("pickers.") && /delete|remove/i.test(key),
    );
    expect(deleteWording).toEqual([]);
  });
});

describe("the document declares the language it is showing", () => {
  /**
   * Silent when wrong, which is why it is tested rather than eyeballed.
   *
   * Both layouts hard-code `lang="ka"` because that is the honest answer at
   * build time. If nothing corrects it on load, somebody who chose English
   * gets English words inside a document claiming to be Georgian — screen
   * readers pronounce it accordingly, and the screen looks perfect.
   */
  const withDocument = (initial: string, run: () => void) => {
    const element = { lang: initial };
    vi.stubGlobal("document", { documentElement: element });
    try {
      run();
    } finally {
      vi.unstubAllGlobals();
    }
    return element.lang;
  };

  it("sets the attribute to the chosen language", () => {
    expect(withDocument("ka", () => syncDocumentLanguage("en"))).toBe("en");
  });

  it("sets it back", () => {
    expect(withDocument("en", () => syncDocumentLanguage("ka"))).toBe("ka");
  });

  it("does nothing where there is no document, which is the static export", () => {
    vi.stubGlobal("document", undefined);
    expect(() => syncDocumentLanguage("en")).not.toThrow();
    vi.unstubAllGlobals();
  });
});
