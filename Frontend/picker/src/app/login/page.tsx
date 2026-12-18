"use client";

/**
 * Sign in. Doc 04 §1, doc 05 §2.3.
 *
 * Four things here are rules rather than choices:
 *
 * - **It signs in with a device token, not a cookie** (`loginOnDevice`, doc 06
 *   §8). The app ships as a downloadable one, and inside that shell every call
 *   is cross-origin and the session cookie stops being reliable. Deciding it
 *   here rather than later is the whole point — this is the screen that would
 *   have had to be rewritten.
 * - **The refusal never says which field was wrong.** `INVALID_CREDENTIALS`
 *   covers both, deliberately, so the form cannot be used to find out whether a
 *   username exists.
 * - **A picker gets in; a manager does not.** Doc 05 §3 gives managers a
 *   desktop app. A manager signing in here would land on screens built for one
 *   hand and a bottle, and `IsPicker` refuses half of them — which reads as a
 *   broken app rather than the wrong one. They are signed straight back out and
 *   told where to go.
 * - **Signing in here signs their other phone out** (BR-54), including a
 *   session they left open at a desk. That is the rule working, not a fault,
 *   but it is worth the person knowing before it surprises them.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, loginOnDevice, logout } from "@wms/shared/api";
import { useLanguage, useT } from "@wms/shared/i18n/provider";
import { Button, Field, Icon, Wordmark } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ME_QUERY_KEY, useSession } from "@/lib/session";

/** A manager on a picker's phone. Not a server failure, so not an `ApiError`. */
class WrongAppError extends Error {}

export default function LoginPage() {
  const t = useT();
  const { language, setLanguage } = useLanguage();
  const router = useRouter();
  const queryClient = useQueryClient();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  /**
   * Why they are looking at this screen, when the app can tell. Doc 08 §3.7.
   *
   * BR-86 and BR-54 shared one silent redirect: deactivated mid-shift and
   * signed out by your own second phone both landed here saying nothing, which
   * reads as the app having lost the session on its own. `auth.signedOutElsewhere`
   * had been written and translated months ago and nothing ever rendered it.
   *
   * Null on a cold open, so somebody who simply has not signed in yet is not
   * told they were signed out of something.
   */
  const { signedOutReason } = useSession();

  const signIn = useMutation({
    mutationFn: async () => {
      const result = await loginOnDevice({ username, password });

      if (result.user.role !== "picker") {
        // Undo it. Leaving the session open would leave a manager on screens
        // where half the endpoints answer 403. `logout` also clears the token
        // that was just stored.
        await logout();
        throw new WrongAppError();
      }
      return result;
    },
    onSuccess: async () => {
      // The session is read from `/me`, never assembled from this response, so
      // the whole app agrees about who is signed in and what they hold.
      await queryClient.invalidateQueries({ queryKey: ME_QUERY_KEY });
      // BR-70: everything is behind clocking in, so that is where sign-in
      // leads. The gate sends them onward if they are already on shift.
      router.replace("/clock-in");
    },
    onError: (error: unknown) => {
      if (error instanceof WrongAppError) {
        // The same string the shell's gate shows, from the same place. It was
        // written out here in both languages with a ternary — which is the one
        // form of untranslated string the key-for-key test cannot see.
        setProblem(t("auth.pickerAppOnly"));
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
    // Doc 05 §2.2: the primary action sits in the bottom third of the screen,
    // within a thumb's reach of somebody holding the phone in one hand. So the
    // form fills the height and the button is pinned to the bottom rather than
    // sitting directly under the last field.
    <main className="flex min-h-dvh flex-col p-6">
      <div className="flex items-baseline justify-between pt-6">
        {/* Sizing the wordmark, not text on the scale — it draws itself from
            the em it is given. `display` is what the rest of the app calls a
            page title, and this is one. */}
        <h1 className="text-display">
          <Wordmark />
        </h1>
        <button
          type="button"
          onClick={() => setLanguage(language === "ka" ? "en" : "ka")}
          // 56 px, like every other touch target in this app (doc 05 §2.2).
          // The manager's version of this control is a small text link; a small
          // text link is unusable with a bottle in the other hand.
          className="min-h-[var(--control-h)] px-3 text-body-lg text-neutral-600 underline underline-offset-4"
        >
          {language === "ka" ? "English" : "ქართული"}
        </button>
      </div>

      {signedOutReason ? (
        <p
          // Not `role="alert"`: it is present when the screen arrives rather
          // than announced into it, and an alert would interrupt whatever a
          // screen reader was already saying about the form.
          className={[
            "mt-6 flex items-start gap-2 rounded-[var(--radius-control)]",
            "border border-attention-300 bg-attention-100 px-4 py-3",
            "text-body-lg text-attention-900",
          ].join(" ")}
        >
          <span aria-hidden className="mt-0.5">
            <Icon name="warning" />
          </span>
          {signedOutReason === "deactivated"
            ? t("auth.accountDeactivated")
            : t("auth.signedOutElsewhere")}
        </p>
      ) : null}

      <form
        className="flex flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault();
          setProblem(null);
          signIn.mutate();
        }}
      >
        <div className="mt-10 flex flex-col gap-6">
          <Field
            label={t("auth.username")}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            autoComplete="username"
            // A warehouse username is lower case and not a sentence. Left to
            // itself the phone keyboard capitalises the first letter and offers
            // to correct it, and the sign-in fails for a reason the person
            // cannot see on screen.
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            autoFocus
            required
          />

          <Field
            label={t("auth.password")}
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            // On the password field rather than the username one: the message
            // covers both, and under the last thing they typed is where they
            // are already looking.
            error={problem}
            required
          />
        </div>

        <div className="flex-1" />

        <Button type="submit" prominent busy={signIn.isPending} fullWidth>
          {t("auth.signIn")}
        </Button>

        <p className="mt-4 text-center text-label text-neutral-500">
          {/* BR-96, and it is the more useful of the two to somebody standing
              here: this is the last time they type a password unless something
              ends the session. Said on the screen it is about, because a
              behaviour nobody is told about reads as luck. */}
          {t("auth.staysSignedIn")}
        </p>

        <p className="mt-2 text-center text-label text-neutral-500">
          {/* BR-54, stated before it happens rather than explained afterwards.
              A picker whose other phone goes blank mid-shift should have been
              told that is what signing in here does. */}
          {t("auth.oneDeviceOnly")}
        </p>
      </form>
    </main>
  );
}
