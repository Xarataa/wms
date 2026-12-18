import type { NextConfig } from "next";

/**
 * Manager desktop web. Doc 05 §3.
 *
 * Same static export as the picker — see `picker/next.config.ts` for the full
 * reasoning — with one addition.
 *
 * `basePath: "/manager"` because Caddy serves the picker at the root and the
 * manager under `/manager/`. Every link and asset URL this build emits carries
 * the prefix; Caddy strips it before looking on disk. Without it the manager's
 * JavaScript would be requested from the picker's directory and the app would
 * load a blank page with a 404 in the console.
 */
const nextConfig: NextConfig = {
  output: "export",
  basePath: "/manager",
  trailingSlash: true,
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
