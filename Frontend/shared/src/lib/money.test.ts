/**
 * Money. Doc 05 section 1 calls `parseFloat` a bug and a silent one, so the
 * tests here are mostly about the values that would slip past a casual check:
 * ties, the amounts that float arithmetic gets wrong, and the shapes a caller
 * might pass by mistake.
 *
 * The rounding cases mirror `apps/common/money.py`'s `ROUND_HALF_UP`. If these
 * two ever disagree, a figure on screen differs from the same figure in the
 * exported spreadsheet and somebody loses an afternoon to it.
 *
 * Separators are imported, never typed. A hand-typed space in an assertion is
 * invisible, and asserting on the wrong one is how a passing test can describe
 * output the code does not produce.
 */

import { describe, expect, it } from "vitest";

import {
  compareMoney,
  CURRENCY_SYMBOL,
  formatMoney,
  GROUP_SEPARATOR,
  isZeroMoney,
  MINUS_SIGN,
  NO_AMOUNT,
  toMinorUnits,
} from "./money";

const g = GROUP_SEPARATOR;

describe("toMinorUnits", () => {
  it("reads a four-decimal amount the way the server sends it", () => {
    expect(toMinorUnits("150.0000")).toBe(15000n);
    expect(toMinorUnits("18450.0000")).toBe(1845000n);
  });

  it("handles an amount with no decimal point at all", () => {
    expect(toMinorUnits("240")).toBe(24000n);
  });

  it("rounds ties away from zero, matching the backend", () => {
    // Python's ROUND_HALF_UP, which apps/common/money.py uses for every figure
    // that reaches a report or a spreadsheet.
    expect(toMinorUnits("2.005")).toBe(201n);
    expect(toMinorUnits("2.015")).toBe(202n);
    expect(toMinorUnits("-2.005")).toBe(-201n);
  });

  it("rounds down below a tie", () => {
    expect(toMinorUnits("2.004")).toBe(200n);
    expect(toMinorUnits("2.0049999")).toBe(200n);
  });

  it("is exact on the amounts binary floating point gets wrong", () => {
    // `0.1 + 0.2 === 0.30000000000000004`, and `(1.005).toFixed(2) === "1.00"`
    // because 1.005 is really 1.00499999999999989. Nothing here goes near a
    // double, so both are simply correct.
    expect(toMinorUnits("1.005")).toBe(101n);
    expect(toMinorUnits("0.3")).toBe(30n);
    expect(toMinorUnits("1.115")).toBe(112n);
  });

  it("stays exact past the range a double can represent", () => {
    // 2^53 is about 9.007e15. The column allows 14 digits, so this fits the
    // schema and would already be losing precision as a number.
    expect(toMinorUnits("99999999999999.99")).toBe(9999999999999999n);
  });

  it("keeps the full four places when asked for them", () => {
    expect(toMinorUnits("150.1234", 4)).toBe(1501234n);
  });
});

describe("rejecting values that are not money", () => {
  it("refuses a number by name, because that is the bug", () => {
    expect(() => toMinorUnits(150.0 as unknown as string, 2, "unitPrice")).toThrow(
      /unitPrice: money arrived as a number/,
    );
  });

  it("names parseFloat in the message, so the fix is obvious", () => {
    expect(() => toMinorUnits(1.5 as unknown as string)).toThrow(/parseFloat/);
  });

  it("refuses text that merely looks numeric", () => {
    expect(() => toMinorUnits("150,00")).toThrow(/expected a decimal string/);
    expect(() => toMinorUnits("1.5e3")).toThrow(/expected a decimal string/);
    expect(() => toMinorUnits("")).toThrow(/expected a decimal string/);
    expect(() => toMinorUnits("abc")).toThrow(/expected a decimal string/);
  });

  it("refuses NaN and Infinity rather than rendering them", () => {
    expect(() => toMinorUnits(NaN as unknown as string)).toThrow(/number/);
    expect(() => toMinorUnits(Infinity as unknown as string)).toThrow(/number/);
  });
});

describe("formatMoney", () => {
  it("groups thousands and shows two places", () => {
    expect(formatMoney("18450.0000")).toBe(`18${g}450.00`);
    expect(formatMoney("1234567.8900")).toBe(`1${g}234${g}567.89`);
  });

  it("leaves amounts under a thousand ungrouped", () => {
    expect(formatMoney("150.0000")).toBe("150.00");
    expect(formatMoney("999.9900")).toBe("999.99");
  });

  it("pads a small amount rather than dropping the leading zero", () => {
    expect(formatMoney("0.5000")).toBe("0.50");
    expect(formatMoney("0.0000")).toBe("0.00");
    expect(formatMoney("0.0400")).toBe("0.04");
  });

  it("adds the Lari sign only when asked", () => {
    expect(formatMoney("150.0000", { withSymbol: true })).toBe(`150.00${g}${CURRENCY_SYMBOL}`);
    expect(formatMoney("150.0000")).toBe("150.00");
  });

  it("renders a missing amount as a dash, not as zero", () => {
    // BR-33 strips prices from a picker's response entirely, so the field is
    // absent rather than null. Showing `0.00` would read as free.
    expect(formatMoney(null)).toBe(NO_AMOUNT);
    expect(formatMoney(undefined)).toBe(NO_AMOUNT);
  });

  it("uses a real minus sign for negatives", () => {
    expect(formatMoney("-150.0000")).toBe(`${MINUS_SIGN}150.00`);
  });

  it("can show a unit price at full precision", () => {
    expect(formatMoney("150.1234", { scale: 4 })).toBe("150.1234");
    expect(formatMoney("1500.1234", { scale: 4 })).toBe(`1${g}500.1234`);
  });

  it("can drop grouping for a form field", () => {
    expect(formatMoney("18450.0000", { grouped: false })).toBe("18450.00");
  });

  it("separates groups with a space, never a comma", () => {
    // A Georgian reader seeing `18,450.00` can read the comma as a decimal
    // separator and the figure as eighteen point four.
    expect(formatMoney("18450.0000")).not.toContain(",");
  });

  it("uses a separator that cannot break across a line", () => {
    // A price wrapped mid-number is unreadable, and misreadable. This is the
    // assertion that catches the separator being retyped as a plain space.
    expect(formatMoney("18450.0000")).not.toContain(" ");
    expect(GROUP_SEPARATOR.codePointAt(0)).toBe(0x00a0);
  });
});

describe("comparing", () => {
  it("sorts by value rather than by string", () => {
    const sorted = ["90.0000", "1000.0000", "150.0000"].sort(compareMoney);
    expect(sorted).toEqual(["90.0000", "150.0000", "1000.0000"]);
  });

  it("does not call two amounts equal just because they display the same", () => {
    // Both render as `0.01`. A sort that treated them as equal would order a
    // price column arbitrarily.
    expect(compareMoney("0.0140", "0.0060")).toBeGreaterThan(0);
  });

  it("recognises zero however it is written", () => {
    expect(isZeroMoney("0")).toBe(true);
    expect(isZeroMoney("0.0000")).toBe(true);
    expect(isZeroMoney("-0.0000")).toBe(true);
    expect(isZeroMoney("0.0001")).toBe(false);
  });
});

describe("the module offers no arithmetic", () => {
  it("exports nothing that could add two amounts", async () => {
    // Doc 05 section 3.10: the on-screen numbers must reconcile line-for-line
    // against a 1C printout. A frontend total computed from rounded line
    // amounts will eventually differ from the backend's, and the screen and the
    // spreadsheet will disagree over the same data. BR-43 puts every total on
    // the server; this asserts nobody quietly added one here.
    const money = await import("./money");
    const arithmetic = Object.keys(money).filter((name) =>
      /^(add|sum|subtract|multiply|divide|total|plus|minus)[A-Z]?/.test(name),
    );

    expect(arithmetic).toEqual([]);
  });
});
