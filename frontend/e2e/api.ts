/**
 * The credential the e2e suite runs under.
 *
 * Every route but the session bootstrap wants a signed-in principal, so the
 * suite signs in once (`auth.setup.ts`, the `setup` project every other project
 * depends on) and reuses that session two ways:
 *
 * - **browser contexts** load `STORAGE_STATE` (the session cookie on the SPA's
 *   own host); the SPA then fetches its own CSRF token from `GET /auth/session`
 *   exactly as it does for a real sign-in;
 * - **the specs' own API calls** go through `apiContext()`, which attaches the
 *   same cookie plus the two things a cookie-borne write owes: an `Origin` and
 *   the session-bound `X-CSRF-Token`.
 *
 * Both files live under `e2e/.auth/` (gitignored) and are rewritten by every run.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { request, type APIRequestContext } from "@playwright/test";

import { API_PORT, WEB_PORT } from "../devPorts";

/** The API, spoken to directly (the dev server proxies `/api/*` here). */
export const API = `http://127.0.0.1:${API_PORT}`;
/** The SPA: the origin whose cookie jar the browser contexts reuse. */
export const APP = `http://localhost:${WEB_PORT}`;

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const AUTH_DIR = path.join(HERE, ".auth");
export const STORAGE_STATE = path.join(AUTH_DIR, "admin.json");
export const API_CREDENTIALS = path.join(AUTH_DIR, "api.json");

/** The administrator the suite signs in as. A fresh (unclaimed) instance is
 *  claimed with these by `auth.setup.ts`; an instance somebody already claimed
 *  (a developer's own dev database) must be told its credentials here, because
 *  the suite will not overwrite a credential it did not create. */
export const ADMIN_LOGIN_NAME = process.env.E2E_LOGIN_NAME ?? "e2e-admin";
export const ADMIN_PASSWORD = process.env.E2E_PASSWORD ?? "e2e-admin-password";
/** The reference currency the claim chooses: a first claim names one, and
 *  nothing defaults it (#58). Unused on an instance somebody already claimed. */
export const ADMIN_REFERENCE_CURRENCY = process.env.E2E_REFERENCE_CURRENCY ?? "AUD";

export type ApiCredentials = {
  /** `name=value` of the session cookie, whichever name the scheme selected. */
  cookie: string;
  /** From the login response for that session. */
  csrfToken: string;
};

export function readApiCredentials(): ApiCredentials {
  try {
    return JSON.parse(fs.readFileSync(API_CREDENTIALS, "utf8")) as ApiCredentials;
  } catch (err) {
    throw new Error(
      `No e2e session at ${API_CREDENTIALS}: the "setup" project (auth.setup.ts) ` +
        `writes it and every other project depends on it. Run the full suite, or ` +
        `\`npx playwright test --project=setup\` first. (${String(err)})`,
    );
  }
}

/** An API client signed in as the suite's administrator, for a spec's own
 *  reads, seeding and cleanup. Dispose it when done. */
export async function apiContext(): Promise<APIRequestContext> {
  const { cookie, csrfToken } = readApiCredentials();
  return request.newContext({
    baseURL: API,
    extraHTTPHeaders: {
      Cookie: cookie,
      // A cookie-borne unsafe request that says nowhere it came from is
      // refused; the API's own origin passes the same-origin rule.
      Origin: API,
      "X-CSRF-Token": csrfToken,
    },
  });
}
