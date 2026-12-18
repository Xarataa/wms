"use client";

/**
 * The index page for a group of routes. Doc 08 §3.10.
 *
 * `/catalog` and `/issues` are not screens the sidebar links to — it links
 * straight to the leaves under them — so both existed only to catch a typed URL
 * or a stale bookmark, and both had been left as a bare `<ul>` of two underlined
 * links while every other screen in the application moved onto `Card`, `Badge`
 * and a count. That is defensible for a page nobody visits on purpose and stops
 * being defensible the moment somebody does: what they get is two links and no
 * indication that twelve articles are blocking picking right now.
 *
 * **The entries are not declared here.** They are `NAV`, filtered on the
 * prefix, which is what keeps the icon and the badge beside a destination the
 * same on this page as in the sidebar three inches to its left. Two lists would
 * have drifted the way the two index pages themselves did — they were identical
 * twins, and both were wrong in the same way.
 *
 * **A follower, not a poller.** `lib/dashboard` allows exactly one observer
 * with an interval; the shell around this page is already it, so this reads the
 * cache it keeps warm rather than doubling the traffic on a ten-second endpoint.
 */

import type { MessageKey } from "@wms/shared/i18n";
import { useT } from "@wms/shared/i18n/provider";
import { Card, Icon } from "@wms/shared/ui";
import Link from "next/link";

import { NAV } from "@/components/AppShell";
import { navBadges, useDashboard } from "@/lib/dashboard";

export interface HubIndexProps {
  /**
   * The routes to list, by href prefix — `"/catalog/"` or `"/issues/"`.
   *
   * The trailing slash is load-bearing: without it the dashboard's own `"/"`
   * matches every entry in the table.
   */
  readonly prefix: string;
  /**
   * The page title's key. `nav.catalog`, `nav.issues`.
   *
   * `MessageKey` rather than `string`, which the compiler insisted on and was
   * right to: a title that does not exist in `ka.json` renders as its own key,
   * and this is a page nobody looks at often enough to catch that by eye.
   */
  readonly titleKey: MessageKey;
}

export function HubIndex({ prefix, titleKey }: HubIndexProps) {
  const t = useT();
  const dashboard = useDashboard({ poll: false });
  const badges = navBadges(dashboard.data);

  /*
   * `built` is filtered rather than rendered, which is the one place this
   * deliberately differs from the sidebar.
   *
   * Nothing sets it false today — every manager screen exists — but the flag is
   * kept against doc 05 §3.2's map growing, and it exists because a link to a
   * route that does not exist serves a 404 and reads as a broken app. The
   * sidebar answers that by drawing the entry as inert text, because it is a
   * map of the whole application and a missing screen is worth showing. This
   * page is a chooser: a door that cannot open is not one of the choices.
   */
  const entries = NAV.filter((item) => item.built && item.href.startsWith(prefix));

  return (
    <>
      <h1 className="mb-6 font-display text-title font-semibold">{t(titleKey)}</h1>

      {/* Capped, because two cards stretched across a 2560 px desk is a worse
          drawing of two choices than two cards a reader can take in at once. */}
      <ul className="flex max-w-2xl flex-col gap-3">
        {entries.map((item) => {
          const count = item.badge ? badges[item.badge] : 0;

          return (
            <li key={item.href}>
              {/*
                The link owns the interaction and `Card` owns the surface, so
                this does not become an eighth hand-rolled card shell — doc 08
                §3.10 is about exactly that. The cost is that `Card` takes no
                `className`, so the hover cannot reach its background: the
                affordance is the label's underline and the chevron instead,
                which is honest enough and needs no change to a shared
                component that seven other screens depend on.

                The radius is repeated here so the focus ring traces the card's
                own corners rather than a rectangle around them.
              */}
              <Link
                href={item.href}
                className="group block rounded-[var(--radius-surface)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-600"
              >
                <Card>
                  <div className="flex items-center gap-3">
                    <Icon name={item.icon} />
                    <span className="min-w-0 flex-1 font-medium group-hover:underline group-hover:underline-offset-4">
                      {t(item.key)}
                    </span>

                    {/* The sidebar's badge, to the class. A different pill for
                        the same number one click apart would read as two
                        different facts. Only when there is something: a
                        permanent grey zero stops being read. */}
                    {count > 0 ? (
                      <span className="min-w-5 rounded-full bg-red-700 px-1.5 text-center text-meta font-semibold text-white tabular-nums">
                        {/* The accessible name of a link is its contents run
                            together, so without this the count joins the label
                            into one word. Punctuation rather than a word,
                            because a word is two translations and the Georgian
                            review doc 02 §5.7 asks for is still outstanding. */}
                        <span className="sr-only">, </span>
                        {count}
                      </span>
                    ) : null}

                    <Icon name="forward" />
                  </div>
                </Card>
              </Link>
            </li>
          );
        })}
      </ul>
    </>
  );
}
