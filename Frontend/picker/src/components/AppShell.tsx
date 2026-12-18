"use client";

/**
 * The frame every signed-in picker screen sits in. Doc 05 §2.2, §2.3, §2.4.
 *
 * It does three things, and the order they happen in is the screen map from
 * doc 05 §2.3:
 *
 * 1. **Gates.** Not signed in goes to `/login`; a password somebody else chose
 *    goes to the change gate (BR-85); not clocked in goes to `/clock-in`
 *    (BR-70). A picker who has not clocked in sees no orders at all, which is
 *    the rule rather than a nicety — their shift is what the day's KPI is
 *    counted against.
 * 2. **Carries the lock banner** above whatever screen is showing (BR-02).
 * 3. **Navigation at the bottom**, because doc 05 §2.2 puts everything a
 *    picker reaches for in the bottom third of the screen. A top tab bar is
 *    unreachable one-handed on a modern phone.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Button, Icon, Spinner, Toaster } from "@wms/shared/ui";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { ChangePasswordGate } from "@/components/ChangePasswordGate";
import { LockBanner } from "@/components/LockBanner";
import { useSession } from "@/lib/session";

/**
 * The five screens doc 05 §2.3 hangs off `/orders`.
 *
 * Each entry carried a `built` flag while the app was unfinished, because a
 * link to a route that does not exist serves a 404 and reads as a broken app
 * rather than an unfinished one. The stock library was the last one, so the
 * flag and the muted state it drove are gone.
 */
const NAV = [
  { href: "/orders", key: "nav.orders", icon: "order" },
  { href: "/returns", key: "nav.returns", icon: "return" },
  { href: "/return-to-shelf", key: "nav.returnToShelf", icon: "shelf" },
  { href: "/stock", key: "nav.stock", icon: "search" },
  { href: "/profile", key: "nav.profile", icon: "picker" },
] as const;

/**
 * Five Georgian labels across a phone's width leaves about 70 px each, and
 * `თაროზე დაბრუნება` does not read at that size — doc 05 §2.2 warns that
 * Georgian runs 15–20% longer than English, and a bottom bar is where that
 * bites hardest. The icon is what makes the bar glanceable; the label stays
 * underneath it, wrapping, because an icon alone is a guess.
 *
 * These were drawn inline here. They are the shared set now, so the bar and
 * the cards above it are finally the same hand.
 */

export function AppShell({ children }: { children: React.ReactNode }) {
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const { me, loading, signedOut, clockedIn, heldPosition, signOut } = useSession();

  const mustChangePassword = Boolean(me?.mustChangePassword);
  /**
   * A manager holding a session for this app. Doc 08 §3.7.
   *
   * The sign-in form has refused managers since it was written — it signs them
   * straight back out and names the desktop app. **That guard is at the form,
   * and the form is not the only way in.** Both applications are served from
   * one origin in production, so a manager already signed in at their desk who
   * opens this app arrives with a live cookie session and never sees the form
   * at all. They landed on the clock-in screen, whose one button fails for an
   * account with no team.
   *
   * Not a redirect, because there is nowhere on a phone to redirect them to.
   * A screen that says which application this is, and offers the way out.
   */
  const wrongApp = Boolean(me) && me?.user.role !== "picker";
  // BR-70. Not while either gate above is up: bouncing somebody between gates
  // would leave them unable to satisfy any of them, and a manager cannot
  // satisfy this one at all.
  const needsShift = Boolean(me) && !mustChangePassword && !wrongApp && !clockedIn;

  useEffect(() => {
    if (signedOut) router.replace("/login");
  }, [signedOut, router]);

  useEffect(() => {
    if (needsShift) router.replace("/clock-in");
  }, [needsShift, router]);

  if (loading) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  // Both of these are a redirect away. Rendering the screen underneath for one
  // frame would show a picker somebody else's data, or an empty list that reads
  // as "there is no work".
  if (signedOut || !me || needsShift) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  // Before the password gate: a manager sent to change a password for an app
  // they should not be in has been given the wrong instruction twice.
  if (wrongApp) return <WrongAppGate onSignOut={signOut} />;

  if (mustChangePassword) return <ChangePasswordGate />;

  return (
    <div className="flex min-h-dvh flex-col">
      {heldPosition ? <LockBanner held={heldPosition} /> : null}

      {/* Bottom padding clears the navigation bar, which is fixed. Without it
          the last row of any list sits permanently underneath it. */}
      <main className="flex-1 pb-24">{children}</main>

      {/* One per application, mounted for the whole signed-in session so the
          live region exists before the first thing it has to say. */}
      <Toaster />

      <nav
        // The whole bar, not the first item in it. A screen reader announcing
        // this landmark as "Orders" would be describing one of its links.
        aria-label={t("nav.label")}
        className="fixed inset-x-0 bottom-0 z-20 border-t border-neutral-300 bg-white"
      >
        <ul className="mx-auto flex max-w-lg">
          {NAV.map((item) => {
            // `trailingSlash: true` in `next.config.ts` — the static export
            // serves `/stock/`, so `pathname` carries a slash the entries here
            // do not. Compared raw, **no tab was ever marked current**: no
            // highlight, and no `aria-current` for a screen reader to announce.
            // It went unnoticed while the active colour was a quiet blue.
            const here = pathname.replace(/\/$/, "") || "/";
            const active = here === item.href;
            const label = t(item.key);

            // Doc 05 §2.2: at least 56 px, and this one is deliberately eight
            // above the floor so a Georgian label can wrap onto a second line
            // without the target shrinking.
            //
            // Written against `--control-h` rather than as `min-h-16`, because
            // the eight is the decision here and the 56 is the application's.
            // If the picker's density ever moves, this moves with it instead
            // of quietly becoming the floor.
            const shape = [
              // `min-w-0` is load-bearing on five tabs sharing one row. A flex
              // item's automatic minimum size is its content, so without it a
              // tab cannot shrink below its longest word — and at 320 px the
              // five of them summed to 353 and pushed `nav.profile` **33 px
              // off the screen**. The bar is `fixed`, so this does not widen
              // the page and no scrollbar appears to report it: the tab is
              // simply not there.
              "flex min-w-0 flex-1 flex-col items-center justify-center gap-1 px-1 py-2",
              "min-h-[calc(var(--control-h)+0.5rem)]",
            ].join(" ");

            return (
              <li key={item.href} className="flex min-w-0 flex-1">
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`${shape} ${active ? "text-red-700" : "text-neutral-600"}`}
                >
                  <Icon name={item.icon} size="standalone" />
                  <span
                    className={[
                      // `meta`, not the 11 px this used to set. A size below
                      // the bottom of the scale is a size nobody chose, and the
                      // label wraps either way — which is what the two-line
                      // target height above is for.
                      // `break-words` is the other half of `min-w-0` above:
                      // once the tab is allowed to shrink, a Georgian label
                      // that is one long word has to be able to break rather
                      // than spill out of its own tab.
                      "text-center text-meta leading-tight break-words",
                      active ? "font-semibold" : "",
                    ].join(" ")}
                  >
                    {label}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </div>
  );
}

/**
 * A manager who arrived here with a session from the desk. Doc 08 §3.7.
 *
 * Deliberately not an error state: nothing has gone wrong, they have opened the
 * wrong one of two applications that share an origin. So it names the
 * application, says where to go, and offers the only action that helps — the
 * screens behind this are built for one hand and a bottle, and half their
 * endpoints answer 403 to a manager.
 */
function WrongAppGate({ onSignOut }: { onSignOut: () => Promise<void> }) {
  const t = useT();

  return (
    <main className="flex min-h-dvh flex-col justify-center p-6">
      <div className="flex flex-col gap-3">
        <Icon name="blocked" size="feedback" />
        <h1 className="font-display text-display font-semibold">{t("auth.wrongAppTitle")}</h1>
        <p className="text-body-lg text-neutral-600">{t("auth.pickerAppOnly")}</p>
      </div>

      <div className="flex-1" />

      {/* Doc 05 §2.2: the primary action in the bottom third. It is the only
          action this screen has. */}
      <Button prominent variant="secondary" onClick={() => void onSignOut()} fullWidth>
        {t("auth.signOut")}
      </Button>
    </main>
  );
}
