"use client";

/**
 * Taking goods back. Doc 05 §2.8, BR-25 to BR-30.
 *
 * **The first question is which kind of return this is, and it is asked before
 * anything else on purpose.** Doc 05 §2.8 asks for the shelf-found path to be a
 * separate, visually distinct entry point, and BR-30 is why: a customer return
 * is stock that already left the warehouse's count, so writing it off later
 * tells 1C nothing — while damage found on a shelf was counted as sellable, so
 * writing *that* off **reduces 1C's stock**. Same form, same photo, opposite
 * consequence. Inferring which one a picker meant is not a decision software
 * should be making.
 *
 * BR-25: no original order is needed. Somebody walks in with a bottle, and the
 * warehouse takes it back on what the bottle is rather than on paperwork nobody
 * kept.
 *
 * **And sometimes there is no barcode to read** (BR-94). Accumulators arrive
 * unlabelled, so under the viewfinder there is a way to name the product
 * instead — from the catalogue, never typed free, so the record carries the same
 * product a scan would have written. Everything after that point is identical,
 * which is why it sets the same state the scan does and joins the same steps.
 */

import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ApiError,
  identifyReturn,
  NetworkError,
  recordFlawed,
  recordGoodReturn,
  searchReturnProducts,
} from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import type { IdentifyResponse } from "@wms/shared/types";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  Icon,
  Stepper,
  inputSurface,
  skeletonBar,
} from "@wms/shared/ui";
import { useCallback, useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { PhotoCapture } from "@/components/PhotoCapture";
import { ScanViewfinder } from "@/components/ScanViewfinder";

/**
 * How much has to be typed before the catalogue is asked (BR-94).
 *
 * One letter matches most of a few thousand products, so answering it costs a
 * request per keystroke and returns a list nobody can use.
 */
const MIN_QUERY = 2;

/** Which of BR-30's two worlds this return belongs to. */
type Kind = "customerReturn" | "shelfFound";
type Step = "kind" | "scan" | "name" | "product" | "good" | "flawed" | "done";

function ReturnsScreen() {
  const t = useT();
  const { language } = useLanguage();

  const [kind, setKind] = useState<Kind | null>(null);
  const [step, setStep] = useState<Step>("kind");
  const [product, setProduct] = useState<IdentifyResponse | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  /**
   * The identify request, reachable without being a dependency of the camera.
   *
   * Same reasoning as the collection screen: `useMutation` returns a new object
   * every render, and a camera callback rebuilt every render restarts the
   * camera every render.
   */
  /**
   * What happens once the product is settled, whichever way it was settled.
   *
   * Written once because the two ways in — a scan and a name (BR-94) — differ
   * only in how they arrive at a product, and a second copy of this is where the
   * name path would quietly stop asking the good-or-flawed question.
   */
  const chosen = useCallback(
    (found: IdentifyResponse) => {
      setProduct(found);
      // BR-30 again: a shelf-found item is damaged by definition — that is what
      // it is being reported for — so there is no good-or-flawed question to
      // ask. A customer return could be either.
      setStep(kind === "shelfFound" ? "flawed" : "product");
    },
    [kind],
  );

  const identify = useMutation({
    mutationFn: identifyReturn,
    onSuccess: chosen,
    onError: (error: unknown) =>
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed")),
  });

  const identifyRef = useRef(identify);
  useEffect(() => {
    identifyRef.current = identify;
  });

  const scanning = useRef(false);
  useEffect(() => {
    // Reset the guard whenever the screen leaves the viewfinder, so a scan that
    // was in flight cannot leave it stuck for the next product.
    if (step !== "scan") scanning.current = false;
  }, [step]);

  /** Stable, because the camera effect depends on it. */
  const onBarcode = useCallback((barcode: string) => {
    if (scanning.current) return;
    scanning.current = true;
    setProblem(null);
    identifyRef.current.mutate(barcode, {
      // Unlike a picking scan, an unreadable code here is not a rule violation —
      // it is a product the catalogue does not know. Let them try another.
      onSettled: () => {
        scanning.current = false;
      },
    });
  }, []);

  const restart = () => {
    setProduct(null);
    setProblem(null);
    setConfirmation(null);
    setStep("kind");
    setKind(null);
  };

  if (step === "done") {
    return (
      <div className="mx-auto flex min-h-[70vh] max-w-lg flex-col p-4">
        <div className="flex flex-1 flex-col items-center justify-center gap-4 text-center">
          <span aria-hidden className="text-done-600">
            <Icon name="done" size="feedback" />
          </span>
          <p className="text-display font-semibold">{t("returns.recorded")}</p>
          {confirmation ? <p className="text-title text-neutral-700">{confirmation}</p> : null}
        </div>
        <Button prominent onClick={restart} fullWidth>
          {t("returns.another")}
        </Button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-lg p-4">
      <h1 className="font-display text-display font-semibold">{t("returns.title")}</h1>

      {step === "kind" ? (
        <div className="mt-6 flex flex-col gap-4">
          <p className="text-body-lg text-neutral-600">{t("returns.whatKind")}</p>

          <button
            type="button"
            onClick={() => {
              setKind("customerReturn");
              setStep("scan");
            }}
            /* No `min-h-24`. A title and a hint inside `p-4` already stand
               well clear of doc 05 §2.2's 56 px floor, so the number was a
               height nobody had chosen holding a shape that was already right —
               and it is the kind of line that survives a font change it should
               not have survived. */
            className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white p-4 text-left"
          >
            <span className="text-body-lg font-semibold">{t("returns.customerReturn")}</span>
            <span className="mt-1 block text-body text-neutral-600">
              {t("returns.customerReturnHint")}
            </span>
          </button>

          {/* Doc 05 §2.8 asks for this to be visually distinct, and BR-30 is the
              reason: this is the path that will reduce 1C's stock when a manager
              writes the item off. The warning is on the button, not buried a
              screen later. */}
          <button
            type="button"
            onClick={() => {
              setKind("shelfFound");
              setStep("scan");
            }}
            /* the client's amber, and a two-pixel border rather than a ring, because
               doc 05 §2.8 asks for this path to be visually distinct and doc 08
               §2 says a surface is held by a hairline and never a shadow. The
               weight is the distinction. */
            className="rounded-[var(--radius-surface)] border-2 border-attention-500 bg-attention-50 p-4 text-left"
          >
            <span className="text-body-lg font-semibold">{t("returns.shelfFound")}</span>
            <span className="mt-1 block text-body text-neutral-700">
              {t("returns.shelfFoundHint")}
            </span>
            <span className="mt-2 flex items-center gap-1.5 text-body font-medium text-attention-900">
              <Icon name="warning" />
              {t("returns.shelfFoundWarning")}
            </span>
          </button>
        </div>
      ) : null}

      {step === "scan" ? (
        <div className="mt-4 flex flex-col gap-4">
          <p className="text-body-lg text-neutral-600">{t("returns.scanToIdentify")}</p>
          <div className="overflow-hidden rounded-[var(--radius-surface)]">
            <ScanViewfinder onBarcode={onBarcode} />
          </div>
          {problem ? (
            <p className="rounded-[var(--radius-control)] border border-red-300 bg-red-50 px-3 py-3 text-body-lg text-red-700">
              {problem}
            </p>
          ) : null}

          {/* BR-94, and it sits **under the viewfinder** rather than beside the
              two kind buttons a screen earlier. Nobody knows a box has no
              barcode until they have turned it over looking for one, which is
              what they are doing while this screen is open. Offering it before
              the camera would be asking a question they cannot answer yet.

              `worksOffline`, because it writes nothing — it changes which way
              this screen asks what the product is. The write is still the
              button at the foot of the form that follows. */}
          <div>
            <Button variant="secondary" worksOffline onClick={() => setStep("name")} fullWidth>
              <Icon name="search" />
              {t("returns.noBarcode")}
            </Button>
            <p className="mt-2 text-label text-neutral-500">{t("returns.noBarcodeHint")}</p>
          </div>

          <Button variant="secondary" onClick={restart} fullWidth>
            {t("common.back")}
          </Button>
        </div>
      ) : null}

      {step === "name" ? (
        <NameSearch
          onPick={chosen}
          onCancel={() => {
            setProblem(null);
            setStep("scan");
          }}
        />
      ) : null}

      {product && (step === "product" || step === "good" || step === "flawed") ? (
        <div className="mt-4">
          <Card>
            {/* Doc 08 §2's second home for the serif: the name of the thing this
                screen is about. */}
            <p className="font-display text-title font-semibold">{product.itemName}</p>
            {/* BR-90: brand beside the part number. This printed
                `MOBIL~151776` — the identify endpoint was sending the joined
                key in a field named `article`, the same leak doc 06 §1 records
                being fixed on four others. */}
            <p className="mt-1 flex flex-wrap items-center gap-x-2 text-body text-neutral-600">
              {product.brand ? <span className="font-medium">{product.brand}</span> : null}
              <span className="tabular-nums">{product.article}</span>
            </p>
            {kind === "shelfFound" ? (
              <div className="mt-2">
                <Badge tone="warning">{t("returns.shelfFoundBadge")}</Badge>
              </div>
            ) : null}
          </Card>

          {step === "product" ? (
            <GoodOrFlawed
              onGood={() => setStep("good")}
              onFlawed={() => setStep("flawed")}
              onCancel={restart}
            />
          ) : null}

          {step === "good" ? (
            <GoodReturn
              product={product}
              onDone={(message) => {
                setConfirmation(message);
                setStep("done");
              }}
            />
          ) : null}

          {step === "flawed" ? (
            <FlawedReturn
              product={product}
              kind={kind ?? "customerReturn"}
              onDone={() => {
                setConfirmation(null);
                setStep("done");
              }}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/**
 * Naming a product that has no barcode. BR-94.
 *
 * **The list is the record.** A picker never types a name into a return — they
 * pick one the catalogue already holds, so the row a manager reads afterwards
 * says exactly what a scan would have said. A free-typed "accumulator" is a row
 * no report can add up and nobody can trace to a product, which is the whole
 * reason this is a search and not a text box.
 *
 * **Every word narrows it**, so `mobil` offers all of them and `mobil 10` the
 * 10W40s — which is how somebody types, and was not how the catalogue searched
 * until this needed it.
 *
 * Two states here are deliberate rather than incidental:
 *
 * - **Two characters before anything is asked for.** One letter matches most of
 *   the catalogue, and answering it means a request per keystroke returning a
 *   list nobody can use.
 * - **The count beside the page.** Twenty-five rows with no total reads as the
 *   whole answer, and the product somebody wants may be the twenty-sixth.
 */
function NameSearch({
  onPick,
  onCancel,
}: {
  onPick: (product: IdentifyResponse) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");

  /**
   * The typing settles before the network is asked.
   *
   * Without this, a picker typing a nine-letter name fires nine requests over a
   * warehouse connection, and the answers can arrive out of order — the list
   * under their thumb then belongs to a query they have already finished
   * editing. React Query de-duplicates identical keys; it cannot de-duplicate
   * nine different ones.
   */
  useEffect(() => {
    const settle = setTimeout(() => setQuery(typed.trim()), 250);
    return () => clearTimeout(settle);
  }, [typed]);

  const ready = query.length >= MIN_QUERY;

  const results = useQuery({
    queryKey: ["returns", "search", query],
    queryFn: ({ signal }) => searchReturnProducts(query, signal),
    enabled: ready,
    // The previous list stays under the thumb while the next one loads, so a
    // narrowing search does not blink through an empty state on every keystroke
    // — which reads as "nothing found" for a moment and stops people typing.
    placeholderData: (previous) => previous,
  });

  const items = results.data?.items ?? [];
  const total = results.data?.total ?? 0;

  return (
    <div className="mt-4 flex flex-col gap-4">
      <div>
        <p className="text-body-lg text-neutral-600">{t("returns.findByName")}</p>
        <input
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          placeholder={t("returns.namePlaceholder")}
          aria-label={t("returns.findByName")}
          autoFocus
          // A product name is not a sentence and the phone will capitalise and
          // correct it otherwise — the same three attributes the sign-in screen
          // needs for a username, for the same reason.
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          className={`mt-2 min-h-[var(--control-h)] w-full px-3 text-body-lg ${inputSurface}`}
        />
        <p className="mt-2 text-label text-neutral-500">
          {ready ? t("returns.namePickOne") : t("returns.nameMinChars")}
        </p>
      </div>

      {ready && results.isPending ? (
        <div className="flex flex-col gap-3" aria-hidden>
          {[0, 1, 2].map((row) => (
            <div
              key={row}
              className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white p-4"
            >
              <div className={`h-6 w-2/3 ${skeletonBar}`} />
              <div className={`mt-3 h-4 w-1/3 ${skeletonBar}`} />
            </div>
          ))}
        </div>
      ) : null}

      {results.isError ? (
        <p className="rounded-[var(--radius-control)] border border-red-300 bg-red-50 px-3 py-3 text-body-lg text-red-700">
          {results.error instanceof ApiError
            ? results.error.text(language)
            : t("network.failed")}
        </p>
      ) : null}

      {ready && !results.isPending && !results.isError && items.length === 0 ? (
        <EmptyState message={t("returns.nameNoMatch")} />
      ) : null}

      {items.length > 0 ? (
        <div className="flex flex-col gap-3">
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => onPick(item)}
              className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white p-4 text-left"
            >
              {/* The name is what a picker matches against the box in their
                  hand, so it leads — the same shape every other product card in
                  this app has. */}
              <span className="block font-display text-title font-semibold">
                {item.itemName}
              </span>
              {/* BR-90, and it is load-bearing here in a way it is not after a
                  scan: two brands stamp the same part number on different
                  parts, and a barcode decided which. Choosing by name, this
                  line is the only thing that does. */}
              <span className="mt-1 flex flex-wrap items-center gap-x-2 text-body text-neutral-600">
                <span className="font-medium">{item.brand}</span>
                <span className="tabular-nums">{item.article}</span>
              </span>
            </button>
          ))}

          {total > items.length ? (
            <p className="text-label text-neutral-500">
              {t("returns.nameMore", { shown: items.length, total })}
            </p>
          ) : null}
        </div>
      ) : null}

      <Button variant="secondary" onClick={onCancel} fullWidth>
        {t("common.back")}
      </Button>
    </div>
  );
}

/**
 * BR-26 versus BR-27, and the picker decides.
 *
 * Two buttons, both large, and coloured for what they mean rather than for
 * which is expected: good stock goes back on a shelf and sells again, flawed
 * stock never will.
 */
function GoodOrFlawed({
  onGood,
  onFlawed,
  onCancel,
}: {
  onGood: () => void;
  onFlawed: () => void;
  onCancel: () => void;
}) {
  const t = useT();

  return (
    <div className="mt-5 flex flex-col gap-3">
      {/*
        Two `Button`s where there were two hand-built ones at a hard-coded 72 px.
        `prominent` is what 72 px is called now, and it is the picker density
        that decides the number — so this pair cannot be the wrong size on a
        phone, and cannot silently be 72 px on a desk.

        Both are marked, not just coloured (doc 05 §6). Green and red is the
        most common colour-blindness pairing and this is the screen where the
        two outcomes are furthest apart: one bottle goes back on a shelf, the
        other never sells.

        `worksOffline` on both, because neither of them writes: they choose
        which form comes next. The write is the button at the foot of that
        form, and doc 05 §5 is satisfied by greying that one — it is the
        action that actually reaches the server.

        Gating the choice instead cost the picker the flawed path entirely.
        The photo is taken where the damage is, which is why `capture` opens
        the phone's own camera rather than a file browser, and a dead spot in
        the aisles is exactly where somebody is standing when they find a
        broken bottle.
      */}
      <Button variant="done" prominent worksOffline onClick={onGood} fullWidth>
        <Icon name="done" />
        {t("returns.good")}
      </Button>
      <Button variant="danger" prominent worksOffline onClick={onFlawed} fullWidth>
        <Icon name="flawed" />
        {t("returns.flawed")}
      </Button>
      <Button variant="secondary" onClick={onCancel} fullWidth>
        {t("common.cancel")}
      </Button>
    </div>
  );
}

function GoodReturn({
  product,
  onDone,
}: {
  product: IdentifyResponse;
  onDone: (message: string) => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  /**
   * Defaults to the pack size that was scanned (BR-58).
   *
   * Quantities are always in units, never packs, so scanning a twelve-pack's
   * barcode means twelve units are coming back. Starting at 1 would make the
   * common case wrong and rely on the picker noticing.
   */
  const [qty, setQty] = useState(Math.max(1, product.multiplier));
  const [problem, setProblem] = useState<string | null>(null);
  const attempt = useRef<string | null>(null);

  const record = useMutation({
    // `key`, not `article`: brand and article together are the product (BR-90),
    // and the part number alone can name two of them.
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return recordGoodReturn(product.key, qty, attempt.current);
    },
    // BR-26: it goes back on the shelf, and saying so is the point — the record
    // is not the job, putting the bottle back is.
    onSuccess: () => onDone(t("returns.putOnShelf", { count: qty })),
    onError: (error: unknown) => {
      if (!(error instanceof NetworkError)) attempt.current = null;
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed"));
    },
  });

  return (
    <div className="mt-5">
      <p className="text-body-lg font-medium">{t("returns.quantity")}</p>
      {/* No maximum. A customer can bring back more than one delivery held, and
          the warehouse still has to record what is actually on the counter. */}
      <div className="mt-3">
        <Stepper value={qty} onChange={setQty} label={t("returns.quantity")} min={1} />
      </div>
      <p className="mt-2 text-label text-neutral-500">{t("common.units", { count: qty })}</p>

      {problem ? <p className="mt-4 text-body-lg text-red-700">{problem}</p> : null}

      <div className="mt-6">
        <Button prominent busy={record.isPending} onClick={() => record.mutate()} fullWidth>
          {t("common.confirm")}
        </Button>
      </div>
    </div>
  );
}

/**
 * BR-29: a photo **and** a reason, neither optional.
 *
 * The server refuses without either, and the button here refuses too — not
 * because the client is trusted with the rule, but because being told "photo
 * required" after filling in a form is a worse way to learn it than a button
 * that plainly is not ready yet.
 *
 * **BR-97 adds where the photo may come from**: a live frame, never a file. See
 * `PhotoCapture`, which is the whole of that rule — this form only holds the
 * result.
 */
function FlawedReturn({
  product,
  kind,
  onDone,
}: {
  product: IdentifyResponse;
  kind: Kind;
  onDone: () => void;
}) {
  const t = useT();
  const { language } = useLanguage();
  const [photo, setPhoto] = useState<File | null>(null);
  const [reason, setReason] = useState("");
  const [qty, setQty] = useState(1);
  const [problem, setProblem] = useState<string | null>(null);
  const attempt = useRef<string | null>(null);

  const record = useMutation({
    mutationFn: () => {
      attempt.current ??= crypto.randomUUID();
      return recordFlawed(kind, {
        product: product.key,
        qty,
        reason,
        photo: photo as File,
        clientUuid: attempt.current,
      });
    },
    onSuccess: () => onDone(),
    onError: (error: unknown) => {
      if (!(error instanceof NetworkError)) attempt.current = null;
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed"));
    },
  });

  const ready = photo !== null && reason.trim().length > 0;

  return (
    <div className="mt-5 flex flex-col gap-5">
      <div>
        <p className="text-body-lg font-medium">
          {t("returns.photo")} <span className="text-red-700">*</span>
        </p>
        {/* BR-97. **The file input that used to be here is the change.**
            `capture="environment"` was a hint the phone was free to ignore, and
            where it did, a gallery sat one tap away — so a damage report could
            carry a photograph of something else entirely. `PhotoCapture` has no
            file input at all: the bytes come from a live video frame, so the
            only way to produce one is to point the camera at the damage.

            What it costs is that this can no longer be filled in on a machine
            with no camera. That is the rule working, and the app is a phone
            app. */}
        <div className="mt-2">
          <PhotoCapture photo={photo} onPhoto={setPhoto} />
        </div>
      </div>

      <div>
        <p className="text-body-lg font-medium">
          {t("returns.reason")} <span className="text-red-700">*</span>
        </p>
        <textarea
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder={t("returns.reasonPlaceholder")}
          rows={3}
          aria-label={t("returns.reason")}
          className={`mt-2 w-full resize-y px-3 py-2 text-body-lg ${inputSurface}`}
        />
        {reason.trim().length === 0 ? (
          <p className="text-label text-neutral-500">{t("returns.reasonRequired")}</p>
        ) : null}
      </div>

      <div>
        <p className="text-body-lg font-medium">{t("returns.quantity")}</p>
        <div className="mt-2">
          <Stepper value={qty} onChange={setQty} label={t("returns.quantity")} min={1} />
        </div>
      </div>

      {kind === "shelfFound" ? (
        <p className="flex items-start gap-2 rounded-[var(--radius-control)] border border-attention-300 bg-attention-100 px-4 py-3 text-body-lg text-attention-900">
          <span aria-hidden className="mt-0.5">
            <Icon name="warning" />
          </span>
          {t("returns.shelfFoundWarning")}
        </p>
      ) : null}

      {problem ? <p className="text-body-lg text-red-700">{problem}</p> : null}

      <Button
        prominent
        variant="danger"
        busy={record.isPending}
        disabled={!ready}
        onClick={() => record.mutate()}
        fullWidth
      >
        {t("returns.flawed")}
      </Button>
    </div>
  );
}

export default function ReturnsPage() {
  return (
    <AppShell>
      <ReturnsScreen />
    </AppShell>
  );
}
