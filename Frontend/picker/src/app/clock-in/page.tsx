"use client";

/**
 * Start the shift. BR-70, doc 05 §2.3.
 *
 * **Everything past this screen is gated.** A picker who has not clocked in
 * sees no orders at all — not an empty list, not a disabled one. That is the
 * rule rather than a courtesy: the shift is what BR-51's counts are measured
 * against, and the dashboard's "on shift now" is what tells a manager who is
 * actually in the building.
 *
 * So this screen has exactly one thing on it. The only other way out is signing
 * out, which is here for the picker who realises they are logged in as somebody
 * else — the phone gets handed around, and BR-54 means the fix is to sign in
 * again rather than to keep working under a colleague's name.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, clockIn } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { Button, Spinner } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { ChangePasswordGate } from "@/components/ChangePasswordGate";
import { ME_QUERY_KEY, useSession } from "@/lib/session";

export default function ClockInPage() {
  const t = useT();
  const { language } = useLanguage();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { me, loading, signedOut, clockedIn, signOut } = useSession();

  useEffect(() => {
    if (signedOut) router.replace("/login");
  }, [signedOut, router]);

  // Already on shift — usually because the app was reopened mid-shift, which is
  // the common case rather than the exception. Nobody should have to press
  // "clock in" twice a day to reach their work.
  useEffect(() => {
    if (clockedIn) router.replace("/orders");
  }, [clockedIn, router]);

  const start = useMutation({
    mutationFn: clockIn,
    onSuccess: async () => {
      // The shift is read back from `/me` rather than taken from this response,
      // so the whole app agrees about the state that gates it.
      await queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY });
      router.replace("/orders");
    },
  });

  if (loading || signedOut || !me || clockedIn) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }

  if (me.mustChangePassword) return <ChangePasswordGate />;

  const team =
    me.user.team === "oils"
      ? t("pickers.teamOils")
      : me.user.team === "parts"
        ? t("pickers.teamParts")
        : null;

  const problem = (): string | null => {
    if (!start.isError) return null;
    return start.error instanceof ApiError ? start.error.text(language) : t("network.failed");
  };

  return (
    <main className="flex min-h-dvh flex-col p-6">
      <div className="pt-10">
        {/* The name is here so somebody who picked up the wrong phone sees it
            before they start a shift under another person's name. */}
        <p className="font-display text-display font-semibold">{me.user.fullName}</p>
        {team ? <p className="mt-1 text-title text-neutral-600">{team}</p> : null}
      </div>

      <div className="mt-10">
        <p className="text-title font-semibold">{t("shift.notClockedIn")}</p>
        <p className="mt-2 text-body-lg text-neutral-600">{t("shift.clockInPrompt")}</p>
      </div>

      {problem() ? <p className="mt-6 text-body-lg text-red-700">{problem()}</p> : null}

      {/* Doc 05 §2.2: the primary action is at least 72 px and sits in the
          bottom third, where a thumb reaches it. */}
      <div className="flex-1" />

      <Button prominent busy={start.isPending} onClick={() => start.mutate()} fullWidth>
        {t("shift.clockIn")}
      </Button>

      <button
        type="button"
        onClick={() => void signOut()}
        className="mt-4 min-h-[var(--control-h)] text-body-lg text-neutral-500 underline underline-offset-4"
      >
        {t("auth.signOut")}
      </button>
    </main>
  );
}
