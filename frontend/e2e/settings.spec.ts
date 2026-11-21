/** The Settings page: its sections, the language form, and the rule that every
 * date on screen follows the saved settings row, saved in this session or
 * arriving late on a cold load.
 *
 * This file mutates the instance settings row, the one piece of state every
 * other spec shares, so the config runs it in its own project after
 * everything else (the `settings` project in playwright.config.ts). The
 * original values are restored in afterAll whether the tests pass or not.
 */
import { expect, test, type Page } from "@playwright/test";

import { apiContext } from "./api";

test.describe.configure({ mode: "serial" });

type Settings = { interface_language: string; date_style: string; hour_cycle: string };

let original: Settings;
let version: string;

test.beforeAll("read the instance settings and version", async () => {
  const api = await apiContext();
  original = (await (await api.get("/settings")).json()) as Settings;
  version = ((await (await api.get("/meta")).json()) as { version: string }).version;
  await api.dispose();
});

test.afterAll("restore the instance settings", async () => {
  const api = await apiContext();
  await api.patch("/settings", {
    data: {
      interface_language: original.interface_language,
      date_style: original.date_style,
      hour_cycle: original.hour_cycle,
    },
  });
  await api.dispose();
});

/** Hold every GET to `pattern` until the returned release is called. */
async function holdGets(page: Page, pattern: string): Promise<() => void> {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    await gate;
    await route.continue();
  });
  return release;
}

/** A token minted for its Created date, revoked again by the caller. */
async function mintToken(name: string) {
  const api = await apiContext();
  const minted = await api.post("/auth/tokens", { data: { name, scopes: ["read"] } });
  expect(minted.ok(), await minted.text()).toBeTruthy();
  const token = (await minted.json()) as { id: string; created_at: string };
  return {
    token,
    async revoke() {
      await api.delete(`/auth/tokens/${token.id}`);
      await api.dispose();
    },
  };
}

/** What the browser's own Intl makes of an instant under a date style, in the
 *  browser's own zone, so an assertion names the rendering rather than a
 *  string written down here. */
async function rendered(page: Page, iso: string, dateStyle: string): Promise<string> {
  return page.evaluate(
    ({ iso, dateStyle }) =>
      dateStyle === "locale"
        ? new Date(iso).toLocaleString("en-AU")
        : new Intl.DateTimeFormat("en-AU", {
            dateStyle: dateStyle as Intl.DateTimeFormatOptions["dateStyle"],
            timeStyle: "short",
          }).format(new Date(iso)),
    { iso, dateStyle },
  );
}

test("Settings is in the top bar and its sections navigate", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveURL(/\/settings\/language$/);
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Language & region" })).toBeVisible();

  await page.getByRole("link", { name: "Access tokens" }).click();
  await expect(page).toHaveURL(/\/settings\/tokens$/);
  await expect(page.getByRole("heading", { level: 2, name: "Access tokens" })).toBeVisible();

  await page.getByRole("link", { name: "About" }).click();
  await expect(page).toHaveURL(/\/settings\/about$/);
  await expect(page.getByText(version, { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Home" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Home" })).toBeVisible();
});

test("the language form hydrates from the row and the document carries its metadata", async ({
  page,
}) => {
  await page.goto("/settings/language");
  await expect(page.getByLabel("Interface language")).toHaveValue(original.interface_language);
  await expect(page.getByLabel("Date style")).toHaveValue(original.date_style);
  await expect(page.getByLabel("Hour cycle")).toHaveValue(original.hour_cycle);
  // The Layout effect stamped the resolved language onto the document itself.
  await expect(page.locator("html")).toHaveAttribute("lang", "en-AU");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  // Pristine form: nothing to save yet.
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("saving the date style re-renders visible dates in the same session", async ({ page }) => {
  const api = await apiContext();
  await api.patch("/settings", { data: { date_style: "locale", hour_cycle: "locale" } });
  await api.dispose();
  const name = `e2e-format-${Date.now()}`;
  const { token, revoke } = await mintToken(name);
  try {
    await page.goto("/settings/tokens");
    const row = page.getByTestId("token-row").filter({ hasText: name });
    await expect(row).toContainText(`Created: ${await rendered(page, token.created_at, "locale")}`);

    await page.getByRole("link", { name: "Language & region" }).click();
    await page.getByLabel("Date style").selectOption("long");
    await page.getByLabel("Hour cycle").selectOption("h23");
    // The live draft preview re-renders before anything is saved.
    await expect(page.getByTestId("format-preview")).toContainText("14 March 2026");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("status")).toHaveText("Saved");

    // Same SPA session, no reload: the token list renders the new shape.
    await page.getByRole("link", { name: "Access tokens" }).click();
    const long = await page.evaluate(
      (iso) =>
        new Intl.DateTimeFormat("en-AU", {
          dateStyle: "long",
          timeStyle: "short",
          hourCycle: "h23",
        }).format(new Date(iso)),
      token.created_at,
    );
    await expect(row).toContainText(`Created: ${long}`);
  } finally {
    await revoke();
  }
});

test("a cold load re-renders once the settings row arrives", async ({ page }) => {
  const api = await apiContext();
  await api.patch("/settings", { data: { date_style: "full", hour_cycle: "locale" } });
  await api.dispose();
  const name = `e2e-coldload-${Date.now()}`;
  const { token, revoke } = await mintToken(name);
  try {
    const boot = await rendered(page, token.created_at, "locale");
    const saved = await rendered(page, token.created_at, "full");
    expect(saved, "the saved style is not the boot one").not.toBe(boot);
    const row = page.getByTestId("token-row").filter({ hasText: name });

    // The tokens first: the row is drawn under the boot defaults while the
    // settings row is held, then the row's arrival alone, with no navigation
    // and no interaction, re-draws it.
    const release = await holdGets(page, "**/api/settings");
    await page.goto("/settings/tokens");
    await expect(row).toContainText(`Created: ${boot}`);
    release();
    await expect(row).toContainText(`Created: ${saved}`);
    await page.unrouteAll();
  } finally {
    await revoke();
  }
});
