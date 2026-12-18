/**
 * The two browser cameras, behind one interface. Doc 02 §3.5, §9.2.
 *
 * `BarcodeDetectorScanner` first, `ZxingScanner` second, and doc 02 names
 * `CapacitorMLKitScanner` as the third if the aisle test says the browser is
 * too slow. Nothing above this file knows which one is running.
 *
 * **Every symbology is enabled, not just the retail ones**, and that is a
 * requirement rather than a default. BR-69's warehouse labels are QR codes
 * containing `WMS-151776-12` — letters and hyphens, which EAN-13 cannot encode
 * at all — so a scanner set up for the retail catalogue alone would silently
 * never read one, and the failure would look like a broken label rather than a
 * missing line of configuration.
 */

import { BrowserMultiFormatReader } from "@zxing/browser";

import { createScanGate } from "./cooldown";
import { CAMERA, SCAN_INTERVAL_MS, scanHints } from "./formats";
import type { ScannerProvider } from "./types";

/** Minimal shape of the browser's own detector, which TypeScript has no types for. */
interface BarcodeDetectorLike {
  detect(source: CanvasImageSource): Promise<Array<{ rawValue: string }>>;
}
interface BarcodeDetectorConstructor {
  new (options?: { formats?: string[] }): BarcodeDetectorLike;
}

function nativeDetector(): BarcodeDetectorConstructor | null {
  if (typeof window === "undefined") return null;
  const candidate = (window as unknown as { BarcodeDetector?: BarcodeDetectorConstructor })
    .BarcodeDetector;
  return typeof candidate === "function" ? candidate : null;
}

/**
 * Chrome's own decoder. Fast, and the one a warehouse phone will actually use.
 */
export function createBarcodeDetectorScanner(): ScannerProvider {
  const gate = createScanGate();
  let stream: MediaStream | null = null;
  let running = false;
  /**
   * `stop()` was called, possibly before `start()` finished opening the camera.
   *
   * Without this the teardown is a no-op during startup — there is nothing to
   * stop yet — and the camera that finishes opening afterwards runs for ever.
   * React invokes effects twice in development, so that is not a rare race: it
   * is what happens every time this screen mounts, leaving **two** scanners
   * decoding the same bottle through two independent BR-72 cooldowns and
   * counting it twice. Reported by the user against a real bottle.
   */
  let stopped = false;

  return {
    name: "BarcodeDetector",

    isSupported: () => nativeDetector() !== null,

    async start(video, onScan) {
      const Detector = nativeDetector();
      if (!Detector) throw new Error("BarcodeDetector is not available.");

      stopped = false;

      // No `formats` option: unfiltered means every symbology this browser
      // knows, which is what BR-69's QR labels need alongside the retail codes.
      const detector = new Detector();

      const opened = await navigator.mediaDevices.getUserMedia(CAMERA);
      if (stopped) {
        // Torn down while the camera was opening. Release it rather than
        // leaving the light on and a decoder running behind a closed screen.
        opened.getTracks().forEach((track) => track.stop());
        return;
      }
      stream = opened;
      video.srcObject = stream;
      // iOS refuses to play an unmuted inline video without a gesture, and a
      // paused viewfinder decodes nothing.
      video.muted = true;
      video.playsInline = true;
      await video.play();
      if (stopped) {
        stream.getTracks().forEach((track) => track.stop());
        stream = null;
        return;
      }

      running = true;
      gate.reset();

      const tick = async () => {
        if (!running) return;
        try {
          const found = await detector.detect(video);
          for (const result of found) {
            const value = result.rawValue?.trim();
            // BR-72 lives here, not in the screen: every implementation of this
            // interface gets it, including the native one that replaces these.
            if (value && gate.accepts(value, performance.now())) onScan(value);
          }
        } catch {
          // A dropped frame is not an error worth surfacing; the next one is
          // 33 ms away. Throwing here would tear down a working camera.
        }
        if (running) requestAnimationFrame(() => void tick());
      };

      void tick();
    },

    stop() {
      stopped = true;
      running = false;
      stream?.getTracks().forEach((track) => track.stop());
      stream = null;
      gate.reset();
    },
  };
}

/**
 * The fallback, and not a theoretical one.
 *
 * `BarcodeDetector` is absent from desktop Chrome on Windows and from Firefox
 * and Safari entirely, so without this the collection screen cannot be opened
 * on the machine it is being reviewed on — and doc 02 §9.2 names ZXing as the
 * second implementation for exactly this reason. It reads every format it
 * knows, QR and Code128 included.
 */
export function createZxingScanner(): ScannerProvider {
  const gate = createScanGate();
  let controls: { stop: () => void } | null = null;
  /** See `createBarcodeDetectorScanner` — the same race, and it bit here. */
  let stopped = false;

  return {
    name: "ZXing",

    isSupported: () =>
      typeof navigator !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia),

    async start(video, onScan) {
      const reader = new BrowserMultiFormatReader(scanHints(), {
        delayBetweenScanAttempts: SCAN_INTERVAL_MS,
        delayBetweenScanSuccess: SCAN_INTERVAL_MS,
      });
      gate.reset();
      stopped = false;

      // `undefined` device id lets the browser choose, which is the rear camera
      // on a phone and the only camera on a laptop.
      const opened = await reader.decodeFromVideoDevice(undefined, video, (result) => {
        // Refuse to deliver anything after teardown. `decodeFromVideoDevice`
        // resolves only once the camera is running, so without this an instance
        // stopped mid-startup goes on calling back into a screen that has
        // already moved on.
        if (stopped) return;
        const value = result?.getText().trim();
        if (value && gate.accepts(value, performance.now())) onScan(value);
      });

      if (stopped) {
        opened.stop();
        return;
      }
      controls = opened;
    },

    stop() {
      stopped = true;
      controls?.stop();
      controls = null;
      gate.reset();
    },
  };
}

/**
 * Whichever works here. Doc 02 §3.5: the screen never knows which.
 */
export function createScanner(): ScannerProvider {
  const native = createBarcodeDetectorScanner();
  return native.isSupported() ? native : createZxingScanner();
}
