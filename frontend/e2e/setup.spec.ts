/**
 * The setup form's wiring (#22): the screen an unclaimed instance shows, driven
 * in a real browser with every row of the shared fixtures the service and the
 * browser's checks are both held to.
 *
 * - A sign-in name or a password the service refuses shows its message on its
 *   own field, and the form sends nothing.
 * - A name the service accepts is sent as the service stores it, and a password
 *   exactly as typed.
 * - The reference currency starts empty, whatever the browser's locale, and the
 *   form sends nothing until one is chosen (#58). It offers the browser's own
 *   list; where the browser has none the code is typed, and that field is driven
 *   with every row of the currency fixture.
 *
 * The fixtures tie the service to the checks (`test_login_name_fixture.py`,
 * `test_password_fixture.py`, `test_reference_currency_fixture.py`) and the
 * checks to their rules (vitest). This spec is the last link: that the form
 * calls the checks and sends what they judged.
 *
 * Nothing here claims the instance. The page is told the instance is unclaimed
 * (the real session answer with its `state` replaced), and `POST /auth/setup`
 * is answered in the page with the service's refusal for a claimed instance, so
 * the request is read and never reaches the API. The real setup token is only
 * ever in the API's log, and the rest of the suite needs the instance the
 * `setup` project claimed (`auth.setup.ts`). The real claim through this form
 * is `first-claim.spec.ts`'s, on an API and a database of its own.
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
type CurrencyRow = { code: string; canonical: string | null; why: string };

const NAMES = readJson<{ names: NameRow[] }>("lib/__fixtures__/login-names.json").names;
const PASSWORDS = readJson<{ passwords: PasswordRow[] }>("lib/__fixtures__/passwords.json")
  .passwords;
const CURRENCIES = readJson<{ currencies: CurrencyRow[] }>(
  "lib/__fixtures__/reference-currencies.json",
).currencies;
const CATALOGUE = readJson<{
  validation: { loginNameInvalid: string };
  api: { auth: Record<string, string>; settings: Record<string, string> };
}>("i18n/catalogues/en-AU.json");

/** What the screen shows under each field, from the canonical catalogue with
 *  the service's limits written in as literals. */
const NAME_REFUSED = CATALOGUE.validation.loginNameInvalid;
const PASSWORD_MESSAGES: Record<string, string> = {
  "auth.password_too_short": CATALOGUE.api.auth.password_too_short.replace("{{min}}", "12"),
  "auth.password_too_long": CATALOGUE.api.auth.password_too_long.replace("{{max}}", "1024"),
};

const CURRENCY_REQUIRED = CATALOGUE.api.settings.reference_currency_required;
const CURRENCY_INVALID = CATALOGUE.api.settings.reference_currency_invalid;

/** Not a real setup token: the request never reaches the API. */
const TOKEN = "e2e-setup-token-never-sent";
const NAME = "e2e-setup";
const PASSWORD = "e2e-setup-password";
/** The currency the rows about a name or a password choose. */
const CURRENCY = "NZD";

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
    // No administrator at all: the claim is a first claim, which chooses the currency.
    first_claim: true,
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

type Values = {
  name: string;
  password: string;
  /** The currency to choose from the list. `null` leaves the field as the page
   *  loaded it; `typed` fills the text field a browser with no list shows. */
  currency?: string | null;
  typed?: string;
};

/** Fill the form and press Create administrator. */
async function submit(page: Page, values: Values) {
  await field(page, "Setup token").locator("input").fill(TOKEN);
  await field(page, "Sign-in name").locator("input").fill(values.name);
  await field(page, "Password").locator("input").fill(values.password);
  await field(page, "Confirm password").locator("input").fill(values.password);
  if (values.typed !== undefined) {
    await field(page, "Reference currency").locator("input").fill(values.typed);
  } else if (values.currency !== null) {
    await field(page, "Reference currency")
      .locator("select")
      .selectOption(values.currency ?? CURRENCY);
  }
  await page.getByRole("button", { name: "Create administrator" }).click();
}

/** Submit a value the service refuses: its message appears on its own field,
 *  and no setup request is made. */
async function expectRefused(
  page: Page,
  sent: Request[],
  values: Values,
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
  values: Values,
  body: { token: string; login_name: string; password: string; reference_currency: string },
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

/** The setup screen's sentence about the administrator (#103), as literals: the
 *  page says one, and never the other. */
const NO_ADMINISTRATOR = /has no administrator yet\./;
const WAITING_TO_BE_BOUND =
  /has an administrator waiting to be bound to an account at your identity provider\./;

async function expectIntro(page: Page, shown: RegExp, hidden: RegExp) {
  await expect(page.getByText(shown)).toBeVisible();
  await expect(page.getByText(hidden)).toHaveCount(0);
}

test("in local mode the setup screen says the instance has no administrator yet", async ({
  page,
}) => {
  await stubSetup(page);
  await openSetupScreen(page);
  await expectIntro(page, NO_ADMINISTRATOR, WAITING_TO_BE_BOUND);
});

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
          { token: TOKEN, login_name: row.canonical, password: PASSWORD, reference_currency: CURRENCY },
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
          { token: TOKEN, login_name: NAME, password: row.password, reference_currency: CURRENCY },
        );
      }
    });
  }
});

test.describe("the reference currency, whatever the browser's locale", () => {
  // A locale whose own currency a guess would pick: nothing may be chosen for it.
  for (const locale of ["en-AU", "de-DE", "ja-JP"]) {
    test.describe(locale, () => {
      test.use({ locale });

      test("starts empty, is required, and is sent as chosen", async ({ page }) => {
        const { sent } = await stubSetup(page);
        await openSetupScreen(page);
        const select = field(page, "Reference currency").locator("select");
        // Nothing is chosen for anyone: the empty option is the selected one.
        await expect(select).toHaveValue("");
        await expect(select.locator("option:checked")).toHaveText("Choose a currency…");
        const offered = await select
          .locator("option")
          .evaluateAll((options) => options.map((option) => (option as HTMLOptionElement).value));
        expect(offered[0]).toBe("");
        expect(offered.length).toBeGreaterThan(100);
        for (const code of ["AUD", "EUR", "JPY", "USD"]) expect(offered).toContain(code);

        await expectRefused(
          page,
          sent,
          { name: NAME, password: PASSWORD, currency: null },
          "Reference currency",
          CURRENCY_REQUIRED,
        );
        for (const code of ["EUR", "JPY"]) {
          await expectSent(
            page,
            sent,
            { name: NAME, password: PASSWORD, currency: code },
            { token: TOKEN, login_name: NAME, password: PASSWORD, reference_currency: code },
          );
        }
      });
    });
  }
});

test("a browser with no currency list takes the code as text, and checks every row in the fixture", async ({
  page,
}) => {
  test.slow();
  expect(CURRENCIES.filter((row) => row.canonical === null).length).toBeGreaterThan(0);
  expect(CURRENCIES.filter((row) => row.canonical !== null && row.canonical !== row.code).length)
    .toBeGreaterThan(0);

  // As a browser without `Intl.supportedValuesOf("currency")` answers.
  await page.addInitScript(() => {
    Intl.supportedValuesOf = () => {
      throw new RangeError("Invalid key : currency");
    };
  });
  const { sent } = await stubSetup(page);
  for (const row of CURRENCIES) {
    await test.step(`${label(row.code)}: ${row.why}`, async () => {
      if (row.canonical === null) {
        await expectRefused(
          page,
          sent,
          { name: NAME, password: PASSWORD, typed: row.code },
          "Reference currency",
          // The fixture's blank rows are blank to JavaScript's trim as well.
          row.code.trim() === "" ? CURRENCY_REQUIRED : CURRENCY_INVALID,
        );
      } else {
        await expectSent(
          page,
          sent,
          { name: NAME, password: PASSWORD, typed: row.code },
          {
            token: TOKEN,
            login_name: NAME,
            password: PASSWORD,
            reference_currency: row.canonical,
          },
        );
      }
    });
  }
});

/** OIDC mode's setup screen, told what kind of `unclaimed` this is. The start
 *  request is recorded and answered in the page with the service's refusal for
 *  an unreachable provider, so the browser never leaves for one. */
async function stubOidcSetup(page: Page, firstClaim: boolean): Promise<{ sent: unknown[] }> {
  const sent: unknown[] = [];
  const real = await page.request.get("/api/auth/session");
  expect(real.status(), await real.text()).toBe(200);
  const session = {
    ...((await real.json()) as Record<string, unknown>),
    state: "unclaimed",
    auth_mode: "oidc",
    oidc_issuer: "https://id.example.com",
    first_claim: firstClaim,
    csrf_token: null,
    login_name: null,
    display_name: null,
  };
  await page.route("**/api/auth/session", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await route.fulfill({ json: session });
  });
  await page.route("**/api/auth/oidc/start", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    sent.push(route.request().postDataJSON());
    await route.fulfill({
      status: 503,
      json: {
        detail: "The identity provider can't be reached right now. Try again shortly.",
        code: "auth.oidc_provider_unavailable",
        params: {},
      },
    });
  });
  return { sent };
}

test("in OIDC mode a first claim chooses the currency, and it is sent with the setup token", async ({
  page,
}) => {
  const { sent } = await stubOidcSetup(page, true);
  await openSetupScreen(page);
  // Nobody has claimed: the sign-in creates the first administrator.
  await expectIntro(page, NO_ADMINISTRATOR, WAITING_TO_BE_BOUND);
  await expect(page.getByText(/becomes the administrator\./)).toBeVisible();
  const select = field(page, "Reference currency").locator("select");
  await expect(select).toHaveValue("");
  const start = page.getByRole("button", { name: /^Continue with / });

  // None chosen: refused on the field, and no sign-in is started.
  await field(page, "Setup token").locator("input").fill(TOKEN);
  await start.click();
  await expect(
    field(page, "Reference currency").getByText(CURRENCY_REQUIRED, { exact: true }),
  ).toBeVisible();
  expect(sent).toEqual([]);

  await select.selectOption("EUR");
  await start.click();
  await expect(page.getByRole("alert")).toBeVisible();
  expect(sent).toEqual([{ setup_token: TOKEN, reference_currency: "EUR" }]);
});

test("in OIDC mode binding an administrator who already exists asks for no currency", async ({
  page,
}) => {
  const { sent } = await stubOidcSetup(page, false);
  await openSetupScreen(page);
  // An administrator exists, unbound (a switch from local mode, or a rebind): the
  // page does not say it is gone (#103).
  await expectIntro(page, WAITING_TO_BE_BOUND, NO_ADMINISTRATOR);
  await expect(page.getByText(/is bound to that administrator\./)).toBeVisible();
  await expect(field(page, "Setup token")).toBeVisible();
  await expect(field(page, "Reference currency")).toHaveCount(0);
  await field(page, "Setup token").locator("input").fill(TOKEN);
  await page.getByRole("button", { name: /^Continue with / }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  expect(sent).toEqual([{ setup_token: TOKEN }]);
});
