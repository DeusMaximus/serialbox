/**
 * What the receipt forms do when the ground moves under them (#265, the
 * briefed rounds at `9e02377` and `7021467`):
 *
 * - the reference currency changes while a form is open: a conversion typed
 *   under the old one is set aside with a notice, never shown or sent under
 *   the new code (Record order, Add lines, Correct a line);
 * - a write's answer is lost: the form concludes nothing, whatever the
 *   receipt then holds (nothing, its own lines, or another writer's identical
 *   lines as well). It says the outcome is unknown, keeps the draft, links
 *   the receipt or Orders in a new tab, and never moves on or sends again by
 *   itself (the owner's decision).
 *
 * The reference currency is the API's answer intercepted: the suite's own
 * (AUD) is never changed. A refetch is brought on by moving the page's clock
 * past the query's freshness and telling it the tab is visible again, as a
 * person coming back to the tab would. A lost answer is a 504 fulfilled in
 * place of the API's; whether the write is made as well is each test's.
 */
import { expect, test, type Locator, type Page, type Request } from "@playwright/test";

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

/** After a lost answer: time passes, the tab is shown again, and something
 *  tries to submit the form. The page stays where it is, the notice and the
 *  draft with it, and nothing more is sent. */
async function concludesNothing(page: Page, alert: Locator, sent: () => number): Promise<void> {
  const url = page.url();
  const before = sent();
  await page.clock.fastForward(120_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  // The page's own form, not the search box every page has (#264).
  await page.locator("form:not([role=search])").evaluate((form: HTMLFormElement) => form.requestSubmit());
  await page.clock.fastForward(5_000);
  await expect(alert).toBeVisible();
  expect(page.url()).toBe(url);
  expect(sent()).toBe(before);
}

/** The link opens beside the form: the new tab shows `path`, and the form
 *  keeps what was typed. */
async function opensBeside(page: Page, link: Locator, path: string): Promise<void> {
  await expect(link).toHaveAttribute("target", "_blank");
  const [tab] = await Promise.all([page.context().waitForEvent("page"), link.click()]);
  await tab.waitForLoadState();
  expect(new URL(tab.url()).pathname).toBe(path);
  await tab.close();
}

test.describe("a write whose answer is lost", () => {
  const RECEIPT_STATES = [
    { label: "nothing arrived", own: false, other: false, lines: 1 },
    { label: "its own lines arrived", own: true, other: false, lines: 2 },
    // The second briefed round's reproduction: another writer's identical
    // append lands first; this form's is still waiting at the write gate when
    // the answer is lost, and lands later. Contents can't tell them apart.
    { label: "another writer's identical lines arrived before its own", own: false, other: true, lines: 3 },
  ] as const;

  for (const state of RECEIPT_STATES) {
    test(`Add lines concludes nothing when ${state.label}`, async ({ page }) => {
      const stamp = `${Date.now()} ${state.label}`;
      const { api, party } = await seller(stamp);
      try {
        const order = await (
          await api.post("/acquisitions", {
            data: { kind: "purchase", currency: "USD", seller_party_id: party.id, lines: [{ kind: "shipping", amount: "1" }] },
          })
        ).json();
        const drive = `E2E Example identical drive ${stamp}`;
        let appends = 0;
        let held: unknown = null;
        await page.route(`**/api/acquisitions/${order.id}`, async (route) => {
          if (route.request().method() !== "PATCH") return route.fallback();
          appends += 1;
          if (state.other) {
            const other = await api.patch(`/acquisitions/${order.id}`, { data: route.request().postDataJSON() });
            expect(other.ok()).toBe(true);
            held = route.request().postDataJSON();
          }
          if (state.own) await route.fetch();
          return route.fulfill({ status: 504, body: "Gateway Timeout" });
        });
        await page.clock.install();
        await page.goto(`/orders/${order.id}`);
        await page.getByRole("link", { name: "Add lines" }).click();
        const line = page.getByTestId("line").nth(0);
        await line.getByLabel(label("Amount, in USD")).fill("40");
        await line.getByTestId("share").nth(0).getByLabel(label("Name")).fill(drive);
        await page.getByRole("button", { name: "Add lines" }).click();

        // Whatever the page might do on its own, it has had time to: it stays.
        await expect.poll(() => appends).toBe(1);
        await page.waitForTimeout(1_500);
        expect(new URL(page.url()).pathname).toBe(`/orders/${order.id}/add-lines`);
        await expect(page.getByRole("button", { name: "Check again" })).toHaveCount(0);
        // This form's own request, held at the gate, lands now.
        if (held) expect((await api.patch(`/acquisitions/${order.id}`, { data: held })).ok()).toBe(true);
        const alert = page.getByRole("alert").filter({ hasText: "isn’t known whether the lines were added" });
        await expect(alert).toBeVisible();
        await expect(page).toHaveURL(new RegExp(`/orders/${order.id}/add-lines$`));
        await expect(page.getByRole("button", { name: "Add lines" })).toHaveCount(0);
        await expect(page.getByRole("button", { name: "Send them again" })).toHaveCount(0);
        await expect(page.getByRole("button", { name: "Check again" })).toHaveCount(0);
        await concludesNothing(page, alert, () => appends);
        await opensBeside(page, alert.getByRole("link", { name: "Open the receipt in a new tab" }), `/orders/${order.id}`);
        await expect(line.getByLabel(label("Amount, in USD"))).toHaveValue("40");
        await expect(line.getByTestId("share").nth(0).getByLabel(label("Name"))).toHaveValue(drive);
        expect(appends).toBe(1);
        const stored = (await (await api.get(`/acquisitions/${order.id}`)).json()).lines;
        expect(stored).toHaveLength(state.lines);
      } finally {
        await api.patch(`/parties/${party.id}`, { data: { archived: true } });
        await api.dispose();
      }
    });
  }

  for (const own of [false, true]) {
    test(`Record order concludes nothing when ${own ? "the receipt was recorded" : "nothing arrived"}`, async ({ page }) => {
      const stamp = `${Date.now()} lost create ${own}`;
      const { api, party } = await seller(stamp);
      try {
        let creates = 0;
        await page.route("**/api/acquisitions", async (route) => {
          if (route.request().method() !== "POST") return route.fallback();
          creates += 1;
          if (own) await route.fetch();
          return route.fulfill({ status: 504, body: "Gateway Timeout" });
        });
        await page.clock.install();
        await page.goto("/orders/new");
        await page.getByLabel(label("Currency")).fill("USD");
        await page.getByLabel(/^Seller(?! type)/).selectOption({ label: party.name });
        const line = page.getByTestId("line").nth(0);
        await line.getByLabel(label("Line kind")).selectOption("shipping");
        await line.getByLabel(label("Amount, in USD")).fill("10");
        await page.getByRole("button", { name: "Record order" }).click();

        await expect.poll(() => creates).toBe(1);
        await page.waitForTimeout(1_500);
        expect(new URL(page.url()).pathname).toBe("/orders/new");
        await expect(page.getByRole("link", { name: /in a new tab$/ })).toHaveAttribute("target", "_blank");
        const alert = page.getByRole("alert").filter({ hasText: "isn’t known whether the order was recorded" });
        await expect(alert).toBeVisible();
        await expect(page).toHaveURL(/\/orders\/new$/);
        await expect(page.getByRole("button", { name: "Record order" })).toHaveCount(0);
        await concludesNothing(page, alert, () => creates);
        await opensBeside(page, alert.getByRole("link", { name: "Open Orders in a new tab" }), "/orders");
        await expect(line.getByLabel(label("Amount, in USD"))).toHaveValue("10");
        expect(creates).toBe(1);
      } finally {
        await api.patch(`/parties/${party.id}`, { data: { archived: true } });
        await api.dispose();
      }
    });
  }
});
