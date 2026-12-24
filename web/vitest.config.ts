/**
 * Unit tests (vitest): `npm test`. Pure logic only — flows are covered
 * by the Playwright suites in e2e/.
 *
 * vite is pinned to 7 in devDependencies: with vite 8, npm 10 fails to
 * resolve vitest 4's peer set ("Cannot read properties of null
 * (reading 'edgesOut')").
 */
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Days and times are read by a German clock, on every computer. Another one,
// to see that a page doesn't hang on it: TZ=Pacific/Auckland npx vitest run.
process.env.TZ ??= "Europe/Berlin";

export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    include: ["src/**/*.test.ts", "scripts/**/*.test.mjs"],
    environment: "node",
    restoreMocks: true,
  },
});
