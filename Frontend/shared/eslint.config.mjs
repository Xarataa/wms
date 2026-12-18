import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

import { designTokens } from "./eslint-design-rules.mjs";

/**
 * The same rules the two apps run.
 *
 * `shared` is not a Next.js app, but everything in it is compiled into both,
 * so it has to satisfy the same lint — a rule that fires in `picker` and not
 * here would only surface once a screen imported the offending file.
 *
 * The generated types are excluded because they are output. `api.d.ts` is
 * produced by `openapi-typescript` and any complaint about it belongs upstream.
 */
export default defineConfig([
  ...nextVitals,
  ...nextTs,
  /**
   * The design tokens, with `src/ui/` exempt — doc 08 §3.6.
   *
   * That directory is where the radius, the height and the type scale are
   * decided, so it is the one place allowed to write them out. Exempting it is
   * not a loophole: it is the difference between a system and a convention.
   * The rest of `shared` is a caller like any screen.
   */
  designTokens({ ignores: ["src/ui/**"] }),
  globalIgnores(["src/types/api.d.ts", "node_modules/**"]),
]);
