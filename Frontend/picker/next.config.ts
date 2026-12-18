import type { NextConfig } from "next";

/**
 * Picker PWA. Doc 05 §2, doc 02 §11.
 *
 * `output: "export"` produces plain files that Caddy serves alongside the API,
 * with no Node process on the VM. Doc 02 §2 keeps the machine to as few moving
 * parts as possible, and there is nothing for a server to render here anyway:
 * every screen is behind a login and reads live data from Django in the
 * browser.
 *
 * What that costs, and why neither cost matters here:
 *
 * - **No dynamic route segments.** A static export can only emit pages it can
 *   name at build time, and order ids are not knowable then. So a single order
 *   is `/orders?id=10002`, not `/orders/10002`. Nobody bookmarks a warehouse
 *   order.
 * - **No rewrites.** In development the app therefore calls Django directly at
 *   its own address, which is why `config/settings/dev.py` lists these ports.
 *   In production Caddy serves both from one origin and the question does not
 *   arise.
 */
const nextConfig: NextConfig = {
  output: "export",

  // Emits `orders/index.html` rather than `orders.html`, which is what a plain
  // file server resolves correctly for a URL like `/orders/`.
  trailingSlash: true,

  // The default loader optimises images through a server that does not exist
  // here. There are no content images in this app regardless — the only images
  // are flawed-goods photos, and those stream from Django through a guarded
  // view (doc 02 §5.8).
  images: { unoptimized: true },

  // Doc 02 section 3.4: a field renamed on the server must break this build,
  // not fail silently in an aisle. `next build` type-checks across the
  // workspace, including `@wms/shared`, so a changed response type stops the
  // build here. Next 16 no longer accepts an `eslint` key in this file; linting
  // runs as its own `pnpm lint` step.
  typescript: { ignoreBuildErrors: false },

  transpilePackages: ["@wms/shared"],
};

export default nextConfig;
