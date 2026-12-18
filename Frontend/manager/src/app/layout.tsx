import type { Metadata } from "next";
import { Noto_Sans_Georgian, Noto_Serif_Georgian } from "next/font/google";

import { Providers } from "@/lib/providers";
import "./globals.css";

/**
 * Noto Sans Georgian, not the scaffold's default.
 *
 * Doc 05 §2.2 makes Georgian the default language, and the font Next scaffolds
 * with is subset to Latin — every Georgian character would fall back to
 * whatever the operating system happened to have, differing between a manager's
 * Windows desktop and a picker's Android phone, and rendering as boxes where
 * neither had a match. Both subsets are loaded because usernames, article codes
 * and driver names are frequently Latin inside otherwise Georgian text.
 *
 * `next/font` downloads this at build time and serves it from our own origin.
 * That matters twice over: nothing depends on Google being reachable from a
 * warehouse, and the eventual native build has no external requests to fail.
 */
const georgian = Noto_Sans_Georgian({
  variable: "--font-sans",
  subsets: ["georgian", "latin"],
  display: "swap",
});

/**
 * The display face, and the same family so the two cannot disagree about a
 * glyph.
 *
 * Noto Sans Georgian is a pan-script workhorse: exactly right in a 15 px table
 * cell and characterless at 32. It carries every word in both applications and
 * it should — this is the second face, used at two sizes and nowhere else,
 * for the one string on a screen somebody is looking for rather than reading.
 *
 * Two weights, not the full range. A display face that is only ever set at
 * `title` and `display` needs 600 and 700 and nothing between them.
 */
const georgianDisplay = Noto_Serif_Georgian({
  variable: "--font-display",
  subsets: ["georgian", "latin"],
  weight: ["600", "700"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "WMS",
  description: "საწყობის მართვა",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // `lang` starts as Georgian and the provider updates it when somebody
    // switches, because hyphenation and screen readers both read it.
    // `data-density` is what the shared controls size themselves from, so a
    // manager screen gets 36 px and a picker screen gets 56 — one component,
    // decided here rather than by a prop every caller has to remember. See the
    // density block in `theme.css`.
    <html
      lang="ka"
      data-density="compact"
      className={`${georgian.variable} ${georgianDisplay.variable} h-full antialiased`}
    >
      <body className="min-h-full bg-neutral-50 text-body text-neutral-900">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
