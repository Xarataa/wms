import type { MetadataRoute } from "next";

/**
 * A manifest is a route handler underneath, and `output: "export"` refuses to
 * build one without being told it is static — the error names this constant.
 * Nothing here reads a request, so the answer is the same for everybody.
 */
export const dynamic = "force-static";

/**
 * What a phone needs to install this. Doc 05 §2.1, §7.
 *
 * The picker app installs to an Android home screen from the browser, with no
 * store involved — doc 06 §8's route to a store listing is Capacitor, which
 * wraps this same folder of static files and does not replace any of it.
 *
 * Three fields here are functional rather than descriptive:
 *
 * * **`display: "standalone"`** — no browser chrome. The address bar and tab
 *   strip cost about 15% of a phone's height, and doc 05 §2.2 spends that
 *   height on a 72 px primary action sitting in the bottom third.
 * * **`orientation: "portrait"`** — doc 05 §2.1. A picker holds the phone in
 *   one hand with a four-litre bottle in the other; a screen that rotates
 *   because their wrist turned is a screen they have to fight.
 * * **`id`** — pins the installed app's identity. Without it a browser derives
 *   one from `start_url`, and changing that later would install a *second* app
 *   beside the first rather than updating it.
 *
 * `MetadataRoute.Manifest` is a static route, so `output: "export"` emits it as
 * a plain file alongside everything else — nothing runs to serve it.
 */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "WMS",
    short_name: "WMS",
    description: "საწყობის შემგროვებლის აპლიკაცია",
    // The sign-in screen redirects onward, so this lands wherever the picker
    // actually is: their orders if the shift is open, clock-in if it is not.
    start_url: "/",
    scope: "/",
    display: "standalone",
    orientation: "portrait",
    // The logo's black, so the phone's status bar and the splash screen match
    // the app rather than flashing white before it paints.
    theme_color: "#171717",
    background_color: "#171717",
    lang: "ka",
    dir: "ltr",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      // Android crops an icon to the launcher's shape, which can be a circle.
      // Without a maskable variant it crops the plain one and takes the corners
      // of the mark with it.
      {
        src: "/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
