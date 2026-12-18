"use client";

/**
 * Replace the password a manager handed you. BR-85.
 *
 * The first password on any account was typed by somebody else and said out
 * loud, so two people know it from the moment it exists. Until it is replaced,
 * every scan, shortage and write-off recorded against that person could
 * plausibly have been somebody else — and this system attributes all of them to
 * a name.
 *
 * It is a **gate**, not a prompt: no navigation, no dismiss. The flag comes from
 * `/me` rather than from the sign-in response, so closing the app and reopening
 * it does not get past this either.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, changePassword } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { Button, Field } from "@wms/shared/ui";
import { useState } from "react";

import { ME_QUERY_KEY } from "@/lib/session";

export function ChangePasswordGate() {
  const t = useT();
  const { language } = useLanguage();
  const queryClient = useQueryClient();

  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");

  const change = useMutation({
    mutationFn: () => changePassword({ currentPassword: current, newPassword: next }),
    onSuccess: async () => {
      // The server clears `mustChangePassword` as part of the change, so
      // refetching `/me` is what dismisses this gate. Nothing here decides it
      // locally — the flag has one owner.
      await queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY });
    },
  });

  /** The server names the offending field; the new-password box is the one. */
  const newPasswordError = (): string | null => {
    if (!(change.error instanceof ApiError)) return null;
    if (change.error.code !== "VALIDATION_ERROR") return null;
    const fields = change.error.details.fields;
    if (typeof fields !== "object" || fields === null) return null;
    const value = (fields as Record<string, unknown>).password;
    if (value === undefined) return null;
    // Django's validators return a list — a weak password can fail several at
    // once, and joining them with a bare comma reads as one broken sentence.
    return Array.isArray(value) ? value.map(String).join(" ") : String(value);
  };

  const currentPasswordError = (): string | null =>
    change.error instanceof ApiError && change.error.code === "WRONG_PASSWORD"
      ? change.error.text(language)
      : null;

  const otherError = (): string | null => {
    if (!change.isError) return null;
    if (change.error instanceof ApiError) {
      return ["VALIDATION_ERROR", "WRONG_PASSWORD"].includes(change.error.code)
        ? null
        : change.error.text(language);
    }
    return t("network.failed");
  };

  return (
    <main className="flex min-h-dvh flex-col p-6">
      <div className="pt-6">
        <h1 className="font-display text-display font-semibold">{t("auth.changePassword")}</h1>
        <p className="mt-2 text-body-lg text-neutral-600">{t("auth.mustChangePassword")}</p>
      </div>

      <form
        className="flex flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault();
          change.mutate();
        }}
      >
        <div className="mt-8 flex flex-col gap-6">
          <Field
            label={t("auth.currentPassword")}
            type="password"
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
            autoComplete="current-password"
            error={currentPasswordError()}
            autoFocus
            required
          />

          <Field
            label={t("auth.newPassword")}
            type="password"
            value={next}
            onChange={(event) => setNext(event.target.value)}
            autoComplete="new-password"
            error={newPasswordError()}
            // The server's minimum, stated up front rather than discovered by
            // being refused. The seeded password is shorter than this, so
            // everybody meets the rule on their very first attempt.
            minLength={8}
            required
          />

          {otherError() ? <p className="text-body-lg text-red-700">{otherError()}</p> : null}
        </div>

        {/* Doc 05 §2.2: the primary action lives in the bottom third. */}
        <div className="flex-1" />

        <Button type="submit" prominent busy={change.isPending} fullWidth>
          {t("common.save")}
        </Button>
      </form>
    </main>
  );
}
