/**
 * BR-72, on its own, with no camera attached. Doc 02 §9.2.
 *
 * **"The scanner counts one barcode once per physical presentation."** A camera
 * decodes the same box every frame — thirty times a second — so without this a
 * single bottle held in front of the lens would fill a twelve-unit position
 * before the picker could move their hand, and every one of those scans would
 * be a real row in the database.
 *
 * **Every barcode carries its own clock.** A presentation ends when *that* code
 * goes out of view — measured from the last time it was seen, not the last time
 * it was counted, so a bottle held in frame is one scan for as long as it is
 * there. Two products alternating are two independent clocks, so neither
 * swallows the other and the mixed picking BR-39 allows is untouched.
 *
 * **One shared clock was the first design, and a shelf broke it.** It kept a
 * single `lastBarcode` and treated *any* different code as proof the hand had
 * moved, which is sound only while the camera sees one code at a time. It does
 * not: `BarcodeDetector.detect()` returns an array, and the provider asks about
 * each result. With two boxes in the viewfinder — one shelf, two neighbouring
 * products — the reads alternate A, B, A, B, every one of them looks like the
 * hand moved, and every one is accepted. Thirty times a second. That is the
 * exact failure BR-72 exists to prevent, reached by standing in an ordinary
 * aisle, and it is why the state below is keyed by barcode.
 *
 * Kept free of the DOM and of the clock so BR-72 can be tested as arithmetic
 * rather than by waiting 1.2 seconds in a browser — the rule had no test at all
 * before this, and doc 06 §1 listed it as one of only two that did not.
 */

import { PRESENTATION_GAP_MS, SAME_CODE_FLOOR_MS } from "./types";

export interface ScanGate {
  /**
   * Should this read be passed on, or is it the same box still in frame?
   *
   * Every call counts as a sighting **of that barcode** and moves its gap, so
   * callers must ask exactly once per decode — including for reads they intend
   * to ignore, and including every result in a frame that decoded several.
   */
  accepts(barcode: string, at: number): boolean;
  /** Forget every code seen, so the next read is accepted whatever it is. */
  reset(): void;
}

/** What the gate remembers about one barcode. */
interface Sighting {
  /** The last decode of this code, accepted or not. The gap runs from here. */
  seenAt: number;
  /** The last decode of this code that was passed on. The floor runs from here. */
  acceptedAt: number;
}

export function createScanGate(
  gapMs: number = PRESENTATION_GAP_MS,
  floorMs: number = SAME_CODE_FLOOR_MS,
): ScanGate {
  const sightings = new Map<string, Sighting>();

  /**
   * Drop codes far enough in the past that they cannot refuse anything.
   *
   * Without it the map grows for the life of the screen — small, but unbounded,
   * and a picker works a whole shift. The horizon is the longer of the two
   * windows, and dropping past it is safe rather than approximate: `acceptedAt`
   * is never later than `seenAt`, so a code last seen beyond the horizon is
   * beyond both windows at once and would be accepted anyway.
   */
  const forgetStale = (at: number): void => {
    const horizon = Math.max(gapMs, floorMs);
    for (const [code, sighting] of sightings) {
      if (at - sighting.seenAt >= horizon) sightings.delete(code);
    }
  };

  return {
    accepts(barcode: string, at: number): boolean {
      const seen = sightings.get(barcode);

      // Still in front of the lens: one presentation, however long it lasts.
      const stillInView = seen !== undefined && at - seen.seenAt < gapMs;
      // Or it did leave, but not for long enough to be a different bottle. This
      // is the one that catches a decode dropping out mid-scan — a blur, a
      // reflection — and counting the same bottle twice.
      const tooSoon = seen !== undefined && at - seen.acceptedAt < floorMs;

      const accepted = !stillInView && !tooSoon;

      // Recorded even when refused. A box held steadily in frame keeps pushing
      // its own gap forward, so it stays one scan for as long as it is there
      // rather than counting again on a timer.
      sightings.set(barcode, {
        seenAt: at,
        acceptedAt: accepted ? at : (seen?.acceptedAt ?? 0),
      });
      forgetStale(at);

      return accepted;
    },

    reset(): void {
      sightings.clear();
    },
  };
}
