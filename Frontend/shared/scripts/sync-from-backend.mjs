/**
 * Re-derive both committed artefacts from Django. Doc 02 §3.4, doc 05 §1.
 *
 * Run this after any backend change that touches a serialiser, a URL, a
 * response shape, or `ERROR_CATALOG`, then commit the result alongside that
 * change. `pnpm types:check` is what fails the build when somebody forgets.
 *
 *   pnpm types:sync     # this, then openapi-typescript
 *   pnpm types:check    # verify the committed copies are in step
 */

import { execFileSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SHARED = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const BACKEND = resolve(SHARED, "../../Backend");

const run = (args, what) => {
  try {
    execFileSync("uv", args, { cwd: BACKEND, stdio: "pipe" });
    console.log(`  ${what}`);
  } catch (error) {
    console.error(`\n  Could not ${what} — ${error.message}\n`);
    process.exit(1);
  }
};

run(
  ["run", "manage.py", "spectacular", "--file", join(SHARED, "src/types/openapi.yml")],
  "exported the API contract",
);

run(
  ["run", "manage.py", "export_error_codes", "--file", join(SHARED, "src/types/error-codes.json")],
  "exported the error catalog",
);
