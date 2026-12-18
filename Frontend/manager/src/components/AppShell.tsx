"use client";

/**
 * The frame every signed-in screen sits in. Doc 05 §3.1, §3.2.
 *
 * Left sidebar, dense content, keyboard-friendly. It also does the gating: an
 * unauthenticated visitor goes to `/login` rather than seeing an empty
 * dashboard, and so does a manager whose account was deactivated mid-session
 * (BR-86) or who signed in on a second machine (BR-54) — both surface within
 * one three-second poll of `/me`.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Icon, Spinner, Toaster, Wordmark } from "@wms/shared/ui";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { ChangePasswordGate } from "@/components/ChangePasswordGate";
import { navBadges, useDashboard } from "@/lib/dashboard";
import { useSession } from "@/lib/session";

/**
 * The seven screens doc 05 §3.2 specifies, in the order a manager uses them.
 *
 * `built` was the honest bit while screens were missing: a link to a route that
 * does not exist serves a 404, which reads as a broken app rather than an
 * unfinished one, so unbuilt entries rendered as plain text saying so.
 *
 * **Every manager screen now exists**, so nothing sets it to false. The flag
 * and its branch stay for the moment because the picker app is still to come
 * and doc 05 §3.2's map may yet grow; delete both the day nothing needs them.
 */
/**
 * Exported for the two index pages, which list a subset of it.
 *
 * `/catalog` and `/issues` are not in this table — the sidebar links straight
 * to the leaves, which is the whole reason those two pages exist only to catch
 * a typed URL. They build themselves by filtering this array on their own
 * prefix, so an entry added here appears on the matching index without anybody
 * remembering to add it twice, and the icon and badge beside a destination are
 * decided in exactly one place.
 */
export const NAV = [
  { href: "/", key: "nav.dashboard", built: true, badge: null, icon: "report", startsGroup: false },
  { href: "/orders", key: "nav.orders", built: true, badge: null, icon: "order", startsGroup: false },
  // Doc 05 §3.2 lists the two queues separately, and §3.5 makes them separate
  // pages. One "Issues" entry with a combined count would not tell a manager
  // which of the two to open.
  { href: "/issues/not-found", key: "issues.notFound", built: true, badge: "openNotFound", icon: "blocked", startsGroup: true },
  {
    href: "/issues/insufficient",
    key: "issues.insufficient",
    built: true,
    badge: "openInsufficient",
    icon: "urgent",
    startsGroup: false,
  },
  { href: "/flawed", key: "nav.flawed", built: true, badge: "flawed", icon: "flawed", startsGroup: false },
  { href: "/people", key: "nav.pickers", built: true, badge: null, icon: "team", startsGroup: true },
  // The catalogue is one route now — the barcode screen went when 1C took the
  // barcodes over (BR-37). Doc 05 §3.8 asks for the review count to be badged
  // here: an unreviewed article is routed to the
  // wrong team until somebody confirms it, and nothing else on screen says so.
  { href: "/catalog/articles", key: "catalog.articles", built: true, badge: "unreviewed", icon: "parts", startsGroup: false },
  { href: "/reports", key: "nav.reports", built: true, badge: null, icon: "print", startsGroup: false },
] as const;

/** "Giorgi Kharatishvili" to "GK"; a single name to one letter. */
function initials(fullName: string): string {
  return fullName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const t = useT();
  const router = useRouter();
  const pathname = usePathname();
  const { me, loading, signedOut, signOut } = useSession();

  /**
   * Doc 05 §3.2: live counts beside the two issue queues and the flawed
   * register.
   *
   * The same query key the dashboard uses, so on that screen this costs nothing
   * and everywhere else it is one poll shared by the whole sidebar. `enabled`
   * keeps it from firing for somebody who is not signed in.
   */
  // This is the observer that polls; the catalogue follows the same cache.
  const dashboard = useDashboard({ enabled: Boolean(me) });

  // The mapping lives in `lib/dashboard` now: the index pages badge the same
  // four numbers, and two copies of it would eventually disagree.
  const badges = navBadges(dashboard.data);

  useEffect(() => {
    if (signedOut) router.replace("/login");
  }, [signedOut, router]);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  // The redirect above is already running. Rendering the shell for one frame
  // would flash a manager's sidebar at somebody who is not signed in.
  if (!me) return null;

  // BR-85. Before anything else, including the sidebar: the password on this
  // account was typed by somebody else and said out loud. Gated here rather
  // than on the sign-in screen because the flag is read from `/me`, so a
  // refresh does not get past it either.
  if (me.mustChangePassword) return <ChangePasswordGate />;

  return (
    // Doc 05 §3.1: desktop, at least 1280 px. `min-w` rather than a responsive
    // collapse — a manager assigning orders on a phone is not a use case, and
    // pretending to support it would cost the density the screens need.
    // `print:min-w-0` matters as much as hiding the sidebar: a 1280 px minimum
    // on a 794 px page makes the browser clip the right-hand columns, so the
    // last column of every table was missing from the printout.
    <div className="flex min-h-screen min-w-[1280px] print:block print:min-w-0">
      {/*
        The landmark is named for itself, not for one of its own links.
        `nav.dashboard` was in here, so a screen reader announced the main
        navigation as "Dashboard" — the name of its first entry. The picker's
        shell already got this right and said why.
      */}
      <nav
        aria-label={t("nav.label")}
        className="w-60 shrink-0 border-r border-neutral-200 bg-white print:hidden"
      >
        <div className="flex h-16 items-center px-5 text-title">
          <Wordmark />
        </div>

        {/*
          Nine entries in one unbroken column, and a manager had to read the
          list to find anything. They are grouped now — the day's work, the
          queues that need a decision, and the records behind them — separated
          by a hairline rather than by group headings, which would have cost
          three more lines of chrome for something the spacing already says.
        */}
        <ul className="flex flex-col gap-0.5 px-3">
          {NAV.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);

            if (!item.built) {
              return (
                <li
                  key={item.href}
                  className="flex items-baseline justify-between gap-2 rounded-[var(--radius-control)] px-3 py-2 text-label text-neutral-500"
                >
                  <span>{t(item.key)}</span>
                  <span className="text-[11px] whitespace-nowrap">{t("nav.notBuiltYet")}</span>
                </li>
              );
            }

            const count = item.badge ? badges[item.badge] : 0;

            return (
              <li key={item.href} className={item.startsGroup ? "mt-2 border-t border-neutral-200 pt-2" : ""}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={[
                    // The transparent border on the inactive state is not
                    // decoration: without it the active row is 2 px wider than
                    // its neighbours and every label under it steps sideways as
                    // somebody navigates.
                    // 38.8 px from the padding alone today, so the token changes
                    // nothing here and is not meant to: `min-h` never shrinks a
                    // taller control. It says the floor out loud instead of
                    // leaving it a consequence of `py-2.5`.
                    "flex min-h-[var(--control-h)] items-center justify-between gap-2 border-l-2 px-3 py-2.5 text-label",
                    "rounded-[var(--radius-control)]",
                    "transition-colors",
                    active
                      ? "border-red-600 bg-neutral-100 font-semibold text-neutral-900"
                      : "border-transparent text-neutral-700 hover:bg-neutral-50",
                  ].join(" ")}
                >
                  {/* The sidebar had no icons at all: nine Georgian labels in
                      one column, distinguished only by reading them. The icon
                      is what lets a manager find "flawed goods" without
                      parsing the word, and the label stays because an icon
                      alone is a guess. */}
                  <span className="flex min-w-0 items-center gap-2.5">
                    <Icon name={item.icon} />
                    <span className="truncate">{t(item.key)}</span>
                  </span>
                  {/* Only when there is something. A permanent grey zero beside
                      every entry is noise, and the badge stops meaning anything. */}
                  {count > 0 ? (
                    <span className="min-w-5 rounded-full bg-red-700 px-1.5 text-center text-meta font-semibold text-white tabular-nums">
                      {/* The label and the count are two inline spans, and the
                          accessible name of a link is its contents run
                          together — so this read as one word: "არასაკმარისი
                          რაოდენობა1", "Insufficient quantity1", on every page
                          of the application.

                          Punctuation rather than a word, deliberately. It needs
                          no translation and it is the whole of what a sighted
                          manager gets from a red pill with a number in it, so
                          this is parity rather than a summary. Naming the count
                          out loud — "3 waiting" — would be better still, and
                          that is a string in two languages and belongs with the
                          Georgian review doc 02 §5.7 already has outstanding. */}
                      <span className="sr-only">, </span>
                      {count}
                    </span>
                  ) : null}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center justify-end gap-4 border-b border-neutral-200 bg-white px-8 print:hidden">
          <span className="flex items-center gap-2.5">
            {/*
              Initials rather than a photograph — there are none, and a grey
              circle with a letter in it says "you are signed in as this
              person" faster than the name alone did at 14 px in the corner.
            */}
            <span
              aria-hidden
              className="flex size-8 items-center justify-center rounded-full bg-neutral-900 text-meta font-semibold text-white"
            >
              {initials(me.user.fullName)}
            </span>
            <span className="text-label font-medium text-neutral-800">{me.user.fullName}</span>
          </span>

          {/* Reads as a link and stays one — a quiet word beside the name is
              right for the one control in the header nobody should press by
              accident. What it stopped doing is setting its own height: `py-1`
              made it **27 px**, nine under the manager's `--control-h`, and
              doc 08 §2 has no exception for a control that looks like a link.
              It was the only control in either application sizing itself. */}
          <button
            type="button"
            onClick={() => void signOut()}
            className="inline-flex min-h-[var(--control-h)] items-center rounded-[var(--radius-control)] px-2 text-label text-neutral-500 underline underline-offset-4 hover:text-neutral-800"
          >
            {t("auth.signOut")}
          </button>
        </header>

        {/* Doc 05 §6 asks for full keyboard navigation, and the orders table is
            66 tab stops with the catalogue at 145 — all of it behind nine
            sidebar links a keyboard user crossed on every single screen. */}
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-3 focus:rounded-[var(--radius-control)] focus:bg-neutral-900 focus:px-4 focus:py-2 focus:text-label focus:text-white"
        >
          {t("nav.skipToContent")}
        </a>

        {/*
          The other end of `min-w-[1280px]`, and the half that was never asked.
          Doc 05 §3.1 specifies a floor — desktop, at least 1280 px — and the
          shell above honours it. Nothing said what happens above it, so the
          answer was "everything, forever": `flex-1` with no cap.

          What that costs is not hypothetical on the 27-inch monitor a warehouse
          office actually buys. At 2560 px the content region is 2320 px wide,
          and the dashboard's `grid-cols-3` hands each card about 810 px to hold
          a name and a badge, while a table row stretches far enough that the
          eye loses it between the first column and the last.

          1600 px is the cap. Derived, not measured — nobody here has a 4K panel
          to hold it against: at 1920, the display this is actually used on, the
          region is 1680 px and the cap takes 80 px off it, which is close
          enough to a no-op that the change is safe to make blind. It binds
          where the problem is.

          **Left, not centred.** `mx-auto` was the alternative and it balances
          the void better, but it makes the gutter between the navigation and
          the first column a function of window width — the content drifts away
          from the sidebar as the screen grows, and the sidebar is what every
          screen here is read from. A constant 32 px gutter is worth more than a
          symmetric margin.

          Print is unaffected: a page is 794 px and the cap never binds.
        */}
        <main id="main" className="min-w-0 max-w-[1600px] flex-1 p-8 print:p-0">
          {children}
        </main>

        {/* One per application, mounted for the whole signed-in session so the
            live region exists before the first thing it has to say. */}
        <Toaster />
      </div>
    </div>
  );
}
