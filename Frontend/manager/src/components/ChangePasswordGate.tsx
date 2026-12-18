"use client";

/**
 * Replace the password a manager handed you. BR-85.
 *
 * The first password on any account was typed by somebody else and said out
 * loud, so two people know it from the moment it exists. This is what makes it
 * temporary rather than permanent — until it is replaced, every action recorded
 * against that person could plausibly have been somebody else, and this system
 * attributes every scan, shortage and write-off to a name.
 *
 * It is a **gate**, not a prompt: no sidebar, no dismiss, no navigation. A
 * reminder that can be closed is a reminder nobody acts on, and the flag it
 * reads comes from `/me` rather than from the sign-in response, so pressing
 * refresh does not get past it either.
 *
 * BR-85 also means this is the *only* way a password changes. There is no
 * endpoint for a manager to set somebody else's, deliberately.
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
    <main className="flex min-h-screen items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <h1 className="font-display text-title font-semibold">{t("auth.changePassword")}</h1>
        <p className="mt-2 mb-8 text-body text-neutral-600">{t("auth.mustChangePassword")}</p>

        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            change.mutate();
          }}
        >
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
            // The server's minimum. Stated up front rather than discovered by
            // being refused — the seeded password is shorter than this, so
            // everybody meets the rule on their very first attempt.
            minLength={8}
            required
          />

          <Button type="submit" prominent busy={change.isPending} fullWidth>
            {t("common.save")}
          </Button>

          {otherError() ? <p className="text-label text-red-700">{otherError()}</p> : null}
        </form>
      </div>
    </main>
  );
}
