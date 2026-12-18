/**
 * Money. Doc 05 section 1, doc 02 section 5.1, BR-43.
 *
 * The server sends every amount as a **quoted decimal string** - `"150.0000"`,
 * four decimal places - decided 22 August 2026. Nothing here ever converts one
 * to a JavaScript `number`, at any point, for any reason. `parseFloat("150.00")`
 * looks correct on every price anyone thinks to test and turns some other price
 * into `149.99999999999997`, and the failure surfaces as a report that will not
 * reconcile against a 1C printout - by which time managers have stopped
 * trusting the app.
 *
 * So amounts are parsed into `bigint` minor units and formatted from there.
 * `bigint` is exact at any size; `number` is exact only up to 2^53, and only
 * for integers.
 *
 * **There is deliberately no arithmetic here.** No `add`, no `sum`, no
 * `multiply`. Every total, every VAT figure and every discount is computed by
 * the backend under BR-43 and sent whole. A frontend that adds up line amounts
 * to show its own total will eventually disagree with the exported spreadsheet
 * - same data, different rounding - and doc 05 section 3.10 is explicit that
 * the on-screen numbers must reconcile line-for-line. If a screen needs a
 * figure that does not exist in a response, the fix is a backend field, not a
 * loop.
 *
 * **Every non-ASCII character used in output is a named constant**, declared
 * once below and never typed inline. The separator especially is invisible in
 * an editor and became the wrong kind of space once already while this module
 * was being written - the code and its own comment disagreed, and only a test
 * caught it. Tests import these constants for the same reason: an assertion
 * with a hand-typed space passes or fails on something nobody can see.
 */

/**
 * What the server is allowed to send. Bounded on purpose: the database columns
 * are `DecimalField(max_digits=14, decimal_places=4)`, so anything longer is
 * not a big amount, it is a bug or a different field.
 */
const DECIMAL_STRING = /^-?\d{1,14}(?:\.\d{1,8})?$/;

/** Two decimal places on screen, matching `to_cents()` in the backend. */
export const DISPLAY_SCALE = 2;

/** Georgian Lari, U+20BE. */
export const CURRENCY_SYMBOL = "₾";

/**
 * Thousands separator, and what sits between an amount and the Lari sign.
 *
 * A space rather than a comma: a Georgian reader seeing `18,450.00` can take
 * the comma for a decimal separator and read the figure as eighteen point four.
 *
 * A **no-break** space (U+00A0) rather than a plain one, so a price never wraps
 * across a line in the middle, where it becomes unreadable and - worse -
 * misreadable. U+00A0 rather than the typographically nicer narrow U+202F
 * because every font on an Android phone has it, and a missing-glyph box inside
 * a price is not a trade worth making.
 */
export const GROUP_SEPARATOR = " ";

/** U+2212, the real minus sign. A hyphen is narrower and reads as punctuation. */
export const MINUS_SIGN = "−";

/** Shown where an amount does not exist. Never `0.00`, which reads as free. */
export const NO_AMOUNT = "—";

export interface FormatMoneyOptions {
  /** Append the Lari sign. Off by default - tables repeat it into noise. */
  readonly withSymbol?: boolean;
  /** Decimal places to show. Two everywhere except where a unit price needs more. */
  readonly scale?: number;
  /** Thousands grouping. On by default; off for form fields. */
  readonly grouped?: boolean;
}

/**
 * Reject anything that is not a decimal string, loudly and by name.
 *
 * A `number` here is the specific mistake this whole module exists to prevent,
 * so it gets its own message rather than falling into the generic one. By the
 * time a value is a `number` the precision is already gone - rounding it back
 * would hide the bug rather than fix it.
 */
function assertDecimalString(amount: unknown, field: string): asserts amount is string {
  if (typeof amount === "number") {
    throw new TypeError(
      `${field}: money arrived as a number (${amount}). ` +
        "The API sends quoted decimal strings and they must stay strings - " +
        "a number has already lost precision before it reaches here. " +
        "Look for a parseFloat, a Number(), or a JSON body built by hand.",
    );
  }
  if (typeof amount !== "string" || !DECIMAL_STRING.test(amount)) {
    throw new TypeError(
      `${field}: expected a decimal string such as "150.0000", got ${JSON.stringify(amount)}.`,
    );
  }
}

/**
 * A decimal string as an exact `bigint` at `scale` decimal places.
 *
 * Ties round away from zero, matching Python's `ROUND_HALF_UP` in
 * `apps/common/money.py`. The two must agree or a figure on screen will differ
 * from the same figure in the exported spreadsheet by one minor unit, which is
 * exactly the kind of discrepancy that costs an afternoon to chase.
 */
export function toMinorUnits(amount: string, scale = DISPLAY_SCALE, field = "amount"): bigint {
  assertDecimalString(amount, field);

  const negative = amount.startsWith("-");
  const unsigned = negative ? amount.slice(1) : amount;
  const [whole = "0", fraction = ""] = unsigned.split(".");

  const kept = fraction.slice(0, scale).padEnd(scale, "0");
  const magnitude = BigInt(whole + kept);

  // The first digit dropped decides the rounding; the rest cannot change it.
  const nextDigit = fraction.charAt(scale);
  const roundsUp = nextDigit !== "" && nextDigit >= "5";
  const rounded = roundsUp ? magnitude + 1n : magnitude;

  return negative ? -rounded : rounded;
}

/**
 * Render an amount for a person. `"18450.0000"` becomes `18`, a no-break space,
 * `450.00`.
 */
export function formatMoney(
  amount: string | null | undefined,
  options: FormatMoneyOptions = {},
): string {
  const { withSymbol = false, scale = DISPLAY_SCALE, grouped = true } = options;

  if (amount === null || amount === undefined) return NO_AMOUNT;

  const minor = toMinorUnits(amount, scale);
  const negative = minor < 0n;
  const digits = (negative ? -minor : minor).toString().padStart(scale + 1, "0");

  const whole = digits.slice(0, digits.length - scale);
  const fraction = scale > 0 ? digits.slice(digits.length - scale) : "";

  const grouping = grouped ? whole.replace(/\B(?=(\d{3})+(?!\d))/g, GROUP_SEPARATOR) : whole;
  const body = scale > 0 ? `${grouping}.${fraction}` : grouping;

  const sign = negative ? MINUS_SIGN : "";
  const symbol = withSymbol ? `${GROUP_SEPARATOR}${CURRENCY_SYMBOL}` : "";

  return `${sign}${body}${symbol}`;
}

/**
 * Compare two amounts. The only operation offered, because sorting a price
 * column is a presentation concern and cannot make the numbers disagree with
 * the backend.
 *
 * Returns a negative number, zero, or a positive number, so it drops straight
 * into `Array.prototype.sort`.
 */
export function compareMoney(a: string, b: string): number {
  // Four places, not two: sorting must not treat amounts that differ below the
  // displayed precision as equal, or a sorted column looks arbitrarily ordered.
  const left = toMinorUnits(a, 4, "a");
  const right = toMinorUnits(b, 4, "b");

  if (left < right) return -1;
  if (left > right) return 1;
  return 0;
}

/** True when an amount is exactly zero, however it is written. */
export function isZeroMoney(amount: string): boolean {
  return toMinorUnits(amount, 4) === 0n;
}
