/**
 * What the receipt forms do when the ground moves under them (#265, the
 * briefed round's findings at `9e02377`):
 *
 * - the reference currency changes while a form is open: a conversion typed
 *   under the old one is set aside with a notice, never shown or sent under
 *   the new code (Record order, Add lines, Correct a line);
 * - a write's answer is lost: neither form offers to send it again, because a
 *   second send while the first is on its way records it twice;
 * - an append's answer is lost and another writer's line arrives in its
 *   place: the read-back proves what it can and calls nothing saved that it
 *   can't prove.
 *
 * The reference currency is the API's answer intercepted: the suite's own
 * (AUD) is never changed. A refetch is brought on by moving the page's clock
 * past the query's freshness and telling it the tab is visible again, as a
 * person coming back to the tab would. A lost answer is a 504 fulfilled in
 * place of the API's, so the write is not made, except where the test makes
 * another writer's on purpose.
 */
import { expect, test, type Page, type Request } from "@playwright/test";

import { apiContext } from "./api";

function label(text: string): RegExp {
  return new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
}

/** Answers the reference-currency read with whatever `reference.code` holds. */
async function referenceAs(page: Page): Promise<{ code: string }> {
  const reference = { code: "AUD" };
  await page.route("**/api/tenant-settings", (route) =>
    route.fulfill({ json: { reference_currency: reference.code, supported: true } }),
  );
  return reference;
}

/** The reference currency changes while the form is open, and the page reads it again. */
async function referenceChanges(page: Page, reference: { code: string }, to: string): Promise<void> {
  reference.code = to;
  await page.clock.fastForward(61_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByLabel(label(`Converted, in ${to}`)).first()).toBeVisible();
}

/** Every write the page sends to a receipt, by its body. */
function writes(page: Page): unknown[] {
  const bodies: unknown[] = [];
  page.on("request", (request: Request) => {
    if (/\/api\/acquisitions(\/[^/]+)?$/.test(request.url()) && ["POST", "PATCH"].includes(request.method())) {
      bodies.push(request.postDataJSON());
    }
  });
  return bodies;
}

async function seller(stamp: string) {
  const api = await apiContext();
  const party = await (await api.post("/parties", { data: { name: `E2E Example Depot ${stamp}` } })).json();
  return { api, party };
}

test.describe("a conversion typed before the reference currency changes", () => {
  test("Record order sets it aside and sends none", async ({ page }) => {
    const stamp = `${Date.now()} record`;
    const { api, party } = await seller(stamp);
    try {
      await page.clock.install();
      const reference = await referenceAs(page);
      const sent = writes(page);
      await page.goto("/orders/new");
      await page.getByLabel(label("Currency")).fill("USD");
      await page.getByLabel(/^Seller(?! type)/).selectOption({ label: party.name });
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Line kind")).selectOption("shipping");
      await line.getByLabel(label("Amount, in USD")).fill("10");
      await line.getByLabel(label("Converted, in AUD")).fill("15");
      await expect(line.getByLabel(label("Converted, in AUD"))).toHaveValue("15");

      await referenceChanges(page, reference, "GBP");
      await expect(line.getByLabel(label("Converted, in GBP"))).toHaveValue("");
      await expect(line.getByTestId("stale-snapshot")).toContainText("AUD");
      await expect(line.getByTestId("stale-snapshot")).toContainText("Enter it again in GBP");

      await page.getByRole("button", { name: "Record order" }).click();
      await expect(page.getByRole("heading", { level: 1, name: party.name })).toBeVisible();
      expect(sent).toHaveLength(1);
      expect((sent[0] as { lines: { snapshot?: unknown }[] }).lines[0].snapshot).toBeUndefined();
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });

  test("Add lines sets it aside and sends none", async ({ page }) => {
    const stamp = `${Date.now()} add`;
    const { api, party } = await seller(stamp);
    try {
      const order = await (
        await api.post("/acquisitions", {
          data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "1" }] },
        })
      ).json();
      await page.clock.install();
      const reference = await referenceAs(page);
      const sent = writes(page);
      await page.goto(`/orders/${order.id}`);
      await page.getByRole("link", { name: "Add lines" }).click();
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Line kind")).selectOption("shipping");
      await line.getByLabel(label("Amount, in USD")).fill("10");
      await line.getByLabel(label("Converted, in AUD")).fill("15");
      await expect(line.getByLabel(label("Converted, in AUD"))).toHaveValue("15");

      await referenceChanges(page, reference, "GBP");
      await expect(line.getByLabel(label("Converted, in GBP"))).toHaveValue("");
      await expect(line.getByTestId("stale-snapshot")).toBeVisible();

      await page.getByRole("button", { name: "Add lines" }).click();
      await expect(page.getByRole("heading", { level: 1, name: party.name })).toBeVisible();
      expect(sent).toHaveLength(1);
      expect((sent[0] as { add_lines: { snapshot?: unknown }[] }).add_lines[0].snapshot).toBeUndefined();
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });

  test("Correct a line sets it aside and sends none", async ({ page }) => {
    const stamp = `${Date.now()} correct`;
    const { api, party } = await seller(stamp);
    try {
      const order = await (
        await api.post("/acquisitions", {
          data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "10" }] },
        })
      ).json();
      await page.clock.install();
      const reference = await referenceAs(page);
      const sent = writes(page);
      await page.goto(`/orders/${order.id}`);
      await page.getByRole("link", { name: "Correct line 1" }).click();
      await page.getByLabel(label("Converted, in AUD")).fill("15");
      await expect(page.getByLabel(label("Converted, in AUD"))).toHaveValue("15");

      await referenceChanges(page, reference, "GBP");
      await expect(page.getByLabel(label("Converted, in GBP"))).toHaveValue("");
      await expect(page.getByTestId("stale-snapshot")).toBeVisible();

      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByRole("heading", { level: 1, name: party.name })).toBeVisible();
      // Nothing else was changed, so nothing at all is sent; and never a GBP figure.
      expect(JSON.stringify(sent)).not.toContain("GBP");
      expect(JSON.stringify(sent)).not.toContain("snapshot");
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });
});

test.describe("a write whose answer is lost", () => {
  test("Add lines offers to check again and open the receipt, never to send again", async ({ page }) => {
    const stamp = `${Date.now()} lost append`;
    const { api, party } = await seller(stamp);
    try {
      const order = await (
        await api.post("/acquisitions", {
          data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "1" }] },
        })
      ).json();
      let appends = 0;
      await page.route(`**/api/acquisitions/${order.id}`, (route) => {
        if (route.request().method() !== "PATCH") return route.fallback();
        appends += 1;
        return route.fulfill({ status: 504, body: "Gateway Timeout" });
      });
      await page.goto(`/orders/${order.id}`);
      await page.getByRole("link", { name: "Add lines" }).click();
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Line kind")).selectOption("shipping");
      await line.getByLabel(label("Amount, in USD")).fill("5");
      await page.getByRole("button", { name: "Add lines" }).click();

      const alert = page.getByRole("alert").filter({ hasText: "doesn’t have the new lines yet" });
      await expect(alert).toBeVisible();
      await expect(page.getByRole("button", { name: "Send them again" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Add lines" })).toHaveCount(0);
      await expect(alert.getByRole("link", { name: "Open the receipt" })).toHaveAttribute("href", `/orders/${order.id}`);
      await expect(line.getByLabel(label("Amount, in USD"))).toHaveValue("5");

      // Checking again reads; it never sends. Nor does the form, however it
      // is submitted: no control is left for it, and the form refuses too.
      await alert.getByRole("button", { name: "Check again" }).click();
      await expect(alert.getByRole("button", { name: "Check again" })).toBeVisible();
      await page.locator("form").evaluate((form: HTMLFormElement) => form.requestSubmit());
      await expect(alert.getByRole("button", { name: "Check again" })).toBeVisible();
      await page.waitForTimeout(500);
      expect(appends).toBe(1);
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });

  test("Record order points at Orders and never sends the receipt again", async ({ page }) => {
    const stamp = `${Date.now()} lost create`;
    const { api, party } = await seller(stamp);
    try {
      let creates = 0;
      await page.route("**/api/acquisitions", (route) => {
        if (route.request().method() !== "POST") return route.fallback();
        creates += 1;
        return route.fulfill({ status: 504, body: "Gateway Timeout" });
      });
      await page.goto("/orders/new");
      await page.getByLabel(label("Currency")).fill("USD");
      await page.getByLabel(/^Seller(?! type)/).selectOption({ label: party.name });
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Line kind")).selectOption("shipping");
      await line.getByLabel(label("Amount, in USD")).fill("10");
      await page.getByRole("button", { name: "Record order" }).click();

      const alert = page.getByRole("alert").filter({ hasText: "may or may not have been recorded" });
      await expect(alert).toBeVisible();
      await expect(alert.getByRole("link", { name: "Orders" })).toHaveAttribute("href", "/orders");
      await expect(page.getByRole("button", { name: "Record order" })).toHaveCount(0);
      await expect(line.getByLabel(label("Amount, in USD"))).toHaveValue("10");
      await page.locator("form").evaluate((form: HTMLFormElement) => form.requestSubmit());
      await expect(alert).toBeVisible();
      await page.waitForTimeout(500);
      expect(creates).toBe(1);
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });

  test("an append read back with someone else's new item in its place is not called saved", async ({ page }) => {
    const stamp = `${Date.now()} other item`;
    const { api, party } = await seller(stamp);
    try {
      const order = await (
        await api.post("/acquisitions", {
          data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "1" }] },
        })
      ).json();
      const intended = `E2E Example intended drive ${stamp}`;
      const unrelated = `E2E Example unrelated cable ${stamp}`;
      await page.route(`**/api/acquisitions/${order.id}`, async (route) => {
        if (route.request().method() !== "PATCH") return route.fallback();
        // Another writer's line lands instead: the same kind, amount and item
        // attributes but one, a different new item. This page's is never sent.
        const body = route.request().postDataJSON() as { add_lines: { shares: { new_item: { name: string } }[] }[] };
        body.add_lines[0].shares[0].new_item.name = unrelated;
        expect((await api.patch(`/acquisitions/${order.id}`, { data: body })).ok()).toBe(true);
        return route.fulfill({ status: 504, body: "Gateway Timeout" });
      });
      await page.goto(`/orders/${order.id}`);
      await page.getByRole("link", { name: "Add lines" }).click();
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Amount, in USD")).fill("40");
      await line.getByTestId("share").nth(0).getByLabel(label("Name")).fill(intended);
      await page.getByRole("button", { name: "Add lines" }).click();

      const alert = page.getByRole("alert").filter({ hasText: "can’t be told whether the lines were added" });
      await expect(alert).toBeVisible();
      await expect(page).toHaveURL(new RegExp(`/orders/${order.id}/add-lines$`));
      await expect(page.getByRole("button", { name: "Add lines" })).toHaveCount(0);
      await expect(line.getByTestId("share").nth(0).getByLabel(label("Name"))).toHaveValue(intended);
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });

  test("an append that arrived as sent, its new item read back, is saved and shown", async ({ page }) => {
    const stamp = `${Date.now()} arrived`;
    const { api, party } = await seller(stamp);
    try {
      const order = await (
        await api.post("/acquisitions", {
          data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "1" }] },
        })
      ).json();
      const intended = `E2E Example intended drive ${stamp}`;
      let appends = 0;
      await page.route(`**/api/acquisitions/${order.id}`, async (route) => {
        if (route.request().method() !== "PATCH") return route.fallback();
        appends += 1;
        // The write is made; only its answer is lost.
        await route.fetch();
        return route.fulfill({ status: 504, body: "Gateway Timeout" });
      });
      await page.goto(`/orders/${order.id}`);
      await page.getByRole("link", { name: "Add lines" }).click();
      const line = page.getByTestId("line").nth(0);
      await line.getByLabel(label("Amount, in USD")).fill("40");
      await line.getByTestId("share").nth(0).getByLabel(label("Name")).fill(intended);
      await line.getByTestId("share").nth(0).getByLabel(label("Serial")).fill(`SN ${stamp}`);
      await page.getByRole("button", { name: "Add lines" }).click();

      await expect(page).toHaveURL(new RegExp(`/orders/${order.id}$`));
      await expect(page.getByTestId("receipt-share").filter({ hasText: intended })).toContainText("USD 40.00");
      expect(appends).toBe(1);
      const lines = (await (await api.get(`/acquisitions/${order.id}`)).json()).lines;
      expect(lines).toHaveLength(2);
    } finally {
      await api.patch(`/parties/${party.id}`, { data: { archived: true } });
      await api.dispose();
    }
  });
});
