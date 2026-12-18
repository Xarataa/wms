/**
 * One interface, several cameras. Doc 02 §3.5, §9.2.
 *
 * The scanner sits behind this from the first commit for a reason that is
 * written into the plan: reading EAN-13 off a **curved bottle** under warehouse
 * lighting is harder than reading a QR code, and browser scanning is slower
 * than native. If the week-2 aisle test fails, the fallback is Capacitor with
 * the ML Kit plugin — and that swap has to be a new file here, not a rewrite of
 * the screen.
 *
 * Doc 02 §9.2 writes the interface as `start(onScan)`. It takes a video element
 * as well, because doc 05 §2.7 puts a live viewfinder on the screen and the
 * frames have to be rendered somewhere the picker can see. Everything else is
 * as specified.
 */

export interface ScannerProvider {
  /** A name for logs and for the "which scanner am I on" question. */
  readonly name: string;

  /** Whether this implementation can run in this browser at all. */
  isSupported(): boolean;

  /**
   * Open the camera and call `onScan` for each accepted read.
   *
   * Rejects if the camera is unavailable or permission is refused — the screen
   * turns that into a message, because a black rectangle tells a picker nothing.
   */
  start(video: HTMLVideoElement, onScan: (barcode: string) => void): Promise<void>;

  /** Release the camera. Safe to call when not started. */
  stop(): void;
}

/**
 * BR-72: the same barcode counts once per physical presentation.
 *
 * A camera reads the same box many times a second. Without this, one bottle
 * held in frame fills a twelve-unit position instantly and the picker has no
 * idea what happened. Ten bottles must need ten presentations.
 *
 * **This is a gap, not a cooldown, and the difference is the whole rule.** What
 * ends a presentation is the code *leaving the camera's view* — so the clock
 * runs from the last time the code was seen, not from the last time it was
 * counted. A bottle held steadily in frame is seen continuously and stays one
 * scan for as long as it is there; measuring from the last accepted scan
 * instead would make that same bottle tick upward on a timer, silently, in the
 * exact direction BR-40 exists to prevent.
 *
 * **600 ms, and doc 02 §9.2 says 1200.** The deviation is deliberate and was
 * found by the user with a real bottle: at 1200 ms the same bottle could not be
 * presented twice in a row at any realistic speed, because the gap has to be
 * 1200 ms of the code being *completely* out of view and a hand does not move
 * that slowly. Only showing a different barcode would clear it. 600 ms is
 * comfortably longer than a decode dropping a frame or two on a blur, and
 * comfortably shorter than a deliberate move away and back.
 *
 * It is a single named constant because it is the number most likely to want
 * changing after the aisle test.
 */
export const PRESENTATION_GAP_MS = 600;

/**
 * The floor between two counts of the *same* barcode, however it is presented.
 *
 * Raised by the user, who asked for a fixed rest after each scan. It is worth
 * having, and for a reason the gap above cannot cover on its own: if the
 * decoder loses the code for a moment — a blur as the hand moves, a reflection
 * — while the bottle is still in front of the camera, the gap lapses and the
 * same bottle counts twice. That is the silent, expensive direction.
 *
 * **1500 ms rather than the 3000 the user suggested**, and the difference is
 * throughput. This is a hard floor on how fast a position can be filled: at
 * three seconds a 24-unit position takes at least 69 seconds of enforced
 * waiting, and at 1.5 it takes 35 — against a picker's natural rhythm of
 * roughly two to three seconds a bottle, which neither number actually
 * obstructs. 1.5 s is comfortably longer than any plausible decode dropout and
 * short enough never to be the thing a picker is waiting for.
 *
 * **A different barcode is not held back at all.** Two products alternating is
 * two real items, and a floor there would punish the mixed picking BR-39
 * explicitly allows.
 *
 * One constant, easy to change once the aisle test has an opinion.
 */
export const SAME_CODE_FLOOR_MS = 1500;
