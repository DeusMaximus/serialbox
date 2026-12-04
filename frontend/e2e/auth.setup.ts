/**
 * The `setup` project: make sure the instance has an administrator whose
 * sign-in name and password the suite knows, sign in as them once, and leave
 * the session where the other projects pick it up (`api.ts`).
 *
 * An **unclaimed** instance (CI's fresh database) is claimed here through the
 * host-side recovery command, the one way in that needs no setup token from a
 * log line. A **claimed** instance is only ever signed into: if the suite's
 * credentials are not its administrator's, the run stops with the two ways
 * out, rather than resetting a credential the suite did not create.
 *
 * The recovery command and not the setup form: the API this project speaks to
 * may be one Playwright reused rather than started, and then its token was
 * printed to a process this run cannot read. The form's real claim is
 * `first-claim.spec.ts`'s, against an API it starts itself (#90).
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test as setup } from "@playwright/test";

import {
  ADMIN_LOGIN_NAME,
  ADMIN_PASSWORD,
  ADMIN_REFERENCE_CURRENCY,
  API,
  API_CREDENTIALS,
  APP,
  AUTH_DIR,
  STORAGE_STATE,
} from "./api";

const BACKEND = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "backend");

setup("claim the instance (if unclaimed) and sign in", async ({ request }) => {
  const state = (await (await request.get(`${API}/auth/session`)).json()) as { state: string };

  if (state.state === "unclaimed") {
    // Same config path as the API the suite runs against: the repo-root .env,
    // overridden by DATABASE_URL when a recipe sets one.
    execFileSync(
      "uv",
      [
        "run",
        "python",
        "-m",
        "app.auth.recovery",
        "reset-password",
        "--login-name",
        ADMIN_LOGIN_NAME,
        "--reference-currency",
        ADMIN_REFERENCE_CURRENCY,
        "--password-stdin",
      ],
      { cwd: BACKEND, input: `${ADMIN_PASSWORD}\n`, stdio: ["pipe", "inherit", "inherit"] },
    );
  }

  // Through the dev proxy, so the cookie is set for the SPA's own host and the
  // browser contexts that load STORAGE_STATE send it without any remapping.
  const login = await request.post(`${APP}/api/auth/login`, {
    data: { login_name: ADMIN_LOGIN_NAME, password: ADMIN_PASSWORD },
    headers: { Origin: APP },
  });
  // Keyed on the envelope's code, not the status: other 403s (a hostile
  // Origin, a CSRF failure) deserve the generic assertion below.
  if (!login.ok()) {
    const body = (await login.json().catch(() => null)) as { code?: string } | null;
    if (body?.code === "auth.login_failed") {
      throw new Error(
        "This instance already has an administrator and E2E_LOGIN_NAME / E2E_PASSWORD are not " +
          "their credentials. Export the right ones, or reset them on the host " +
          "(cd backend && uv run python -m app.auth.recovery reset-password); " +
          "the suite will not overwrite a credential it did not create.",
      );
    }
  }
  expect(login.status(), await login.text()).toBe(200);
  const { state: signedIn, csrf_token: csrfToken } = (await login.json()) as {
    state: string;
    csrf_token: string | null;
  };
  expect(signedIn).toBe("signed_in");
  expect(csrfToken).toBeTruthy();

  fs.mkdirSync(AUTH_DIR, { recursive: true });
  const storage = await request.storageState({ path: STORAGE_STATE });
  const session = storage.cookies.find((cookie) => cookie.name.endsWith("serialbox_session"));
  expect(session, "the login response set no session cookie").toBeTruthy();
  fs.writeFileSync(
    API_CREDENTIALS,
    JSON.stringify({ cookie: `${session!.name}=${session!.value}`, csrfToken }, null, 2),
  );
});
