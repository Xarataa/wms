"use client";

/**
 * The persistent lock banner. Doc 05 §2.4 — "the most important component".
 *
 * Rendered above every screen whenever `me.heldPosition` is non-null (BR-02).
 * A picker holds one position at a time, and while they do, every claim button
 * in the app is inert. **Without this banner BR-02 reads as a broken app**:
 * buttons that do nothing, on a phone, in an aisle, with no explanation. So the
 * banner does not merely announce the state — it says why everything else is
 * refusing, and it offers the one way out.
 *
 * It is driven straight from the polled `/me` and holds no state of its own
 * (doc 05 §4). That is what makes a manager's force-release (BR-06) reach the
 * picker: within three seconds the banner is simply gone. A local copy would
 * leave it on screen, inviting them to carry on scanning into a position that
 * belongs to somebody else now.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Icon } from "@wms/shared/ui";
import Link from "next/link";

import type { HeldPosition } from "@/lib/session";

export function LockBanner({ held }: { held: HeldPosition }) {
  const t = useT();

  return (
    /*
     * Yellow is "mine" throughout this app (doc 05 §2.2), and it is the client's
     * yellow now rather than Tailwind's stock amber.
     *
     * The hue moved; the meaning did not. Doc 08 §2 gives `attention` one job —
     * *a person owes a decision* — and this is the screen where that is most
     * literally true: the picker owes the warehouse either a finished position
     * or a reported problem, and nothing else in the app will work until they
     * give it. The manager's amber, fifteen minutes later, is the same colour
     * asking the same question of somebody else.
     *
     * Sticky rather than fixed so it never covers content the picker has
     * scrolled to, and never scrolls away either.
     */
    <aside
      // Not `role="alert"`: this is present for minutes at a time, and an alert
      // would be re-announced by a screen reader on every poll.
      aria-label={t("lock.title")}
      className="sticky top-0 z-30 border-b-2 border-attention-600 bg-attention-300 px-4 py-3 text-neutral-900"
    >
      <div className="flex items-center gap-2 text-heading font-semibold">
        {/* Doc 05 §6: never colour alone. The mark and the words carry the same
            meaning the yellow does — and it is a drawn mark now, not a `⚠` the
            phone renders in whichever face it happens to own. */}
        <Icon name="warning" />
        <span>{t("lock.title")}</span>
      </div>

      {/* Doc 05 §2.2: the item name is the glanceable thing, at least 20 px —
          which is what `title` is. The serif goes here and in one other place
          in this app (doc 08 §2): the name of the thing the screen is about. */}
      <p className="mt-1 font-display text-title font-semibold">{held.itemName}</p>

      <p className="mt-1 text-body-lg">
        <span className="font-medium">{held.orderNumber}</span>
        <span aria-hidden className="px-2 text-attention-700">
          ·
        </span>
        <span className="tabular-nums">
          {held.qtyPicked} {t("common.of")} {held.qtyRequired}
        </span>
      </p>

      <p className="mt-2 text-body">{t("lock.explanation")}</p>

      {/*
        The way out, and the reason this is a banner rather than a notice.

        Sized from `--control-h-lg` like every other primary action rather than
        from a pixel height typed here, so doc 05 §2.2's 72 px is a property of
        the picker application and not of whoever wrote this line. It *is* the
        primary action of whatever screen the picker is looking at, because
        nothing else will work until it is done.

        A link rather than a `Button` because it navigates. It borrows the
        primary button's ink and the same tokens, so the two cannot drift.
      */}
      <Link
        href={{ pathname: "/orders", query: { id: held.orderId } }}
        className={[
          "mt-3 flex w-full items-center justify-center gap-2",
          "min-h-[var(--control-h-lg)] px-[var(--control-px-lg)]",
          "text-[length:var(--control-text-lg)] leading-[var(--control-leading-lg)]",
          "rounded-[var(--radius-control)] bg-neutral-900 font-semibold text-white",
          "transition-colors hover:bg-black",
        ].join(" ")}
      >
        {t("lock.continue")}
        <Icon name="forward" />
      </Link>
    </aside>
  );
}
