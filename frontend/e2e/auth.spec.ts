/**
 * The authentication boundary from the browser's side: a browser with no
 * session sees the sign-in screen and nothing of the app; a wrong password is
 * refused with the API's own message; the right one opens the app (the SPA
 * fetched its CSRF token, so a cookie-borne write works); signing out lands
 * back on the sign-in screen and the session it revoked no longer opens the app.
 *
 * Runs in its own signed-out browser (the storage state the other specs reuse
 * is deliberately not loaded), so the shared session is never signed out.
 */
import { expect, test } from "@playwright/test";

import { ADMIN_LOGIN_NAME, ADMIN_PASSWORD, apiContext } from "./api";

test.use({ storageState: { cookies: [], origins: [] } });

const TOKEN = `E2E auth token ${Date.now().toString(36)}`;

test("a signed-out browser must sign in, and sign out really ends the session", async ({
  page,
}) => {
  await page.goto("/");
  const signIn = page.getByRole("heading", { name: "Sign in" });
  await expect(signIn).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings" })).toHaveCount(0);

  // The wrong password, from the keyboard: refused, still on the sign-in
  // screen, and the keyboard still on Sign in (it waited with it).
  await page.getByLabel("Sign-in name").fill(ADMIN_LOGIN_NAME);
  await page.getByLabel("Password").fill(`${ADMIN_PASSWORD}-wrong`);
  const submit = page.getByRole("button", { name: "Sign in" });
  await submit.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("That sign-in name or password isn't right.");
  await expect(signIn).toBeVisible();
  await expect(submit).toBeFocused();

  // The failure budget: one failure shuts the gate for a second, during which
  // the right password would be refused too. Wait it out rather than race it.
  await page.waitForTimeout(1_500);

  await page.getByLabel("Password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  // The top bar says who is signed in, as the server lowercased the name.
  await expect(page.getByTestId("identity")).toHaveText(ADMIN_LOGIN_NAME.toLowerCase());

  // A cookie-borne write through the SPA: the session works, CSRF token and all.
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("link", { name: "Access tokens" }).click();
  await page.getByLabel("Name").fill(TOKEN);
  await page.getByRole("button", { name: "Create token" }).click();
  await expect(page.getByTestId("minted-token")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(signIn).toBeVisible();

  // The revocation held: a reload does not quietly resume the old session.
  await page.reload();
  await expect(signIn).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});

/**
 * A sign-in name pasted with whitespace around it is judged as the service
 * judges it: trimmed first, then held to its 64 characters (#21). Padded to 65
 * characters here, so a field that cut at 64 before the trim (the old
 * `maxLength`) would send a different name and be refused.
 */
test("a sign-in name pasted with whitespace past 64 characters signs in", async ({ page }) => {
  const pasted = `${" ".repeat(65 - ADMIN_LOGIN_NAME.length)}${ADMIN_LOGIN_NAME}`;
  expect(pasted.length).toBe(65);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Sign-in name").fill(pasted);
  await expect(page.getByLabel("Sign-in name")).toHaveValue(pasted);
  await page.getByLabel("Password").fill(ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByTestId("identity")).toHaveText(ADMIN_LOGIN_NAME.toLowerCase());

  // Leave no session behind.
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test.afterAll("revoke the token this run minted", async () => {
  const api = await apiContext();
  const tokens = (await (await api.get("/auth/tokens")).json()) as { id: string; name: string }[];
  const token = tokens.find((row) => row.name === TOKEN);
  if (token) await api.delete(`/auth/tokens/${token.id}`);
  await api.dispose();
});
