/**
 * BR-72. Doc 02 §9.2, doc 06 §1.
 *
 * One of only two rules in the whole system that had no test named for it —
 * both live in the picker app, and doc 02 §13 is blunt about what that means:
 * "a rule with no test is not implemented."
 *
 * The reason it went untested is that it looks like it needs a camera and a
 * stopwatch. It does not. The rule is arithmetic over a barcode and a
 * timestamp, and this is that arithmetic.
 */

import { describe, expect, it } from "vitest";

import { createScanGate } from "./cooldown";
import { PRESENTATION_GAP_MS, SAME_CODE_FLOOR_MS } from "./types";

describe("BR-72: one barcode counts once per physical presentation", () => {
  it("test_br72_a_box_held_in_frame_counts_once", () => {
    const gate = createScanGate();

    // A camera decodes roughly every 33 ms. One bottle, held still, for a
    // second and a half.
    const reads = Array.from({ length: 45 }, (_, frame) =>
      gate.accepts("4620000000012", frame * 33),
    );

    expect(reads.filter(Boolean)).toHaveLength(1);
    expect(reads[0]).toBe(true);
  });

  it("test_br72_ten_bottles_need_ten_presentations", () => {
    const gate = createScanGate();
    let counted = 0;

    // Presented, taken away, presented again. A picker's rhythm leaves far
    // more than the gap between one bottle and the next.
    for (let bottle = 0; bottle < 10; bottle += 1) {
      if (gate.accepts("4620000000012", bottle * 2000)) counted += 1;
    }

    expect(counted).toBe(10);
  });

  it("refuses a repeat while the code is still in view", () => {
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    expect(gate.accepts("4620000000012", PRESENTATION_GAP_MS - 1)).toBe(false);
  });

  it("accepts the same box again once it has been out of frame and past the floor", () => {
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    // Nothing decoded in between, because the box was not in front of the lens.
    // That absence is the signal the gap is measuring: it runs from the last
    // time this code was *seen*, not from the last time it was counted.
    expect(gate.accepts("4620000000012", SAME_CODE_FLOOR_MS)).toBe(true);
  });

  it("test_br72_the_same_bottle_can_be_presented_again_at_working_speed", () => {
    /**
     * The regression the user found with a real bottle.
     *
     * At the original 1200 ms the same barcode could not be shown twice in a
     * row at any realistic speed — the gap had to be 1200 ms with the code
     * *completely* out of view, and a hand does not move that slowly. In
     * practice only a different barcode would clear it, which made scanning ten
     * identical bottles impossible.
     */
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    // Held in frame for a second, decoded densely throughout.
    for (let at = 100; at <= 1000; at += 100) gate.accepts("4620000000012", at);

    // Moved out of view, the next bottle brought up: three quarters of a second
    // of nothing decoded, which is an ordinary hand movement, and past the
    // floor since the last count.
    expect(gate.accepts("4620000000012", 1750)).toBe(true);
  });

  it("still refuses a bottle that never actually left the frame", () => {
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    // Decoded every 100 ms for four seconds. Never a gap, so never a second
    // presentation — which is the half of BR-72 that protects the count.
    for (let at = 100; at <= 4000; at += 100) {
      expect(gate.accepts("4620000000012", at)).toBe(false);
    }
  });

  it("lets a different barcode straight through", () => {
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    // A picker alternating between two products. The second code has a clock of
    // its own and nothing on it, so it is never held back by the first —
    // swallowing this would lose a real unit, and BR-39 allows mixed picking.
    expect(gate.accepts("5901234123457", 50)).toBe(true);
  });

  it("test_br72_two_products_alternating_are_both_counted_every_time", () => {
    /**
     * The behaviour the single-clock design was reaching for, kept.
     *
     * A picker working a mixed order at a normal pace, two products in hand.
     * Every presentation of each is a real unit and every one has to count.
     */
    const gate = createScanGate();
    let counted = 0;

    for (let round = 0; round < 4; round += 1) {
      if (gate.accepts("4620000000012", round * 4000)) counted += 1;
      if (gate.accepts("5901234123457", round * 4000 + 2000)) counted += 1;
    }

    expect(counted).toBe(8);
  });

  it("test_br72_two_boxes_in_frame_at_once_do_not_count_each_other_through", () => {
    /**
     * One shelf, two neighbouring products, both in the viewfinder.
     *
     * `BarcodeDetector.detect()` returns an **array**, and the provider asks the
     * gate about every result — so the reads arrive alternating A, B, A, B at
     * decode speed. The old gate kept one `lastBarcode` and read every switch as
     * proof the hand had moved, so it accepted all of them: thirty a second,
     * filling a twelve-unit position from a single box while the picker stood
     * still. The rule that stops exactly that, defeated by standing in an
     * ordinary aisle.
     *
     * Each code now carries its own clock, so each is one presentation.
     */
    const gate = createScanGate();
    let a = 0;
    let b = 0;

    // Two and a half seconds of both codes decoding in the same frames.
    for (let frame = 0; frame < 75; frame += 1) {
      const at = frame * 33;
      if (gate.accepts("4620000000012", at)) a += 1;
      if (gate.accepts("5901234123457", at)) b += 1;
    }

    expect(a).toBe(1);
    expect(b).toBe(1);
  });

  it("still refuses the same code when another one is interleaved with it", () => {
    /**
     * The narrow version of the case above, and the assertion this file used to
     * make the other way round: a second bottle of the same product cannot be
     * presented 100 ms after the first, whatever else the camera saw in between.
     * A hand does not move that fast, so a repeat that quick is the decoder
     * alternating between two things it can see — never a new unit.
     */
    const gate = createScanGate();

    expect(gate.accepts("4620000000012", 0)).toBe(true);
    expect(gate.accepts("5901234123457", 50)).toBe(true);
    expect(gate.accepts("4620000000012", 100)).toBe(false);
  });

  it("forgets a code once it is past both windows, so the map cannot grow all shift", () => {
    const gate = createScanGate();

    // Fifty distinct products, each presented once, well apart.
    for (let n = 0; n < 50; n += 1) {
      expect(gate.accepts(`code-${n}`, n * 5000)).toBe(true);
    }

    // The first one is long gone from memory, and counts again as it should.
    expect(gate.accepts("code-0", 50 * 5000)).toBe(true);
  });

  it("forgets everything on reset", () => {
    const gate = createScanGate();
    gate.accepts("4620000000012", 0);

    // Between two positions: the camera restarts and nothing is carried over.
    gate.reset();

    expect(gate.accepts("4620000000012", 1)).toBe(true);
  });
});

describe("why there is exactly one of these, and where", () => {
  /**
   * Three bugs came out of a second gate on the screen, downstream of the
   * scanner's own, and the last one is the reason there is now only one.
   *
   * **Two stateful gates in series can never agree.** The scanner's gate
   * accepts a read and starts its timer; the screen's gate then refuses it, so
   * nothing is counted — but both clocks have moved on, out of phase. A picker
   * presenting the same bottle finds it counted sometimes and ignored
   * sometimes, with no way to tell which. That is worse than either gate alone.
   *
   * BR-72 lives in `ScannerProvider` (doc 02 §9.2). The screen keeps only a
   * stateless "one request in the air at a time" guard, which composes safely
   * because it holds no clock and remembers no barcode.
   */
  it("loses a presentation to a gate that already moved on", () => {
    const scanner = createScanGate();
    const screen = createScanGate(0, SAME_CODE_FLOOR_MS);

    // First bottle: the scanner passes it and the screen counts it.
    expect(scanner.accepts("4620000000012", 0)).toBe(true);
    expect(screen.accepts("4620000000012", 0)).toBe(true);

    // Second bottle at a sensible pace. The scanner passes it and — crucially —
    // records having done so, starting its floor again from here.
    expect(scanner.accepts("4620000000012", 1600)).toBe(true);
    // But the screen never sees it: a request was still in the air, so the read
    // was dropped before this gate. Nothing is counted.

    // Third presentation. The scanner is now blocking on a floor it started for
    // a scan that never happened, so this bottle is lost too.
    expect(scanner.accepts("4620000000012", 2000)).toBe(false);
    expect(scanner.accepts("4620000000012", 2600)).toBe(false);

    // The picker has presented three bottles and had one counted, with nothing
    // on screen to explain the other two.
  });

  it("one gate alone counts every presentation at a working pace", () => {
    const only = createScanGate();
    let counted = 0;

    for (let bottle = 0; bottle < 6; bottle += 1) {
      if (only.accepts("4620000000012", bottle * 2000)) counted += 1;
    }

    expect(counted).toBe(6);
  });
});
