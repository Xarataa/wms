"use client";

/**
 * Where opening the app lands. Doc 05 §2.3.
 *
 * The screen map runs `/login → /clock-in → /orders`, and which of the three a
 * picker belongs on depends on state only the server knows. So this route holds
 * no content of its own: it waits for the first `/me` and forwards.
 *
 * It exists because a static export serves `/` as a real file, and the picker
 * app is served at the root of the origin in production (the manager sits under
 * `/manager/`). Somebody opening the bare address — or a home-screen shortcut,
 * once the app is installable — arrives here.
 *
 * `replace` rather than `push` throughout: this is a signpost, and leaving it
 * in the history means the phone's back button returns to a screen whose only
 * job is to redirect again.
 */

import { useT } from "@wms/shared/i18n/provider";
import { Spinner } from "@wms/shared/ui";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useSession } from "@/lib/session";

export default function HomePage() {
  const t = useT();
  const router = useRouter();
  const { me, loading, signedOut, clockedIn } = useSession();

  useEffect(() => {
    if (loading) return;
    if (signedOut || !me) {
      router.replace("/login");
      return;
    }
    // BR-70: clocking in gates everything, so an unclocked picker goes there
    // rather than to a list they are not allowed to read.
    router.replace(clockedIn ? "/orders" : "/clock-in");
  }, [loading, signedOut, me, clockedIn, router]);

  return (
    <div className="flex min-h-dvh items-center justify-center">
      <Spinner label={t("common.loading")} />
    </div>
  );
}
