/**
 * End-to-end test of the player (PRD 10.2: one Playwright smoke test), run with `npm run e2e`.
 *
 * It needs a render of the reference story with the fake engine. From the repository root:
 *   uv run --project engine immerscore --engine fake render stories/ep00-la-crue
 * The web server below then copies it to public/dev-story (`npm run dev:story`), builds the app
 * with NEXT_PUBLIC_E2E=1 and starts it on port 3100 with an EVAL token and no DATABASE_URL.
 *
 * Chromium: the one installed by `npx playwright install chromium`, or /opt/pw-browsers/chromium
 * when that path exists (the build machine of this repository has it preinstalled).
 */

import { existsSync } from "node:fs";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";
import { E2E_BASE_URL, E2E_PORT, E2E_TESTER, E2E_TOKEN, STORY_ID } from "./e2e/settings";

const render = path.resolve(__dirname, "..", "dist", STORY_ID, "manifest.json");
if (!existsSync(render)) {
  throw new Error(
    `No render of ${STORY_ID} in dist/. From the repository root, run: uv run --project engine immerscore --engine fake render stories/${STORY_ID}`,
  );
}

const LOCAL_CHROMIUM = "/opt/pw-browsers/chromium";

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: E2E_BASE_URL,
    // The size of a common phone (iPhone 12 to 15): the screens are designed for it.
    viewport: { width: 390, height: 844 },
    locale: "fr-FR",
    trace: "retain-on-failure",
    launchOptions: existsSync(LOCAL_CHROMIUM) ? { executablePath: LOCAL_CHROMIUM } : {},
  },
  webServer: {
    command: "npm run dev:story && next build && next start --hostname 127.0.0.1 --port " + E2E_PORT,
    url: `${E2E_BASE_URL}/test/${E2E_TOKEN}`,
    timeout: 300_000,
    reuseExistingServer: false,
    stdout: "pipe",
    env: {
      NEXT_PUBLIC_E2E: "1",
      TEST_TOKENS: JSON.stringify({ [E2E_TOKEN]: E2E_TESTER }),
      TEST_PHASE: "1",
      STORY_BASE_URL: "/dev-story",
      STORY_ID,
      DATABASE_URL: "",
    },
  },
});
