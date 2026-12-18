"use client";

/**
 * A photo of the damage, taken here and now. BR-29, BR-97.
 *
 * **There is no file input in this component, and that absence is the rule.**
 * BR-29 has always required a photo; what it could not require was that the
 * photo be of the thing in front of the picker. This screen used
 * `<input type="file" capture="environment">`, and `capture` is a *hint*: most
 * phones open the camera, some offer the gallery beside it, and a browser is
 * free to ignore it entirely. Anywhere it was ignored, a picker could file a
 * damage report with a photograph of something else — last week's broken
 * bottle, or a bottle that was never broken at all. A manager decides a
 * write-off from that photo, so one nobody can trust makes the register
 * decorative.
 *
 * Removing the input removes the choice. The only way to produce an image here
 * is to point the camera and press the shutter: the bytes are drawn from a live
 * video frame into a canvas and never come from a file at all.
 *
 * **What this does not claim.** It is not proof — somebody determined enough can
 * photograph a screen. It closes the easy door, two taps in a gallery, and
 * leaves a picker having to do something deliberate and physical instead. That
 * is the honest description of every control of this kind.
 *
 * **The camera lifecycle is copied from `ScanViewfinder`, not shared with it.**
 * Four defects in this app came out of camera start and stop ordering (doc 06
 * §5) and that file is where the fix lives; reaching into it to serve a second,
 * simpler need would put both back on one code path. The two are never on
 * screen at once — the steps holding them are exclusive — so what matters is
 * that each releases the camera on the way out, and both do.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Button, Icon } from "@wms/shared/ui";
import { useEffect, useRef, useState } from "react";

import { CAMERA } from "@/lib/scanner/formats";

/** Doc 02 §5.8 resizes on the server; this only avoids sending 4 MB to do it. */
const MAX_EDGE_PX = 1600;
const JPEG_QUALITY = 0.85;

export function PhotoCapture({
  photo,
  onPhoto,
}: {
  /** The frame already taken, or null. Held by the form, not by this. */
  photo: File | null;
  onPhoto: (photo: File | null) => void;
}) {
  const t = useT();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [camera, setCamera] = useState<{ ready: boolean; problem: string | null }>({
    ready: false,
    problem: null,
  });

  /** The still, for as long as it is on screen. */
  const [preview, setPreview] = useState<string | null>(null);

  // Object URLs are a real allocation; a picker photographing a dozen items
  // otherwise leaks a dozen images for the life of the tab.
  useEffect(() => {
    if (!preview) return;
    return () => URL.revokeObjectURL(preview);
  }, [preview]);

  /**
   * One camera at a time, strictly in order — `ScanViewfinder`'s reasoning, and
   * see that file for the four bugs it came from. React does not wait for a
   * cleanup before running the next effect, so the ordering is built rather
   * than assumed: every start and stop is queued onto this chain.
   */
  const session = useRef<Promise<void>>(Promise.resolve());

  // The camera runs only while there is no photo. Once one is taken the still
  // is what fills the frame, and holding the camera open behind it would drain
  // a phone in an aisle for a picture nobody is looking at.
  const wanted = photo === null;

  useEffect(() => {
    let cancelled = false;
    let stream: MediaStream | null = null;

    const begin = async () => {
      if (cancelled || !wanted) return;

      const video = videoRef.current;
      if (!video) return;

      if (!navigator.mediaDevices?.getUserMedia) {
        setCamera({ ready: false, problem: t("scan.noCamera") });
        return;
      }

      try {
        const opened = await navigator.mediaDevices.getUserMedia(CAMERA);
        // Recorded before the cancelled check, so a teardown queued behind this
        // one still has something to stop.
        stream = opened;
        if (cancelled) return;
        video.srcObject = opened;
        video.muted = true;
        video.playsInline = true;
        await video.play();
        if (cancelled) return;
        setCamera({ ready: true, problem: null });
      } catch {
        if (cancelled) return;
        // Browsers hand a camera only to a secure origin, so testing over a
        // plain `http://192.168.x.x` looks exactly like a broken camera and is
        // not one.
        setCamera({
          ready: false,
          problem: window.isSecureContext
            ? t("scan.cameraBlocked")
            : t("scan.cameraNeedsHttps"),
        });
      }
    };

    // `then(begin, begin)`: a rejected link must not stall the chain, or one
    // failed start would leave the camera unable to open again on this screen.
    const started = (session.current = session.current.then(begin, begin));

    return () => {
      cancelled = true;
      const teardown = () => {
        stream?.getTracks().forEach((track) => track.stop());
        stream = null;
      };
      session.current = started.then(teardown, teardown);
    };
  }, [wanted, attempt, t]);

  /**
   * The shutter: one video frame, into a canvas, out as a JPEG.
   *
   * `videoWidth`/`videoHeight` rather than the element's layout size — the
   * preview is cropped to a 4:3 box by CSS, and the frame is whatever the
   * camera actually delivers. Reading the layout size would save a picture of
   * the viewfinder's shape rather than of the camera's.
   */
  const take = async () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return;

    setBusy(true);
    try {
      const scale = Math.min(1, MAX_EDGE_PX / Math.max(video.videoWidth, video.videoHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(video.videoWidth * scale);
      canvas.height = Math.round(video.videoHeight * scale);

      const context = canvas.getContext("2d");
      if (!context) return;
      context.drawImage(video, 0, 0, canvas.width, canvas.height);

      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY),
      );
      if (!blob) {
        setCamera({ ready: false, problem: t("scan.cameraBlocked") });
        return;
      }

      setPreview(URL.createObjectURL(blob));
      // A `File` rather than a `Blob`: Django reads a multipart part with no
      // filename as a text field, and the upload would arrive as nothing.
      onPhoto(new File([blob], "damage.jpg", { type: "image/jpeg" }));
    } finally {
      setBusy(false);
    }
  };

  const retake = () => {
    setPreview(null);
    onPhoto(null);
    // The camera has to be asked for again, and `attempt` is what makes the
    // effect run a second time when `wanted` returns to a value it already had.
    setAttempt((n) => n + 1);
  };

  const starting = !camera.ready && camera.problem === null;

  return (
    <div>
      <div className="relative aspect-[4/3] w-full overflow-hidden rounded-[var(--radius-surface)] bg-neutral-900">
        {preview ? (
          /* A local object URL rather than a served asset, so `next/image` has
             nothing to optimise and its loader cannot fetch it at all. */
          // eslint-disable-next-line @next/next/no-img-element
          <img src={preview} alt={t("returns.photo")} className="h-full w-full object-cover" />
        ) : (
          <video
            ref={videoRef}
            className="h-full w-full object-cover"
            playsInline
            muted
            aria-label={t("returns.photo")}
          />
        )}

        {!preview && starting ? (
          <p className="absolute inset-0 flex items-center justify-center text-body-lg text-white">
            {t("scan.opening")}
          </p>
        ) : null}

        {!preview && camera.problem ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 px-6 text-center">
            <p className="text-body-lg text-white">{camera.problem}</p>
            <Button variant="secondary" onClick={() => setAttempt((n) => n + 1)}>
              {t("scan.retryCamera")}
            </Button>
          </div>
        ) : null}
      </div>

      <div className="mt-2">
        {preview ? (
          <Button variant="secondary" worksOffline onClick={retake} fullWidth>
            {t("returns.retakePhoto")}
          </Button>
        ) : (
          /* `worksOffline`: this writes nothing. The photo is taken on the
             phone, and the send is the button at the foot of the form — the one
             doc 05 §5 greys out when the connection drops. A picker standing
             over broken goods in a dead spot must still be able to photograph
             them. */
          <Button
            prominent
            worksOffline
            busy={busy}
            disabled={!camera.ready}
            onClick={() => void take()}
            fullWidth
          >
            <Icon name="scan" />
            {t("returns.takePhoto")}
          </Button>
        )}
      </div>

      <p className="mt-1 text-label text-neutral-500">
        {photo ? t("returns.photoLive") : t("returns.photoRequired")}
      </p>
    </div>
  );
}
