"use client";

/**
 * Who I am, what I have done, and how to stop. Doc 05 §2.11.
 *
 * **Clocking out is the one action here, and BR-04 refuses it while a position
 * is held.** Doc 05 §2.11 is specific about how that refusal should behave: not
 * a dead end, but a link straight to the position in the way. A picker at the
 * end of a shift being told "no" with nothing to press is how a phone gets left
 * clocked in overnight, and BR-51's counts are measured against shifts.
 *
 * The monthly history was raised by the user. A picker should be able to look
 * back over their own months, and a manager over somebody else's — both read
 * the same figures from the same service, so the two never disagree about a
 * number they are discussing.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, clockOut, myActivity } from "@wms/shared/api";
import type { MessageKey, Translator } from "@wms/shared/i18n";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { formatTime } from "@wms/shared/lib";
import { Badge, Button, EmptyState, SegmentedControl, Spinner } from "@wms/shared/ui";
import Link from "next/link";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";
import { CountTile } from "@/components/CountTile";
import { ME_QUERY_KEY, useSession } from "@/lib/session";

/** A year back. Enough to compare against the same month last year is not the
 *  question a warehouse asks; "how was I doing a few months ago" is. */
const MONTHS = 12;

/**
 * `"2026-08"` as a month a person reads.
 *
 * Written out rather than `Intl.DateTimeFormat("ka-GE")`, which was the first
 * attempt and rendered **"August 2026" to a Georgian picker** — the locale data
 * is not always present, and it fails by silently falling back to English
 * rather than by erroring. `shared/src/lib/time.ts` had already refused `Intl`
 * for Georgian dates for a related reason: its output has changed between ICU
 * versions, so the same date can differ between two browsers.
 */
function monthLabel(key: string, t: Translator): string {
  const [year, month] = key.split("-");
  return `${t(`month.${Number(month)}` as MessageKey)} ${year}`;
}

function ProfileScreen() {
  const t = useT();
  const { language, setLanguage } = useLanguage();
  const queryClient = useQueryClient();
  const { me, heldPosition, signOut } = useSession();
  const [problem, setProblem] = useState<string | null>(null);

  const activity = useQuery({
    queryKey: ["activity", MONTHS],
    queryFn: ({ signal }) => myActivity(MONTHS, signal),
    // A day's work does not change while somebody reads it, and this is the one
    // screen in the app that is not about what is happening right now.
    staleTime: 60_000,
  });

  const finish = useMutation({
    mutationFn: clockOut,
    onSuccess: async () => {
      setProblem(null);
      await queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY });
    },
    onError: (error: unknown) => {
      // BR-04. The server names the held position in `details`, and the banner
      // above is already showing it — so the message is enough, and the link
      // below turns the refusal into something to press.
      setProblem(error instanceof ApiError ? error.text(language) : t("network.failed"));
    },
  });

  if (!me) return null;

  const team =
    me.user.team === "oils"
      ? t("pickers.teamOils")
      : me.user.team === "parts"
        ? t("pickers.teamParts")
        : null;

  const months = activity.data?.months ?? [];
  const worked = months.filter((m) => m.completed > 0);
  const busiest = Math.max(1, ...months.map((m) => m.completed));

  return (
    <div className="mx-auto max-w-lg p-4">
      <header>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="font-display text-display font-semibold">{me.user.fullName}</h1>
          {team ? <Badge>{team}</Badge> : null}
        </div>
        {me.shift ? (
          <p className="mt-1 text-label text-neutral-500">
            {t("shift.onShiftSince", { time: formatTime(me.shift.clockedInAt) })}
          </p>
        ) : null}
      </header>

      {/* BR-51: positions finished, over calendar periods. The labels under the
          week and month say which period, because "week" meaning Monday onwards
          rather than the last seven days is exactly the sort of thing two
          people compare figures over and disagree about. */}
      <section className="mt-5">
        <h2 className="text-heading font-semibold">{t("profile.activity")}</h2>
        <div className="mt-3 grid grid-cols-3 gap-2">
          <CountTile label={t("common.today")} value={me.stats.today} />
          <CountTile
            label={t("common.week")}
            note={t("profile.thisWeekFromMonday")}
            value={me.stats.week}
          />
          <CountTile
            label={t("common.month")}
            note={t("profile.thisMonthFromFirst")}
            value={me.stats.month}
          />
        </div>
      </section>

      <section className="mt-6">
        {/* The caption belongs above the numbers it explains. It sat under the
            whole list to begin with, where it read as a label for nothing —
            raised by the user. */}
        <h2 className="text-heading font-semibold">{t("profile.byMonth")}</h2>
        <p className="text-meta text-neutral-500">{t("profile.positionsDone")}</p>

        <div className="mt-3">
          {activity.isPending ? (
            <div className="flex justify-center py-8">
              <Spinner label={t("common.loading")} size="sm" />
            </div>
          ) : worked.length === 0 ? (
            <EmptyState message={t("profile.noActivity")} />
          ) : (
            <ul className="flex flex-col gap-2">
              {months.map((month) => (
                <li
                  key={month.month}
                  className="rounded-[var(--radius-surface)] border border-neutral-300 bg-white px-4 py-3"
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-body-lg">{monthLabel(month.month, t)}</span>
                    <span className="text-title font-semibold tabular-nums">
                      {month.completed}
                    </span>
                  </div>
                  {/* A bar rather than a chart. It answers "which months were
                      busy" at a glance, which is the only question a picker is
                      asking of their own history. */}
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-neutral-100">
                    <div
                      className="h-full rounded-full bg-neutral-900"
                      style={{ width: `${Math.round((month.completed / busiest) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <section className="mt-8">
        <h2 className="text-heading font-semibold">{t("profile.language")}</h2>
        {/*
          The language toggle was another hand-drawn two-way switch, and it had
          already drifted from the two on `/orders` — a different radius, a
          different resting colour, and no name for a screen reader to announce
          the pair by.

          The option labels stay in their own language. A picker looking for
          English is looking for the word "English", not for its Georgian name.
        */}
        <div className="mt-3">
          <SegmentedControl
            label={t("profile.language")}
            value={language}
            onChange={setLanguage}
            fullWidth
            options={[
              { value: "ka", label: "ქართული" },
              { value: "en", label: "English" },
            ]}
          />
        </div>
      </section>

      <section className="mt-8 flex flex-col gap-3">
        {problem ? (
          <div className="rounded-[var(--radius-surface)] border border-attention-300 bg-attention-100 px-4 py-3">
            <p className="text-body-lg text-attention-900">{problem}</p>
            {/* BR-04 without a dead end. Doc 05 §2.11 asks for the link, and it
                is the difference between "you cannot leave" and "here is the
                thing stopping you". */}
            {heldPosition ? (
              <Link
                href={{ pathname: "/orders", query: { id: heldPosition.orderId } }}
                className="mt-2 inline-flex min-h-[var(--control-h)] items-center text-body-lg font-medium text-attention-900 underline underline-offset-4"
              >
                {t("profile.goToPosition")}
              </Link>
            ) : null}
          </div>
        ) : null}

        {/* Shown before it is needed, not only after the refusal. */}
        {heldPosition && !problem ? (
          <p className="text-body text-neutral-600">{t("profile.heldWarning")}</p>
        ) : null}

        <Button
          prominent
          variant="secondary"
          busy={finish.isPending}
          onClick={() => finish.mutate()}
          fullWidth
        >
          {t("shift.clockOut")}
        </Button>

        <button
          type="button"
          onClick={() => void signOut()}
          className="min-h-[var(--control-h)] text-body-lg text-neutral-500 underline underline-offset-4"
        >
          {t("auth.signOut")}
        </button>
      </section>
    </div>
  );
}


export default function ProfilePage() {
  return (
    <AppShell>
      <ProfileScreen />
    </AppShell>
  );
}
