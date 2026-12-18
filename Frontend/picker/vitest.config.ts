import { defineConfig } from "vitest/config";

/**
 * The picker app's own tests.
 *
 * `shared/` has had a suite from the start; this one exists because BR-72 lives
 * here and doc 06 §1 listed it as one of only two rules with no test named for
 * it. Node rather than a DOM environment: the logic worth testing here is
 * arithmetic over barcodes and timestamps, and the screens are covered by
 * driving them against a running backend (doc 06 §11).
 */
export default defineConfig({
  test: {
    globals: true,
    environment: "node",
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
  },
});
