/**
 * What the scanner is willing to read, and how hard it looks.
 *
 * Its own module, with no browser imports, so the configuration that actually
 * ships can be handed straight to a decoder in a test. A copy of these settings
 * in a test file would prove only that the copy works.
 */

import { BarcodeFormat, DecodeHintType } from "@zxing/library";

/**
 * Every symbology ZXing knows, named rather than left to a default.
 *
 * Two of these are the reason the list is explicit. **EAN-8** is the 8-digit
 * retail barcode on small items, and the user found it would not read — a
 * default format set that quietly omits it looks exactly like a camera that
 * cannot focus. **QR** carries BR-69's warehouse labels, which hold text like
 * `WMS-151776-12` that EAN-13 cannot encode at all.
 *
 * The rest cost nothing to enable and remove a whole category of "why will this
 * one box not scan".
 */
export const EVERY_FORMAT = [
  BarcodeFormat.AZTEC,
  BarcodeFormat.CODABAR,
  BarcodeFormat.CODE_39,
  BarcodeFormat.CODE_93,
  BarcodeFormat.CODE_128,
  BarcodeFormat.DATA_MATRIX,
  BarcodeFormat.EAN_8,
  BarcodeFormat.EAN_13,
  BarcodeFormat.ITF,
  BarcodeFormat.MAXICODE,
  BarcodeFormat.PDF_417,
  BarcodeFormat.QR_CODE,
  BarcodeFormat.RSS_14,
  BarcodeFormat.RSS_EXPANDED,
  BarcodeFormat.UPC_A,
  BarcodeFormat.UPC_E,
  BarcodeFormat.UPC_EAN_EXTENSION,
];

/**
 * The hints the running scanner uses. Exported so a test can prove that this
 * exact configuration decodes the formats a warehouse depends on.
 */
export function scanHints(): Map<DecodeHintType, unknown> {
  return new Map<DecodeHintType, unknown>([
    [DecodeHintType.POSSIBLE_FORMATS, EVERY_FORMAT],
    // Slower per frame, and worth it: a barcode on a curved bottle under
    // warehouse lighting is exactly the case this setting exists for.
    [DecodeHintType.TRY_HARDER, true],
  ]);
}

/**
 * How often the decoder looks, in milliseconds.
 *
 * ZXing defaults both of these to 500 ms, which is too slow twice over. It
 * makes the scanner feel sluggish, and — less obviously — it makes BR-72
 * unreliable: the gap that decides a code has left the camera's view is
 * measured between sightings, and sightings half a second apart are far too
 * coarse to tell "moved away" from "not looked at yet".
 */
export const SCAN_INTERVAL_MS = 100;

/**
 * What to ask the camera for.
 *
 * **1920 wide, not 1280.** Raised by the user finding an EAN-8 that would not
 * read: the decoder is fine — proved against a rendered one — but a printed
 * barcode with a tight white margin needs pixels, and a 1280-wide frame of a
 * label held at arm's length leaves only a handful across each bar. More pixels
 * is the one lever available here that does not involve reprinting labels.
 *
 * `ideal` throughout rather than `exact`. A laptop has no environment-facing
 * camera and may not offer 1080p, and `exact` would fail outright rather than
 * falling back to what there is — which is how the screen becomes untestable on
 * a desk.
 */
export const CAMERA: MediaStreamConstraints = {
  video: {
    facingMode: { ideal: "environment" },
    width: { ideal: 1920 },
    height: { ideal: 1080 },
  },
  audio: false,
};
