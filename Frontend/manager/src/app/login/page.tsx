"use client";

/**
 * Sign in. Doc 04 §1, doc 05 §3.
 *
 * Two behaviours here are rules rather than choices:
 *
 * - **The refusal never says which field was wrong.** `INVALID_CREDENTIALS`
 *   covers both, deliberately, so the form cannot be used to discover whether a
 *   username exists.
 * - **A manager gets in; a picker does not.** Doc 05 §3 is a desktop app for
 *   managers. A picker signing in here would land on screens every endpoint
 *   refuses, which reads as a broken app rather than the wrong app. They are
 *   signed straight back out and told where to go.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, login, logout } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { Button, Field, Wordmark } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ME_QUERY_KEY } from "@/lib/session";

export default function LoginPage() {
  const t = useT();
  const { language, setLanguage } = useLanguage();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const signIn = useMutation({
    mutationFn: async () => {
      const result = await login({ username, password });

      if (result.user.role !== "manager") {
        // Undo it. Leaving the session open would let a picker sit on a
        // desktop screen where every request comes back 403.
        await logout();
        throw new WrongAppError();
      }
      return result;
    },
    onSuccess: async () => {
      // The session is read from /me, never assembled from this response, so
      // the whole app agrees about who is signed in.
      await queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY });
      router.replace("/");
    },
    onError: (error: unknown) => {
      if (error instanceof WrongAppError) {
        setProblem(
          language === "ka"
            ? "ეს გვერდი მენეჯერებისთვისაა. შემგროვებლებმა გამოიყენონ ტელეფონის აპლიკაცია."
            : "This page is for managers. Pickers should use the phone app.",
        );
        return;
      }
      if (error instanceof ApiError) {
        setProblem(error.text(language));
        return;
      }
      setProblem(t("network.failed"));
    },
  });

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-baseline justify-between">
          {/* Sizing the wordmark, not text on the scale — it draws itself
              from the em it is given, and `display` is what this app calls a
              page title. The picker's sign-in sets the same. */}
          <h1 className="text-display">
            <Wordmark />
          </h1>
          <button
            type="button"
            onClick={() => setLanguage(language === "ka" ? "en" : "ka")}
            // The hit box, not the text. The parent aligns on the baseline, so
            // a taller box grows around the label rather than moving it: the
            // underline stays exactly where it was and a finger gets 36 px.
            // The picker's copy of this control has always been 56.
            className="inline-flex items-center min-h-[var(--control-h)] text-label text-neutral-500 underline underline-offset-4 hover:text-neutral-800"
          >
            {language === "ka" ? "English" : "ქართული"}
          </button>
        </div>

        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            setProblem(null);
            signIn.mutate();
          }}
        >
          <Field
            label={t("auth.username")}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            autoComplete="username"
            autoFocus
            required
          />

          <Field
            label={t("auth.password")}
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            required
            // On the password field rather than the username one: the message
            // covers both, and putting it under the last thing they typed is
            // where they are already looking.
            error={problem}
          />

          <Button type="submit" prominent busy={signIn.isPending} fullWidth>
            {t("auth.signIn")}
          </Button>
        </form>
      </div>
    </main>
  );
}

/** A picker who reached the manager app. Not a server error — a wrong turn. */
class WrongAppError extends Error {
  constructor() {
    super("This account is not a manager.");
    this.name = "WrongAppError";
  }
}
