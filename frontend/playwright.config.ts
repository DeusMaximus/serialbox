import { defineConfig } from "@playwright/test";

import { API_PORT, WEB_PORT } from "./devPorts";
import { STORAGE_STATE } from "./e2e/api";

// E2E runs against the dev stack (backend :8000 + Vite :5173, or the pair
// DEV_API_PORT and DEV_WEB_PORT name, devPorts.ts), reusing servers that are
// already up on those ports. Specs create uniquely-named records and clean up
// after themselves through the API, so the dev database is left as it was found.
const CI = !!process.env.CI;

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  fullyParallel: false,
  // One worker on CI: `fullyParallel: false` only serialises *within* a file,
  // and the spec files otherwise run at once against a single database and a
  // single API process.
  workers: CI ? 1 : undefined,
  // A retry on CI so a slow save reports as flaky rather than red. Locally a
  // failure stays a failure.
  retries: CI ? 1 : 0,
  // The HTML report is what makes an upload worth doing: it embeds the trace.
  reporter: CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    // Only on the retry, so the ordinary green run pays nothing.
    trace: "on-first-retry",
  },
  // `setup` signs in once (e2e/auth.setup.ts) and the other projects reuse its
  // session: browser contexts through storageState, the specs' own API calls
  // through e2e/api.ts.
  //
  // settings.spec.ts flips the instance settings row, the one piece of state
  // every spec shares (every date on every page is written with it), so it runs
  // in a project of its own, after `app`. A project dependency is the only
  // cross-file ordering Playwright offers; the trade is that a failure in
  // `app` skips `settings` for that run.
  //
  // `first-claim` claims an empty instance through the real setup form (#90).
  // It brings its own database, API and Vite (e2e/first-claim.spec.ts) and
  // never touches the instance `setup` claimed, so it depends on nothing and
  // nothing depends on it: it may run before, after or beside every other
  // project.
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    { name: "first-claim", testMatch: /first-claim\.spec\.ts/ },
    {
      name: "app",
      testIgnore: /(settings|first-claim)\.spec\.ts/,
      dependencies: ["setup"],
      use: { storageState: STORAGE_STATE },
    },
    {
      name: "settings",
      testMatch: /settings\.spec\.ts/,
      dependencies: ["app"],
      use: { storageState: STORAGE_STATE },
    },
  ],
  webServer: [
    {
      command: `uv run python -m app.launch app.main:app --host 127.0.0.1 --port ${API_PORT} --no-proxy-headers`,
      cwd: "../backend",
      url: `http://127.0.0.1:${API_PORT}/healthz`,
      reuseExistingServer: true,
      timeout: 30_000,
    },
    {
      // Vite reads the same variable from the environment this process hands it.
      command: "npm run dev",
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: true,
      timeout: 30_000,
    },
  ],
});
