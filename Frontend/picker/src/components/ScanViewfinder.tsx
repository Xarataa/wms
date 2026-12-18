"use client";

/**
 * A live camera that reports barcodes. Doc 02 §3.5, doc 05 §2.7, §2.8.
 *
 * Extracted because two screens need it — collecting a position and taking a
 * return — and the camera's lifecycle is the part of this app that has produced
 * the most bugs. Every one of them was about *when* the camera starts and
 * stops, so there should be exactly one copy of that reasoning.
 *
 * **`onBarcode` must be stable.** It is a dependency of the effect that owns the
 * camera, and a callback rebuilt on every render restarts the camera on every
 * render — which is not a subtle slowdown but an endless loop, and it made a
 * scanned barcode impossible to scan a second time. Callers keep it behind a
 * ref.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Button } from "@wms/shared/ui";
import { useEffect, useRef, useState } from "react";

import { createScanner } from "@/lib/scanner/providers";
import type { ScannerProvider } from "@/lib/scanner/types";

export function ScanViewfinder({ onBarcode }: { onBarcode: (barcode: string) => void }) {
  const t = useT();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [camera, setCamera] = useState<{ ready: boolean; problem: string | null }>({
    ready: false,
    problem: null,
  });

  /**
   * One camera at a time, strictly in order.
   *
   * The `<video>` element is a single shared resource and two scanners cannot
   * own it at once — the second's picture is whatever the first left behind, and
   * the first's teardown clears the element out from under it. React starts
   * effects twice in development, so both halves of that have been seen for
   * real: first as a bottle counted twice by two live cameras, then, once the
   * teardown was fixed, as a camera that never appeared at all.
   *
   * React does not wait for a cleanup before running the next effect, so the
   * ordering has to be built. Every start and stop is queued onto this chain,
   * making the sequence start → stop → start rather than two overlapping
   * starts. It costs a flicker in development and nothing in production.
   */
  const session = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    let cancelled = false;
    let scanner: ScannerProvider | null = null;

    const begin = async () => {
      if (cancelled) return;

      const video = videoRef.current;
      if (!video) return;

      const next = createScanner();
      if (!next.isSupported()) {
        // Always a microtask by the time it runs, so never a synchronous set
        // inside the effect body.
        setCamera({ ready: false, problem: t("scan.noCamera") });
        return;
      }

      try {
        await next.start(video, onBarcode);
        // Recorded before the cancelled check, so a teardown queued behind this
        // one still has something to stop.
        scanner = next;
        if (cancelled) return;
        setCamera({ ready: true, problem: null });
      } catch {
        if (cancelled) return;
        // Browsers only hand a camera to a secure origin, so testing over a
        // plain `http://192.168.x.x` looks exactly like a broken scanner and is
        // not one. Worth saying out loud rather than making somebody debug it.
        setCamera({
          ready: false,
          problem: window.isSecureContext
            ? t("scan.cameraBlocked")
            : t("scan.cameraNeedsHttps"),
        });
      }
    };

    // `then(begin, begin)` rather than `then(begin)`: a rejected link must not
    // stall the chain, or one failed start would leave the camera unable to
    // open again for the life of the screen.
    const started = (session.current = session.current.then(begin, begin));

    return () => {
      cancelled = true;
      const teardown = () => {
        scanner?.stop();
        scanner = null;
      };
      session.current = started.then(teardown, teardown);
    };
  }, [onBarcode, t, attempt]);

  const starting = !camera.ready && camera.problem === null;

  return (
    <div className="relative aspect-[4/3] w-full shrink-0 bg-neutral-900">
      <video
        ref={videoRef}
        className="h-full w-full object-cover"
        playsInline
        muted
        aria-label={t("scan.tab")}
      />
      {starting ? (
        <p className="absolute inset-0 flex items-center justify-center text-body-lg text-white">
          {t("scan.opening")}
        </p>
      ) : null}
      {camera.problem ? (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 px-6 text-center">
          <p className="text-body-lg text-white">{camera.problem}</p>
          <Button variant="secondary" onClick={() => setAttempt((n) => n + 1)}>
            {t("scan.retryCamera")}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
