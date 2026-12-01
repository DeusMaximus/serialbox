/**
 * Personal access tokens through the real UI: mint one under Settings →
 * Access tokens, read it off the one-time panel, use it as a bearer against
 * the API (a read token reads and cannot write), see it in the list by prefix
 * only, revoke it, and watch the bearer stop working.
 *
 * Leaves the revoked rows behind on purpose: nothing deletes a token row.
 */
import { expect, request, test } from "@playwright/test";

import { API, apiContext } from "./api";

test("an access token is shown once, works as a bearer, and revocation ends it", async ({
  page,
}) => {
  const name = `E2E token ${Date.now()}`;
  await page.goto("/settings/tokens");
  await expect(page.getByRole("heading", { level: 2, name: "Access tokens" })).toBeVisible();

  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Access").selectOption("read");
  await page.getByRole("button", { name: "Create token" }).click();

  const token = (await page.getByTestId("minted-token").textContent())?.trim() ?? "";
  expect(token).toMatch(/^ptk_[0-9a-f]{12}_[A-Za-z0-9_-]+$/);

  // The bearer authenticates the API on its own: no cookie, no CSRF token.
  // A read grant reads, and cannot write.
  const bearer = await request.newContext({
    baseURL: API,
    extraHTTPHeaders: { Authorization: `Bearer ${token}` },
  });
  expect((await bearer.get("/settings")).status()).toBe(200);
  const refused = await bearer.patch("/settings", { data: { date_style: "long" } });
  expect(refused.status()).toBe(403);
  expect(((await refused.json()) as { code: string }).code).toBe("auth.forbidden");

  // Dismissed, the secret is gone from the page; the list shows the row by
  // its public prefix and its grant.
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByTestId("minted-token")).toHaveCount(0);
  const row = page.getByTestId("token-row").filter({ hasText: name });
  await expect(row).toBeVisible();
  await expect(row).toContainText("Read-only");
  await expect(row).not.toContainText("sensitive fields");
  await expect(row).toContainText(`ptk_${token.split("_")[1]}_…`);
  await expect(page.getByText(token)).toHaveCount(0);

  // Revoke (the confirm is accepted) and the bearer is refused at once.
  page.once("dialog", (dialog) => dialog.accept());
  await row.getByRole("button", { name: "Revoke" }).click();
  await expect(row).toContainText("Revoked");
  const afterwards = await bearer.get("/settings");
  expect(afterwards.status()).toBe(401);
  expect(((await afterwards.json()) as { code: string }).code).toBe("auth.bearer_invalid");
  await bearer.dispose();
});

test("the form mints read + write + sensitive as the scopes it names", async ({ page }) => {
  const api = await apiContext();
  const name = `E2E scoped token ${Date.now()}`;
  try {
    await page.goto("/settings/tokens");
    await page.getByLabel("Name").fill(name);
    await page.getByLabel("Access").selectOption("write");
    await page.getByLabel("Include sensitive fields").check();
    await page.getByRole("button", { name: "Create token" }).click();
    await expect(page.getByTestId("minted-token")).toBeVisible();
    await page.getByRole("button", { name: "Done" }).click();

    const row = page.getByTestId("token-row").filter({ hasText: name });
    await expect(row).toContainText("Read & write · sensitive fields");
    const tokens = (await (await api.get("/auth/tokens")).json()) as {
      name: string;
      scopes: string[];
    }[];
    expect(tokens.find((token) => token.name === name)?.scopes.sort()).toEqual([
      "read",
      "sensitive",
      "write",
    ]);
  } finally {
    const tokens = (await (await api.get("/auth/tokens")).json()) as { id: string; name: string }[];
    const minted = tokens.find((token) => token.name === name);
    if (minted) await api.delete(`/auth/tokens/${minted.id}`);
    await api.dispose();
  }
});

/**
 * A token name pasted with whitespace around it, at the 100-character limit
 * once trimmed, is submitted and stored whole (#21). A field that cut at 100
 * before the trim (the old `maxLength`) would store a shorter name.
 */
test("a token name pasted with whitespace at the limit is stored whole", async ({ page }) => {
  const api = await apiContext();
  const stem = `E2E limit ${Date.now()} `;
  const name = stem.padEnd(100, "x");
  expect(name.length).toBe(100);
  try {
    await page.goto("/settings/tokens");
    await page.getByLabel("Name").fill(`  ${name}  `);
    await expect(page.getByLabel("Name")).toHaveValue(`  ${name}  `);
    await page.getByRole("button", { name: "Create token" }).click();
    await expect(page.getByTestId("minted-token")).toBeVisible();
    // On the one-time panel and in the list, whole.
    await expect(page.getByText(name, { exact: true })).toHaveCount(2);

    const tokens = (await (await api.get("/auth/tokens")).json()) as { name: string }[];
    const stored = tokens.filter((token) => token.name.startsWith(stem));
    expect(stored.map((token) => token.name)).toEqual([name]);
  } finally {
    const tokens = (await (await api.get("/auth/tokens")).json()) as { id: string; name: string }[];
    for (const token of tokens.filter((row) => row.name.startsWith(stem))) {
      await api.delete(`/auth/tokens/${token.id}`);
    }
    await api.dispose();
  }
});

/**
 * A token row at its widest (every date set, and a revoked neighbour whose
 * name is one unbroken word) stays inside the page from the narrowest phone
 * up: Revoke is on screen and nothing scrolls sideways.
 */
test("token rows fit the page from 320 px up", async ({ page }) => {
  const api = await apiContext();
  const stamp = Date.now();
  const live = `E2E wide token ${stamp} for the desktop on the laptop`;
  const dead = `E2E-${stamp}-${"x".repeat(60)}`;
  const mint = async (name: string, expiresAt?: string) => {
    const resp = await api.post("/auth/tokens", {
      data: {
        name,
        scopes: ["read", "write", "sensitive"],
        ...(expiresAt ? { expires_at: expiresAt } : {}),
      },
    });
    expect(resp.ok(), await resp.text()).toBeTruthy();
    return (await resp.json()) as { id: string; token: string };
  };
  const liveToken = await mint(live, new Date(stamp + 30 * 86_400_000).toISOString());
  const deadToken = await mint(dead);
  try {
    // One request on the live token, so its row carries a last-use date.
    const bearer = await request.newContext({
      baseURL: API,
      extraHTTPHeaders: { Authorization: `Bearer ${liveToken.token}` },
    });
    expect((await bearer.get("/settings")).status()).toBe(200);
    await bearer.dispose();
    expect((await api.delete(`/auth/tokens/${deadToken.id}`)).status()).toBe(204);

    for (const width of [320, 390, 768, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/settings/tokens");
      const liveRow = page.getByTestId("token-row").filter({ hasText: live });
      await expect(liveRow).toBeVisible();
      await expect(liveRow).not.toContainText("Last used: Never");
      await expect(page.getByTestId("token-row").filter({ hasText: dead })).toContainText("Revoked");

      const revoke = liveRow.getByRole("button", { name: "Revoke" });
      await expect(revoke).toBeVisible();
      const button = (await revoke.boundingBox())!;
      expect(button.x + button.width, `${width}px: Revoke past the viewport`).toBeLessThanOrEqual(
        width,
      );
      const pageOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(pageOverflow, `${width}px: horizontal page overflow`).toBe(0);
    }
  } finally {
    await api.delete(`/auth/tokens/${liveToken.id}`);
    await api.dispose();
  }
});
