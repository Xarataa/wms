/**
 * Interface language. Doc 05 §1, doc 02 §5.7.
 *
 * **Georgian is the default**, and English is the second language rather than
 * the source one. The keys are English because code is, but `ka.json` is what
 * a picker sees and it is the file that must read naturally — a literal
 * translation of "position" or "claim" will get the app mocked on the floor
 * (doc 02 §5.7). A Georgian speaker reviews this vocabulary before launch; that
 * review is still outstanding.
 *
 * **This does not translate errors.** The server sends `message` and
 * `messageKa` for every domain failure, already interpolated, because only it
 * knows the holder's name or the excess quantity. See `api/errors.ts`.
 *
 * Georgian runs roughly 15–20% longer than English (doc 05 §2.2), so every
 * layout is built against `ka` and checked against `en`, never the reverse.
 */

import en from "./en.json";
import ka from "./ka.json";

export const LANGUAGES = ["ka", "en"] as const;
export type Language = (typeof LANGUAGES)[number];

/** Doc 05 §2.2: Georgian first. */
export const DEFAULT_LANGUAGE: Language = "ka";

/**
 * Every key, taken from the Georgian file rather than a hand-written union.
 *
 * `ka` is the source of truth because it is the default a picker sees. A key
 * added to `en` alone is not a feature anybody in the warehouse can use, and
 * this makes TypeScript say so.
 */
export type MessageKey = keyof typeof ka;

const CATALOGS: Record<Language, Record<string, string>> = { ka, en };

/**
 * Values interpolated into `{placeholders}`. Numbers are formatted by the caller.
 *
 * **`count` is special**, and only `count`. Where it is a number, it also picks
 * between a key's singular and plural forms — see `translate`. Every other
 * placeholder is substituted and nothing more, `{qty}` included, because a
 * quantity that happens to be on screen is not always the thing a sentence
 * agrees with.
 */
export type Vars = Record<string, string | number>;

/**
 * One per language, built once. `Intl.PluralRules` is not cheap to construct
 * and this runs on every label that carries a number.
 */
const PLURAL_RULES = new Map<Language, Intl.PluralRules>();

function categoryFor(language: Language, count: number): Intl.LDMLPluralRule {
  let rules = PLURAL_RULES.get(language);
  if (!rules) {
    rules = new Intl.PluralRules(language);
    PLURAL_RULES.set(language, rules);
  }
  return rules.select(count);
}

/**
 * The singular form of a key, where the count calls for one and the file has one.
 *
 * **The plural form is the key itself**, and the singular is `key.one`. That is
 * the way round it is because it makes this change additive: every existing key
 * keeps its meaning and its type, every call site that was already passing
 * `count` starts reading correctly, and the only edits are the `.one` entries
 * beside the strings that needed them. The reverse — a `.other` suffix on
 * everything — would have renamed 450 keys to fix ten.
 *
 * Both languages have exactly two categories here and both split at one, which
 * is checked rather than assumed (`Intl.PluralRules` for `ka` and `en`, in the
 * tests). The rule still runs per language rather than being hard-coded to
 * `count === 1`: that is true of these two and not of the next one, and this is
 * the line that would otherwise have to be found again.
 *
 * **In Georgian the two forms are usually the same words.** A noun after a
 * numeral does not take the plural, so most `ka` singulars repeat their base
 * deliberately — that is a statement a reviewer can check, not an oversight.
 */
function singularFor(language: Language, key: MessageKey, vars: Vars): string | undefined {
  const count = vars.count;
  if (typeof count !== "number") return undefined;
  if (categoryFor(language, count) !== "one") return undefined;
  return CATALOGS[language][`${key}.one`];
}

/**
 * Look up a key and fill its placeholders.
 *
 * A missing key returns the key itself. That is deliberate: a blank label is
 * invisible in review and ships, while `orders.myTeam` sitting in a button is
 * impossible to miss and tells whoever sees it exactly what to add. The tests
 * are what stop it reaching a warehouse.
 */
export function translate(language: Language, key: MessageKey, vars?: Vars): string {
  const plural = vars ? singularFor(language, key, vars) : undefined;
  const template =
    plural ?? CATALOGS[language][key] ?? CATALOGS[DEFAULT_LANGUAGE][key] ?? key;
  if (!vars) return template;

  return template.replace(/\{(\w+)\}/g, (whole, name: string) =>
    // An unfilled placeholder stays visible rather than becoming an empty gap,
    // for the same reason a missing key does.
    Object.hasOwn(vars, name) ? String(vars[name]) : whole,
  );
}

/** A bound translator, so components take `t` rather than the language. */
export type Translator = (key: MessageKey, vars?: Vars) => string;

export function translatorFor(language: Language): Translator {
  return (key, vars) => translate(language, key, vars);
}

/** Narrow a stored or header value to a language this app has. */
export function isLanguage(value: unknown): value is Language {
  return typeof value === "string" && (LANGUAGES as readonly string[]).includes(value);
}

/**
 * The language to start in.
 *
 * Order: what the person last chose, then Georgian. **Not** the browser's
 * `navigator.language` — a warehouse phone shipped with an English locale would
 * otherwise open in English for a Georgian speaker who never asked for it, and
 * doc 05 §2.2 makes Georgian the default rather than a fallback.
 */
export const LANGUAGE_STORAGE_KEY = "wms.language";

export function initialLanguage(stored: string | null | undefined): Language {
  return isLanguage(stored) ? stored : DEFAULT_LANGUAGE;
}

export { en, ka };
