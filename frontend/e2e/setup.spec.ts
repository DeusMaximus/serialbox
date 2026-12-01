/**
 * The setup form's wiring (#22): the screen an unclaimed instance shows, driven
 * in a real browser with every row of the shared fixtures the service and the
 * browser's checks are both held to.
 *
 * - A sign-in name or a password the service refuses shows its message on its
 *   own field, and the form sends nothing.
 * - A name the service accepts is sent as the service stores it, and a password
 *   exactly as typed.
 *
 * The fixtures tie the service to the checks (`test_login_name_fixture.py`,
 * `test_password_fixture.py`) and the checks to their rules (vitest). This spec
 * is the last link: that the form calls the checks and sends what they judged.
 *
 * Nothing here claims the instance. The page is told the instance is unclaimed
 * (the real session answer with its `state` replaced), and `POST /auth/setup`
 * is answered in the page with the service's refusal for a claimed instance, so
 * the request is read and never reaches the API. The real setup token is only
 * ever in the API's log, and the rest of the suite needs the instance the
 * `setup` project claimed (`auth.setup.ts`).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Locator, type Page, type Request } from "@playwright/test";

test.use({ storageState: { cookies: [], origins: [] } });

const SRC = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src");

function readJson<T>(relative: string): T {
  return JSON.parse(fs.readFileSync(path.join(SRC, relative), "utf8")) as T;
}

type NameRow = { name: string; canonical: string | null; why: string };
type PasswordRow = { password: string; code: string | null; why: string };

const NAMES = readJson<{ names: NameRow[] }>("lib/__fixtures__/login-names.json").names;
const PASSWORDS = readJson<{ passwords: PasswordRow[] }>("lib/__fixtures__/passwords.json")
  .passwords;
const CATALOGUE = readJson<{
  validation: { loginNameInvalid: string };
  api: { auth: Record<string, string> };
}>("i18n/catalogues/en-AU.json");

/** What the screen shows under each field, from the canonical catalogue with
 *  the service's limits written in as literals. */
const NAME_REFUSED = CATALOGUE.validation.loginNameInvalid;
const PASSWORD_MESSAGES: Record<string, string> = {
  "auth.password_too_short": CATALOGUE.api.auth.password_too_short.replace("{{min}}", "12"),
  "auth.password_too_long": CATALOGUE.api.auth.password_too_long.replace("{{max}}", "1024"),
};

/** Not a real setup token: the request never reaches the API. */
const TOKEN = "e2e-setup-token-never-sent";
const NAME = "e2e-setup";
const PASSWORD = "e2e-setup-password";

/** The row as a quoted literal with everything outside printable ASCII escaped,
 *  so a step about U+0085 or U+FEFF names it in the report. Long rows are cut
 *  here, never in what is typed. */
function label(value: string): string {
  const escaped = value.replace(
    /[^\x20-\x7e]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`,
  );
  if (escaped.length <= 40) return `"${escaped}"`;
  return `"${escaped.slice(0, 20)}…" (${[...value].length} characters)`;
}

function isSetupPost(request: Request): boolean {
  return request.method() === "POST" && new URL(request.url()).pathname === "/api/auth/setup";
}

/** Tell the page the instance is unclaimed, and record and answer every setup
 *  request in the page. */
async function stubSetup(page: Page): Promise<{ sent: Request[] }> {
  const sent: Request[] = [];
  // The service's own answer, read once, with only the claim state and the
  // signed-in fields replaced; every page load below is answered from it.
  const real = await page.request.get("/api/auth/session");
  expect(real.status(), await real.text()).toBe(200);
  const session = {
    ...((await real.json()) as Record<string, unknown>),
    state: "unclaimed",
    csrf_token: null,
    login_name: null,
    display_name: null,
  };
  await page.route("**/api/auth/session", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await route.fulfill({ json: session });
  });
  await page.route("**/api/auth/setup", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    sent.push(route.request());
    await route.fulfill({
      status: 410,
      json: {
        detail: "This instance already has an administrator. Sign in instead.",
        code: "auth.setup_claimed",
        params: {},
      },
    });
  });
  return { sent };
}

/** A freshly loaded setup screen, so no message or banner from an earlier row
 *  can stand in for this row's. */
async function openSetupScreen(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Set up Serialbox" })).toBeVisible();
}

/** A field by the text its label starts with: the label also holds the hint
 *  and the field's message, and "Password" is inside "Confirm password". */
function field(page: Page, name: string): Locator {
  return page.locator("label").filter({ hasText: new RegExp(`^${name}`) });
}

/** Fill the form and press Create administrator. */
async function submit(page: Page, values: { name: string; password: string }) {
  await field(page, "Setup token").locator("input").fill(TOKEN);
  await field(page, "Sign-in name").locator("input").fill(values.name);
  await field(page, "Password").locator("input").fill(values.password);
  await field(page, "Confirm password").locator("input").fill(values.password);
  await page.getByRole("button", { name: "Create administrator" }).click();
}

/** Submit a value the service refuses: its message appears on its own field,
 *  and no setup request is made. */
async function expectRefused(
  page: Page,
  sent: Request[],
  values: { name: string; password: string },
  fieldName: string,
  message: string,
) {
  await openSetupScreen(page);
  const before = sent.length;
  // Whichever comes first: the message (the check refused, so this submit sends
  // nothing), or a request the form should not have made. Either way the
  // assertions below say which.
  const shown = field(page, fieldName).getByText(message, { exact: true });
  const settled = Promise.race([
    page.waitForRequest(isSetupPost, { timeout: 5_000 }).catch(() => undefined),
    shown.waitFor({ timeout: 5_000 }).catch(() => undefined),
  ]);
  await submit(page, values);
  await settled;
  expect(sent.slice(before).map((request) => request.postDataJSON())).toEqual([]);
  await expect(shown).toBeVisible();
  // The banner is the service's place to speak; the browser's check never uses it.
  await expect(page.getByRole("alert")).toHaveCount(0);
}

/** Submit values the service accepts: exactly one setup request, with this body. */
async function expectSent(
  page: Page,
  sent: Request[],
  values: { name: string; password: string },
  body: { token: string; login_name: string; password: string },
) {
  await openSetupScreen(page);
  const before = sent.length;
  const request = page.waitForRequest(isSetupPost, { timeout: 5_000 });
  await submit(page, values);
  await request;
  // The page shows the (stubbed) service refusal, so the request was answered.
  await expect(page.getByRole("alert")).toHaveText(
    "This instance already has an administrator. Sign in instead.",
  );
  expect(sent.slice(before).map((r) => r.postDataJSON())).toEqual([body]);
}

test("the setup form checks every sign-in name in the fixture, and sends the stored form", async ({
  page,
}) => {
  // One fresh page per row: more than the default 30 seconds on a slow runner.
  test.slow();
  // An empty list would make the loop below a pass, not a failure.
  expect(NAMES.filter((row) => row.canonical === null).length).toBeGreaterThan(0);
  expect(NAMES.filter((row) => row.canonical !== null && row.canonical !== row.name).length)
    .toBeGreaterThan(0);

  const { sent } = await stubSetup(page);
  for (const row of NAMES) {
    await test.step(`${label(row.name)}: ${row.why}`, async () => {
      if (row.canonical === null) {
        await expectRefused(
          page,
          sent,
          { name: row.name, password: PASSWORD },
          "Sign-in name",
          NAME_REFUSED,
        );
      } else {
        await expectSent(
          page,
          sent,
          { name: row.name, password: PASSWORD },
          { token: TOKEN, login_name: row.canonical, password: PASSWORD },
        );
      }
    });
  }
});

test("the setup form checks every password in the fixture, and sends it as typed", async ({
  page,
}) => {
  test.slow();
  expect(PASSWORDS.filter((row) => row.code !== null).length).toBeGreaterThan(0);
  expect(PASSWORDS.filter((row) => row.code === null).length).toBeGreaterThan(0);

  const { sent } = await stubSetup(page);
  for (const row of PASSWORDS) {
    await test.step(`${label(row.password)}: ${row.why}`, async () => {
      if (row.code !== null) {
        const message = PASSWORD_MESSAGES[row.code];
        expect(message, `no message for ${row.code}`).toBeTruthy();
        await expectRefused(
          page,
          sent,
          { name: NAME, password: row.password },
          "Password",
          message,
        );
      } else {
        await expectSent(
          page,
          sent,
          { name: NAME, password: row.password },
          { token: TOKEN, login_name: NAME, password: row.password },
        );
      }
    });
  }
});
