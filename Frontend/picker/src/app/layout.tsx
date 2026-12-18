import type { Metadata, Viewport } from "next";
import { Noto_Sans_Georgian, Noto_Serif_Georgian } from "next/font/google";

import { Providers } from "@/lib/providers";
import "./globals.css";

/**
 * Noto Sans Georgian, not the scaffold's default.
 *
 * Doc 05 §2.2 makes Georgian the default language, and the font Next scaffolds
 * with is subset to Latin — every Georgian character would fall back to
 * whatever the phone happened to have. Both subsets are loaded because article
 * codes, driver names and order numbers are frequently Latin inside otherwise
 * Georgian text.
 *
 * `next/font` downloads this at build time and serves it from our own origin,
 * which matters twice over here: a warehouse aisle is a bad place to depend on
 * Google being reachable, and the native build has no external request to fail.
 */
const georgian = Noto_Sans_Georgian({
  variable: "--font-sans",
  subsets: ["georgian", "latin"],
  display: "swap",
});

/**
 * The display face, for the one string on each screen a picker is *looking
 * for* rather than reading: the customer's name on an order card, which BR-38
 * has them write on the goods by hand, and the item name on the scan screen.
 *
 * Doc 05 §2.2 makes that functional rather than decorative — "item name ≥ 20 px
 * semibold", glanceable at arm's length in an aisle.
 *
 * **It costs no network.** `next/font` bundles this at build time like the sans
 * above, the service worker caches the shell, and doc 06 §7a ships this app
 * inside Capacitor from `capacitor://localhost` — so the file is in the APK and
 * there is nothing to fetch over warehouse wifi. The cost is install size,
 * paid once, which is why it is two weights and the Georgian and Latin subsets
 * only.
 */
const georgianDisplay = Noto_Serif_Georgian({
  variable: "--font-display",
  subsets: ["georgian", "latin"],
  weight: ["600", "700"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "WMS",
  description: "საწყობის შემგროვებლის აპლიკაცია",
  // Doc 05 §2.1. `app/manifest.ts` emits the file; this is the link that makes
  // a phone offer to install it.
  manifest: "/manifest.webmanifest",
  // iOS ignores the manifest and reads these instead. Not a supported platform
  // — doc 05 §2.1 says Chrome on Android — but two lines is cheaper than the
  // conversation about why it looks wrong on somebody's iPhone.
  appleWebApp: { capable: true, title: "WMS", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Deliberately not `maximumScale: 1`. Locking zoom is the usual reflex for an
  // app that wants to feel native, and it takes pinch-to-zoom away from anyone
  // who needs it — doc 05 §6 sets an accessibility bar that this would fail.
  // The layouts are built large enough that nobody should have to.
  // The logo's black, so the phone's status bar matches the installed app
  // instead of the slate the scaffold shipped with.
  themeColor: "#171717",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // `lang` starts as Georgian and the provider updates it when somebody
    // switches, because hyphenation and screen readers both read it.
    // `data-density="touch"` is doc 05 §2.2 made structural: every shared
    // control sizes itself from here, so the 56 px floor and the 72 px primary
    // action are properties of the application rather than of whether the
    // caller remembered a prop. See the density block in `theme.css`.
    <html
      lang="ka"
      data-density="touch"
      className={`${georgian.variable} ${georgianDisplay.variable} h-full antialiased`}
    >
      <body className="min-h-full bg-neutral-100 text-body-lg text-neutral-900">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
