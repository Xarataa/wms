/**
 * The scanner reads what a warehouse actually holds up to it.
 *
 * Written after the user found that **8-digit barcodes would not scan**. The
 * cause turned out not to be the configuration — but proving that took building
 * a barcode and feeding it to the decoder, and a check that valuable should not
 * be a thing somebody does once by hand and throws away.
 *
 * These render real barcodes as pixels and decode them through
 * `scanHints()` — the same object the running scanner uses, imported rather
 * than copied, so a format quietly dropping out of that list fails here.
 *
 * What it deliberately does **not** test is a camera, lighting, focus, or a
 * curved bottle. Doc 02 §10 puts that in the aisle, in week 2, and nothing here
 * substitutes for it.
 */

import {
  BinaryBitmap,
  HybridBinarizer,
  MultiFormatReader,
  RGBLuminanceSource,
} from "@zxing/library";
import { describe, expect, it } from "vitest";

import { scanHints } from "./formats";

/** EAN left-hand (odd parity) digit patterns. */
const LEFT_ODD = [
  "0001101", "0011001", "0010011", "0111101", "0100011",
  "0110001", "0101111", "0111011", "0110111", "0001011",
];
/** Left-hand even parity, which is what encodes EAN-13's first digit. */
const LEFT_EVEN = [
  "0100111", "0110011", "0011011", "0100001", "0011101",
  "0111001", "0000101", "0010001", "0001001", "0010111",
];
/** Right-hand patterns are the inverse of the odd left-hand ones. */
const RIGHT = LEFT_ODD.map((pattern) =>
  [...pattern].map((bit) => (bit === "0" ? "1" : "0")).join(""),
);
/** Which left-hand digits use even parity, selected by EAN-13's first digit. */
const PARITY = [
  "OOOOOO", "OOEOEE", "OOEEOE", "OOEEEO", "OEOOEE",
  "OEEOOE", "OEEEOO", "OEOEOE", "OEOEEO", "OEEOEO",
];

function ean8(code: string): string {
  const digits = [...code].map(Number);
  return [
    "101",
    ...digits.slice(0, 4).map((d) => LEFT_ODD[d]),
    "01010",
    ...digits.slice(4).map((d) => RIGHT[d]),
    "101",
  ].join("");
}

function ean13(code: string): string {
  const digits = [...code].map(Number);
  const parity = PARITY[digits[0]];
  return [
    "101",
    ...digits.slice(1, 7).map((d, i) => (parity[i] === "O" ? LEFT_ODD[d] : LEFT_EVEN[d])),
    "01010",
    ...digits.slice(7).map((d) => RIGHT[d]),
    "101",
  ].join("");
}

/**
 * Turn a module string into a greyscale image.
 *
 * `quietModules` is the white margin either side, and it is the whole reason
 * this helper takes it as a parameter — see the last test.
 */
function decode(modules: string, quietModules: number): string | null {
  const moduleWidth = 3;
  const height = 120;
  const width = (modules.length + quietModules * 2) * moduleWidth;
  const luminance = new Uint8ClampedArray(width * height);

  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      // Not named `module`: Next's lint reserves that identifier.
      const at = Math.floor(x / moduleWidth) - quietModules;
      const dark = at >= 0 && at < modules.length && modules[at] === "1";
      luminance[y * width + x] = dark ? 0 : 255;
    }
  }

  const reader = new MultiFormatReader();
  reader.setHints(scanHints());
  try {
    const source = new RGBLuminanceSource(luminance, width, height);
    return reader.decodeWithState(new BinaryBitmap(new HybridBinarizer(source))).getText();
  } catch {
    return null;
  }
}

describe("the formats a warehouse holds up to the camera", () => {
  it("reads an 8-digit barcode", () => {
    // The user's own code, from the box they tested with. EAN-8 was missing
    // from ZXing's default set, which is why the list is named explicitly.
    expect(decode(ean8("48606639"), 9)).toBe("48606639");
  });

  it("reads a 13-digit barcode", () => {
    // A real one, off a real product, added by hand through the manager screen
    // during testing. The retail catalogue's usual shape.
    expect(decode(ean13("4860019001162"), 9)).toBe("4860019001162");
  });
});

describe("what the seeded catalogue actually contains", () => {
  /**
   * **The seeded barcodes are not real barcodes**, and finding that out with a
   * printer and a phone would cost somebody an afternoon.
   *
   * `seed --with-catalog` generates plausible-looking numbers. They are perfect
   * as database values — every rule about resolving a code to an article works
   * on them — but several cannot exist as printed symbols: `4620000000012` is
   * thirteen digits with the wrong check digit, and the pack-size codes like
   * `46298836011` are eleven digits, which is not an EAN length at all.
   *
   * So a scanner will never read one, however good the camera is. Testing the
   * physical scan needs a code off a real product, added through the manager's
   * barcode screen — which is exactly what the user did.
   */
  it("cannot render a seeded code as a scannable EAN-13", () => {
    const wrongCheckDigit = "4620000000012";

    // Rendered anyway, and the decoder refuses it — as a real scanner would.
    expect(decode(ean13(wrongCheckDigit), 9)).toBeNull();

    // The same number with the check digit it should have reads perfectly, which
    // is what proves the failure is the data rather than the decoder.
    expect(decode(ean13("4620000000013"), 9)).toBe("4620000000013");
  });
});

describe("why a printed barcode can still fail", () => {
  it("needs white space either side, and fails without it", () => {
    /**
     * Not a defect — a property of the symbology, and the answer to "the
     * decoder is fine, so why will this box not scan".
     *
     * EAN requires a quiet zone of several modules of white before the first
     * bar and after the last. A label printed tight to its own edge does not
     * have one, and no amount of camera or configuration recovers it. The fix
     * is physical: more margin, a lighter background behind the label, or a
     * different label.
     */
    const code = ean8("48606639");

    expect(decode(code, 9)).toBe("48606639");
    expect(decode(code, 7)).toBe("48606639");
    // Three modules of margin, which is roughly what a tightly printed label
    // gives, and it is already too little.
    expect(decode(code, 3)).toBeNull();
    expect(decode(code, 1)).toBeNull();
  });
});
