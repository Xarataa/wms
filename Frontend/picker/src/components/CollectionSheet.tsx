"use client";

/**
 * Collecting one position. Doc 05 §2.7.
 *
 * Three tabs, and the second and third are not an afterthought: **scanning,
 * "I cannot find it", and "there is not enough".** Between them they are every
 * outcome a picker at a shelf can have, and each of the last two ends the
 * position and frees them (BR-15, BR-18).
 *
 * **There is no quantity field on the scanning tab, and never will be** (BR-03).
 * Not a disabled one — none exists. The only thing that raises a count is a
 * scan. The number on the third tab is a different thing entirely: it is how
 * many are *on the shelf*, reported to a manager and to 1C, and it never
 * becomes `qtyPicked`.
 *
 * Closing this does **not** release the position. The picker keeps holding it
 * (BR-02) and the lock banner stays up — leaving the screen to fetch a trolley
 * is not abandoning the job.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  connectionSnapshot,
  NetworkError,
  recordScan,
  reportInsufficient,
  reportNotFound,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { HeldPosition } from "@/lib/session";
import { Button, Icon, Stepper } from "@wms/shared/ui";
import { useCallback, useEffect, useRef, useState } from "react";

import { ScanFeedback, type FeedbackTone } from "@/components/ScanFeedback";
import { ScanViewfinder } from "@/components/ScanViewfinder";
import { nextScanAttempt, shouldSendScan, type ScanAttempt } from "@/lib/scanAttempt";
import { ME_QUERY_KEY } from "@/lib/session";

/** Doc 05 §2.2: the flash lasts at least 400 ms. */
const FLASH_MS = 700;
/** Doc 05 §2.7: on completion, green, then the sheet closes itself. */
const COMPLETE_MS = 1500;

type Tab = "scan" | "notFound" | "insufficient";

interface Feedback {
  readonly tone: FeedbackTone;
  readonly title: string;
  readonly detail?: string;
}

export function CollectionSheet({
  held,
  onFinishing,
  onClose,
}: {
  held: HeldPosition;
  /**
   * Announces that this sheet is closing itself, having finished the job.
   *
   * Without it the sheet is destroyed by its own success. Completing a position
   * or reporting a discrepancy releases the picker, so `me.heldPosition` goes
   * null on the very next read — and the parent, which renders this only while
   * a position is held, unmounted it mid-flash. The green "12 / 12" and BR-75's
   * "put 4 units back on the shelf" both vanished before anybody could read
   * them, which makes the re-shelving instruction useless exactly when it
   * matters. Found by driving it.
   *
   * The parent still closes the sheet the moment a position is taken away
   * *without* this being called — that is a manager's force-release (BR-06),
   * and the picker must not go on scanning into it.
   */
  onFinishing: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<Tab>("scan");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  /**
   * The last scan's own answer, kept so the big number moves the instant the
   * server accepts one.
   *
   * This is **not** an optimistic count — doc 05 §5 rules those out, and rightly:
   * "when in doubt the UI shows the server's count". This *is* the server's
   * count, taken from the scan response, which is strictly newer than the `/me`
   * poll that preceded it. Without it the counter waits for the next poll and a
   * picker scans the same bottle again because nothing appeared to happen.
   */
  const [lastScan, setLastScan] = useState<{
    multiplier: number;
    qtyPicked: number;
  } | null>(null);

  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /**
   * Scans are sent one at a time.
   *
   * The camera can decode a second box while the first request is still in
   * flight, and two overlapping scans on one position is exactly the race BR-40
   * exists to catch.
   *
   * **The second read is dropped, not held.** The comment here used to say it
   * was held for a few hundred milliseconds, which was never true and was the
   * more comfortable of the two readings. Holding it would mean remembering a
   * barcode, and remembering a barcode is what makes a gate stateful — the
   * exact thing the paragraph below explains cost three bugs. So the read is
   * discarded, and the honest cost is that a picker who presents two boxes in
   * under a second has one of them ignored.
   *
   * What keeps that from being *silent* is the spinner on the count while a
   * scan is in flight: the screen is visibly busy, so a read that produces no
   * flash reads as "too fast" rather than as nothing having happened. BR-72's
   * gate already stops the same box counting twice, so the dropped read is
   * nearly always the *second product* of a pair in view — which the picker
   * presents again.
   *
   * **This is the only guard on this side, deliberately.** BR-72's cooldown
   * belongs in `ScannerProvider` (doc 02 §9.2) and a second copy of it here was
   * a mistake that produced three separate bugs before it came out: two
   * *stateful* gates in series can never agree. The scanner's gate would accept
   * a read and start its own timer, this one would then refuse it, and nothing
   * was counted — while both clocks had moved on, out of phase with each other.
   * A picker presenting the same bottle found it counted sometimes and ignored
   * sometimes, with no way to tell which.
   *
   * A stateless guard composes safely with a stateful one. This holds no clock
   * and remembers no barcode; it only refuses to have two requests in the air
   * at once. What actually protects the count is the server: `clientUuid` makes
   * a retry idempotent, and BR-40 refuses anything above the required quantity.
   */
  const busy = useRef(false);
  /**
   * The id of the scan that is in the air, or whose response was lost.
   *
   * Minted once per physical presentation and reused on a `NetworkError` of
   * the same barcode (doc 02 §9.1). Cleared only when the server has given a
   * definite answer — accepted or refused — so a retry cannot count twice.
   */
  const inFlight = useRef<ScanAttempt | null>(null);
  /**
   * The position is finished. The sheet is closing itself, and another scan
   * in that window is an OVER_QUANTITY on top of the green flash.
   */
  const locked = useRef(false);
  const [finished, setFinished] = useState(false);

  const lockSheet = useCallback(() => {
    locked.current = true;
    setFinished(true);
  }, []);

  /**
   * Re-read everything a scan or a report just changed.
   *
   * `/me` alone is not enough, and driving this caught it: reporting a shortage
   * released the picker and voided the scans correctly, and the order screen
   * *underneath* went on showing the position as held — with a lock icon and
   * the picker's own name on it, which reads as a colleague having taken it.
   * The sheet closes onto that screen, so it has to be right before the sheet
   * goes away.
   *
   * `["order"]` and `["orders"]` are key prefixes, so this covers the order
   * being looked at and the list behind it without either needing to be named.
   */
  const refresh = useCallback(
    () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ["order"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]),
    [queryClient],
  );

  const flash = useCallback((next: Feedback, ms: number = FLASH_MS) => {
    setFeedback(next);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFeedback(null), ms);
  }, []);

  const scan = useMutation({
    mutationFn: ({ barcode, clientUuid }: { barcode: string; clientUuid: string }) =>
      recordScan(held.positionId, barcode, clientUuid),
    onSuccess: (result) => {
      setLastScan({ multiplier: result.multiplier, qtyPicked: result.qtyPicked });
      // Deliberately not awaited. The flash and the count are the feedback a
      // picker is waiting for with a bottle in their hand, and putting three
      // cache invalidations in front of them makes every scan feel like a
      // network round trip — which is exactly how a scanner gets described as
      // slow. The refetches land a moment later and agree.
      void refresh();

      inFlight.current = null;

      if (result.positionStatus === "completed") {
        // Doc 05 §2.7: green, the full count, and the sheet closes itself.
        // Leave `busy` set: `onSettled` must not reopen the camera for 1.5 s.
        lockSheet();
        onFinishing();
        flash(
          { tone: "done", title: t("scan.complete"), detail: `${result.qtyPicked} / ${result.qtyRequired}` },
          COMPLETE_MS,
        );
        setTimeout(onClose, COMPLETE_MS);
        return;
      }

      flash({
        tone: "accepted",
        title: t("scan.accepted"),
        // BR-39: the picker sees the multiplier that was applied, so a
        // twelve-pack counting as twelve is visible rather than surprising.
        detail: `×${result.multiplier}`,
      });
    },
    onError: (error: unknown) => {
      // A definite refusal is a new physical scan next time. A lost response
      // is the same scan: keep the id so the retry cannot count twice.
      if (!(error instanceof NetworkError)) {
        inFlight.current = null;
      }
      // Doc 05 §2.7: the camera keeps running through a refusal. The picker
      // scans the right thing next; they do not have to dismiss anything.
      flash({
        tone: "rejected",
        title:
          error instanceof ApiError ? error.text(language) : t("network.failed"),
        // BR-40's excess, and the holder's name on a lost race, both arrive
        // inside the server's message — it knows things this screen does not.
      });
    },
    onSettled: () => {
      if (!locked.current) busy.current = false;
    },
  });

  /**
   * The mutation, reachable without being a dependency.
   *
   * `useMutation` returns a new object on every render, so a callback that
   * closed over it directly changed identity on every render too — and that
   * callback is a dependency of the camera effect, which sets state on success,
   * which renders. **The camera restarted in an endless loop**, which the user
   * saw as a barcode that scanned once and then never again.
   */
  const scanRef = useRef(scan);
  const tRef = useRef(t);
  const flashRef = useRef(flash);
  // Updated after every render rather than during one. No dependency array, and
  // nothing here sets state, so this cannot become a loop of its own.
  useEffect(() => {
    scanRef.current = scan;
    tRef.current = t;
    flashRef.current = flash;
  });

  /**
   * Stable for the life of the screen, and it has to be: this is what the
   * camera effect depends on, and the camera must start once rather than on
   * every render.
   */
  const onBarcode = useCallback((barcode: string) => {
    const online =
      connectionSnapshot().online &&
      (typeof navigator === "undefined" || navigator.onLine !== false);
    if (!shouldSendScan({ busy: busy.current, locked: locked.current, online })) {
      if (!online && !busy.current && !locked.current) {
        flashRef.current({ tone: "rejected", title: tRef.current("network.failed") });
      }
      return;
    }
    const attempt = nextScanAttempt(inFlight.current, barcode);
    inFlight.current = attempt;
    busy.current = true;
    scanRef.current.mutate(attempt);
  }, []);

  useEffect(
    () => () => {
      if (flashTimer.current) clearTimeout(flashTimer.current);
    },
    [],
  );

  // Both numbers come from the server; the scan response is simply the fresher
  // of the two. A position's count only ever falls when it is being voided by a
  // discrepancy (BR-75), and that closes this sheet.
  const done = Math.max(held.qtyPicked, lastScan?.qtyPicked ?? 0);
  const total = held.qtyRequired;
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;

  return (
    // Phone-first, and held to a phone's width on a desktop. Without the limit
    // the viewfinder stretches across a 1800 px laptop at 4:3 and pushes the
    // count — the largest and most important thing on the screen — below the
    // fold. Costs nothing on the device this is actually for.
    <div className="fixed inset-0 z-40 flex flex-col items-center bg-white">
      <div className="flex w-full max-w-lg flex-1 flex-col overflow-hidden">
      <header className="flex items-start gap-3 border-b border-neutral-200 px-4 py-3">
        <div className="min-w-0 flex-1">
          {/* Doc 05 §2.2 names this one: the item name is what a picker matches
              against a shelf, and it is the string they are looking for rather
              than reading. The serif is here for that, and nowhere near the
              count below or the scan flash — BR-84 calibrated those. */}
          <p className="truncate font-display text-title font-semibold">{held.itemName}</p>
          {/* BR-90: the brand is on the box the picker is about to scan, and
              the article alone does not say which manufacturer. */}
          <p className="text-label text-neutral-500 tabular-nums">
            {held.brand ? `${held.brand} · ` : ""}
            {held.article} · {held.orderNumber}
          </p>
        </div>
        {/* Closing keeps the position: BR-02 still holds and the lock banner
            stays up. Leaving to fetch a trolley is not giving up the job. */}
        <button
          type="button"
          onClick={onClose}
          aria-label={t("common.close")}
          /* `--control-h`, which is 56 px in this application, rather than the
             `min-h-14` that happened to equal it. `close` rather than the `✕`
             character: a bare cross is dismissal and `blocked` is a refused
             scan, and this sheet had one glyph doing both. */
          className={[
            "-mt-1 -mr-2 flex items-center justify-center text-neutral-500",
            "min-h-[var(--control-h)] min-w-[var(--control-h)]",
          ].join(" ")}
        >
          <Icon name="close" size="standalone" />
        </button>
      </header>

      <nav className="flex border-b border-neutral-200" role="tablist">
        {(
          [
            ["scan", t("scan.tab")],
            ["notFound", t("scan.notFound")],
            ["insufficient", t("scan.insufficient")],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={tab === value}
            onClick={() => setTab(value)}
            className={[
              // Not a `SegmentedControl`: these are genuine tabs over three
              // panels, with `role="tab"` and an underline that belongs to the
              // panel below it, where that control is a group of buttons
              // choosing one value. The height comes from the density either
              // way.
              // `min-w-0` and `break-words` for the same reason the bottom
              // navigation needs them: three `flex-1` tabs that cannot shrink
              // below their longest word. These fit today at **exactly** zero
              // slack — 3 × 125 px in a 375 px viewport — so the next Georgian
              // string a translator lengthens takes the scan screen off the
              // side of the phone. This is the screen that can least afford it.
              "min-h-[var(--control-h)] min-w-0 flex-1 px-2 text-center text-label leading-tight font-medium break-words",
              tab === value
                ? "border-b-2 border-red-600 text-neutral-900"
                : "border-b-2 border-transparent text-neutral-600",
            ].join(" ")}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "scan" ? (
        <ScanTab
          onBarcode={onBarcode}
          done={done}
          total={total}
          percent={percent}
          lastScan={lastScan}
          sending={scan.isPending}
        />
      ) : (
        <DiscrepancyTab
          key={tab}
          kind={tab}
          held={held}
          // The freshest server count, not `held.qtyPicked`.
          //
          // BR-75's warning is driven by this, and driving the screen caught
          // the gap: `held` comes from the polled `/me`, so a picker who scans
          // four bottles and switches straight to the shortage tab could arrive
          // before the poll and be shown no warning at all — then void four
          // units with no instruction to put them back on the shelf. Which is
          // the exact situation the rule exists for.
          qtyPicked={done}
          blocked={scan.isPending || finished}
          onDone={(message) => {
            // Confirmation first, refresh behind it — for the same reason as a
            // scan. BR-75's "put 4 units back on the shelf" is an instruction
            // the picker acts on immediately.
            lockSheet();
            onFinishing();
            flash({ tone: "done", title: t("scan.report"), detail: message }, COMPLETE_MS);
            setTimeout(onClose, COMPLETE_MS);
            void refresh();
          }}
        />
      )}

      </div>

      {feedback ? (
        <ScanFeedback tone={feedback.tone} title={feedback.title} detail={feedback.detail} />
      ) : null}
    </div>
  );
}

/**
 * The viewfinder and the count. Doc 05 §2.7.
 *
 * The camera itself lives in `ScanViewfinder`, which is shared with the returns
 * screen — its lifecycle is where every scanner bug in this app has been, so
 * there is one copy of that reasoning rather than two.
 */
function ScanTab({
  onBarcode,
  done,
  total,
  percent,
  lastScan,
  sending,
}: {
  onBarcode: (barcode: string) => void;
  done: number;
  total: number;
  percent: number;
  lastScan: { multiplier: number } | null;
  /** A scan is in the air, so any read arriving now is dropped — see `busy`. */
  sending: boolean;
}) {
  const t = useT();

  return (
    <div className="flex flex-1 flex-col overflow-y-auto">
      <ScanViewfinder onBarcode={onBarcode} />

      <div className="flex flex-col items-center gap-3 px-4 py-5">
        {/* Doc 05 §2.7: the quantity is the largest thing on the screen. It is
            what a picker checks between one bottle and the next. */}
        <p className="text-count font-bold tabular-nums">
          {done} <span className="text-neutral-500">/</span> {total}
        </p>

        {/* One scan is sent at a time, so a read arriving while this is up is
            discarded. Showing it is the difference between "too fast, present
            it again" and "the scanner did nothing". Hidden, not merely
            transparent, while idle — opacity-0 is still read by a screen
            reader as a sending state that never ends. The reserved height
            keeps the count from jumping. */}
        <p
          aria-live="polite"
          aria-hidden={!sending}
          className="text-label text-neutral-500"
        >
          {sending ? t("scan.sending") : "\u00a0"}
        </p>

        <div
          className="h-3 w-full overflow-hidden rounded-full bg-neutral-200"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className="h-full rounded-full bg-neutral-900 transition-[width] duration-300"
            style={{ width: `${percent}%` }}
          />
        </div>

        {/* BR-39: which multiplier was applied. A twelve-pack that counts as
            twelve is only reassuring if the picker can see that it did. */}
        <p className="flex min-h-6 items-center gap-1.5 text-body-lg text-neutral-600">
          {lastScan ? (
            <>
              <span>
                {t("scan.lastScan")}:{" "}
                <span className="font-semibold text-neutral-900">
                  {lastScan.multiplier > 1
                    ? `${t("scan.pack")} ×${lastScan.multiplier}`
                    : `×${lastScan.multiplier}`}
                </span>
              </span>
              <span aria-hidden className="text-done-700">
                <Icon name="done" />
              </span>
            </>
          ) : null}
        </p>
      </div>
    </div>
  );
}

function DiscrepancyTab({
  kind,
  held,
  qtyPicked,
  blocked,
  onDone,
}: {
  kind: "notFound" | "insufficient";
  held: HeldPosition;
  /** Units already scanned, from the freshest answer the server has given. */
  qtyPicked: number;
  /** A scan is in flight, or the sheet is already closing. */
  blocked: boolean;
  onDone: (message: string) => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const [qtyFound, setQtyFound] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);

  /** The largest number that is still a shortage (BR-18, doc 01 Flow 5). */
  const mostThatIsShort = Math.max(0, held.qtyRequired - 1);

  const report = useMutation({
    mutationFn: () =>
      kind === "notFound"
        ? reportNotFound(held.positionId)
        : reportInsufficient(held.positionId, qtyFound),
    onSuccess: (result) => {
      // The server also sends a `message`, but only in Georgian — it is built
      // for a notification rather than for this screen. `scansVoided` is the
      // number, and the sentence is assembled here so it reads in whichever
      // language the picker chose.
      onDone(
        result.scansVoided > 0
          ? t("discrepancy.returnToShelf", { count: result.scansVoided })
          : "",
      );
    },
    onError: (error: unknown) =>
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed")),
  });

  return (
    <div className="flex flex-1 flex-col overflow-y-auto p-4">
      <p className="text-title">
        {kind === "notFound" ? t("scan.notFoundExplain") : t("scan.insufficientExplain")}
      </p>

      {kind === "insufficient" ? (
        <div className="mt-6">
          <p className="text-body-lg font-medium">{t("discrepancy.qtyFound")}</p>
          {/* **Not a picked quantity.** BR-03 is untouched: this number is how
              many are on the shelf, it goes to a manager and to 1C, and it
              never becomes `qtyPicked`. The scans are voided rather than topped
              up to it. */}
          {/* BR-18: a shortage is *fewer* than the order needs, so the most
              this can be is one below it. `max` alone did not do that — a
              browser applies it to the stepper arrows and to form validation,
              not to a typed digit, and the `+` button had no cap at all. The
              server refuses anything above this either way; what the clamp
              buys is that a picker cannot reach a number the app will then
              reject, having already committed to reporting.

              Both clamps live in `Stepper` now, which is where the third copy
              of this control had neither of them. */}
          <div className="mt-3">
            <Stepper
              value={qtyFound}
              onChange={setQtyFound}
              label={t("discrepancy.qtyFound")}
              min={0}
              max={mostThatIsShort}
            />
          </div>
          <p className="mt-2 text-label text-neutral-500">
            {t("common.of")} {held.qtyRequired} {t("common.units", { count: held.qtyRequired })}
          </p>

          {/*
            **Zero is not a shortage, it is a not-found** (BR-15 against BR-18).

            The cap above stops a picker reporting more than the order needs.
            The floor was still open: the stepper starts at zero and the report
            button did not care, so two taps — the tab, then Report — filed
            "found 0 of 3" as a shortage. That lands in the manager's
            *insufficient* queue reading "Required 3 · Found 0", when the thing
            that actually happened belongs in the other one.

            Said rather than prevented. Clamping the minimum to one would stop
            the wrong report and teach nothing, and a picker who found nothing
            would be left pressing a `−` that refuses. This names the tab they
            want, which is two centimetres above their thumb.
          */}
          {qtyFound === 0 ? (
            <p className="mt-3 flex items-start gap-2 rounded-[var(--radius-control)] border border-attention-300 bg-attention-100 px-4 py-3 text-body-lg text-attention-900">
              <span aria-hidden className="mt-0.5">
                <Icon name="warning" />
              </span>
              {t("discrepancy.zeroIsNotFound")}
            </p>
          ) : null}
        </div>
      ) : null}

      {/* BR-75, said **before** submitting rather than after. Confirming voids
          the scans, and those units are already off the shelf — so the picker
          has to be told they are about to become their problem to put back. */}
      {qtyPicked > 0 ? (
        <p className="mt-6 flex items-start gap-2 rounded-[var(--radius-control)] border border-attention-300 bg-attention-100 px-4 py-3 text-body-lg text-attention-900">
          <span aria-hidden className="mt-0.5">
            <Icon name="warning" />
          </span>
          {t("discrepancy.willVoidScans", { count: qtyPicked })}
        </p>
      ) : null}

      {problem ? <p className="mt-4 text-body-lg text-red-700">{problem}</p> : null}

      <div className="flex-1" />

      {/* Doc 05 §2.2: the primary action, 72 px, in the bottom third.

          Disabled on a zero shortage rather than refused afterwards — the same
          rule the manager's mandatory comments follow, and the reason is on
          screen above rather than in a tooltip a phone cannot show. */}
      <Button
        prominent
        busy={report.isPending}
        disabled={blocked || (kind === "insufficient" && qtyFound === 0)}
        onClick={() => report.mutate()}
        fullWidth
      >
        {t("scan.report")}
      </Button>
    </div>
  );
}
