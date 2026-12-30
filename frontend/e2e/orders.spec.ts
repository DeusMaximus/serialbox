/**
 * Recording a purchase (#265), at a desktop's width and a phone's: two drives
 * and shipping on one receipt in USD, which is not the suite's reference
 * currency (AUD), with a conversion on the drives' line, and a bundle whose
 * split was never recorded. Then the order is found in Orders, its page shows
 * each drive with its share in the currency it was entered in, and the bundle's
 * items say their share is unknown and why. Each drive's own cost is read from
 * the item API, which the item page (#264) will show through `ItemCost`.
 *
 * Receipts and items are never deleted (rule 4) and M1a cannot retire an item,
 * so what this adds stays, under a seller name no other run shares. The seller
 * is archived as the test ends.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import { apiContext } from "./api";

const WIDTHS = [
  { label: "desktop", viewport: { width: 1280, height: 800 }, phone: false },
  { label: "phone", viewport: { width: 390, height: 844 }, phone: true },
] as const;

/** A control's accessible name begins with its label: a required mark and a
 *  hint follow it. */
function label(text: string): RegExp {
  return new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
}

async function openOrders(page: Page, phone: boolean): Promise<void> {
  if (phone) await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Orders" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeVisible();
}

async function noSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
}

async function newItem(share: Locator, name: string, serial?: string): Promise<void> {
  await share.getByLabel(label("Name")).fill(name);
  if (serial) await share.getByLabel(label("Serial")).fill(serial);
}

for (const width of WIDTHS) {
  test.describe(`at a ${width.label}'s width`, () => {
    test.use({ viewport: width.viewport });

    test("record two drives and shipping in USD, and find the drives with their cost and the order", async ({
      page,
    }) => {
      const stamp = `${Date.now()} ${width.label}`;
      const sellerName = `E2E Example Parts ${stamp}`;
      const api = await apiContext();
      const seller = await (await api.post("/parties", { data: { name: sellerName } })).json();
      try {
        await page.goto("/");
        await openOrders(page, width.phone);
        await page.getByRole("link", { name: "Record an order" }).click();
        await expect(page.getByRole("heading", { level: 1, name: "Record an order" })).toBeVisible();

        await page.getByLabel(label("Currency")).fill("usd");
        await page.getByRole("radio", { name: "On a day" }).check();
        await page.getByLabel(label("Day")).fill("2026-11-02");
        // A select's name includes its chosen option; "Seller type" is another control.
        await page.getByLabel(/^Seller(?! type)/).selectOption({ label: sellerName });
        await page.getByLabel(label("Order reference")).fill(`EX-${stamp}`);
        // USD is not the reference currency, so a line can carry what it came to.
        await expect(page.getByText("Each line can carry what it came to in AUD")).toBeVisible();

        // Line 1: two drives at a stated price each, with a conversion.
        const lines = page.getByTestId("line");
        const drives = lines.nth(0);
        await drives.getByLabel(label("Description")).fill("4 TB NAS drive x2");
        await drives.getByLabel(label("Amount, in USD")).fill("258.00");
        await drives.getByLabel(label("Converted, in AUD")).fill("395.10");
        await newItem(drives.getByTestId("share").nth(0), `E2E drive A ${stamp}`, "EXA-0001");
        await drives.getByRole("button", { name: "Add another item to this line" }).click();
        await newItem(drives.getByTestId("share").nth(1), `E2E drive B ${stamp}`, "EXA-0002");
        await drives.getByTestId("share").nth(0).getByLabel(label("Its share, in USD")).fill("129.00");
        await drives.getByTestId("share").nth(1).getByLabel(label("Its share, in USD")).fill("129.00");

        // Line 2: shipping.
        await page.getByRole("button", { name: "Add a line" }).click();
        const shipping = lines.nth(1);
        await shipping.getByLabel(label("Line kind")).selectOption("shipping");
        await shipping.getByLabel(label("Amount, in USD")).fill("12.50");

        // Line 3: a bundle of two things whose split the receipt doesn't give.
        await page.getByRole("button", { name: "Add a line" }).click();
        const bundle = lines.nth(2);
        await bundle.getByLabel(label("Amount, in USD")).fill("20");
        await newItem(bundle.getByTestId("share").nth(0), `E2E cable ${stamp}`);
        await bundle.getByRole("button", { name: "Add another item to this line" }).click();
        await newItem(bundle.getByTestId("share").nth(1), `E2E adapter ${stamp}`);
        await noSidewaysScroll(page);

        await page.getByRole("button", { name: "Record order" }).click();
        await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();
        const orderId = new URL(page.url()).pathname.split("/")[2];
        await noSidewaysScroll(page);

        // Every amount in the currency it was entered in, as the server wrote it.
        const shares = page.getByTestId("receipt-share");
        const driveA = shares.filter({ hasText: `E2E drive A ${stamp}` });
        const driveB = shares.filter({ hasText: `E2E drive B ${stamp}` });
        await expect(driveA).toContainText("USD 129.00");
        await expect(driveA).toContainText("EXA-0001");
        await expect(driveB).toContainText("USD 129.00");
        const receiptLines = page.getByTestId("receipt-line");
        await expect(receiptLines.nth(0)).toContainText("USD 258.00");
        await expect(receiptLines.nth(0)).toContainText("Converted when entered: AUD 395.10");
        await expect(receiptLines.nth(1)).toContainText("Shipping");
        await expect(receiptLines.nth(1)).toContainText("USD 12.50");
        // An unknown share is unknown, with why: never 0 and never a blank.
        for (const name of [`E2E cable ${stamp}`, `E2E adapter ${stamp}`]) {
          const row = shares.filter({ hasText: name });
          await expect(row).toContainText("Unknown");
          await expect(row).toContainText("hasn’t been divided between them");
          await expect(row).not.toContainText("0.00");
        }
        await expect(receiptLines.nth(2)).toContainText("Not allocated to an item");
        await expect(receiptLines.nth(2)).toContainText("USD 20");

        // The order in Orders: its row says the date, reference and currency.
        await openOrders(page, width.phone);
        await page.getByRole("searchbox", { name: "Filter this list" }).fill(sellerName);
        const row = page.getByTestId("record-list").getByRole("link", { name: new RegExp(sellerName) });
        await expect(row).toHaveCount(1);
        await expect(row).toContainText("USD");
        await expect(row).toContainText(`EX-${stamp}`);
        await expect(row).toContainText("Purchase");
        await row.click();
        await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();

        // Each drive's own cost: its share, in USD, naming this order and line,
        // with its part of the line's conversion (the item page, #264, shows it).
        const order = await (await api.get(`/acquisitions/${orderId}`)).json();
        const [driveLine, , bundleLine] = order.lines;
        for (const share of driveLine.shares) {
          const item = await (await api.get(`/items/${share.item_id}`)).json();
          expect(item.cost).toMatchObject({
            acquisition_id: orderId,
            line_id: driveLine.id,
            currency: "USD",
            amount: "129.00",
            snapshot: { currency: "AUD", amount: "197.55" },
          });
        }
        for (const share of bundleLine.shares) {
          const item = await (await api.get(`/items/${share.item_id}`)).json();
          expect(item.cost).toMatchObject({ acquisition_id: orderId, reason: "unknown_share" });
        }
      } finally {
        await api.patch(`/parties/${seller.id}`, { data: { archived: true } });
        await api.dispose();
      }
    });
  });
}

test("a line left off the receipt is added, and a bundle's share is filled in", async ({ page }) => {
  const stamp = `${Date.now()}`;
  const api = await apiContext();
  const sellerName = `E2E Example Supply ${stamp}`;
  const seller = await (await api.post("/parties", { data: { name: sellerName } })).json();
  try {
    const order = await (
      await api.post("/acquisitions", {
        data: {
          kind: "purchase",
          currency: "JPY",
          seller_party_id: seller.id,
          lines: [
            {
              kind: "item",
              amount: "3000",
              shares: [
                { new_item: { form: "part", stage: "in_hand", name: `E2E fan A ${stamp}` } },
                { new_item: { form: "part", stage: "in_hand", name: `E2E fan B ${stamp}` } },
              ],
            },
          ],
        },
      })
    ).json();
    await page.goto(`/orders/${order.id}`);
    await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();

    // Shipping that was left off: appended after the line that is there.
    await page.getByRole("link", { name: "Add lines" }).click();
    const line = page.getByTestId("line").nth(0);
    await line.getByLabel(label("Line kind")).selectOption("shipping");
    await line.getByLabel(label("Amount, in JPY")).fill("500");
    await page.getByRole("button", { name: "Add lines" }).click();
    await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();
    await expect(page.getByTestId("receipt-line").nth(1)).toContainText("JPY 500");

    // Filling in a share nobody recorded is no correction: no reason is asked.
    await page.getByRole("link", { name: "Correct line 1" }).click();
    // Shares are listed by id, not in the order they were entered: found by item.
    const first = page.getByTestId("share").filter({ hasText: `E2E fan A ${stamp}` });
    await first.getByLabel(label("Its share, in JPY")).fill("1800");
    await expect(page.getByLabel(label("Why is this a correction?"))).toHaveCount(0);
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();
    const shares = page.getByTestId("receipt-share");
    await expect(shares.filter({ hasText: `E2E fan A ${stamp}` })).toContainText("JPY 1,800");
    await expect(shares.filter({ hasText: `E2E fan B ${stamp}` })).toContainText("Unknown");

    // Changing that share now is a correction, and asks why.
    await page.getByRole("link", { name: "Correct line 1" }).click();
    await page
      .getByTestId("share")
      .filter({ hasText: `E2E fan A ${stamp}` })
      .getByLabel(label("Its share, in JPY"))
      .fill("1700");
    await expect(page.getByLabel(label("Why is this a correction?"))).toBeVisible();
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Give a reason for the correction.")).toBeVisible();
    await page.getByLabel(label("Why is this a correction?")).fill("Mistyped the price.");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByTestId("receipt-share").filter({ hasText: `E2E fan A ${stamp}` })).toContainText(
      "JPY 1,700",
    );
  } finally {
    await api.patch(`/parties/${seller.id}`, { data: { archived: true } });
    await api.dispose();
  }
});

test("an item already recorded is picked by its ID, read back by name, and paid for", async ({ page }) => {
  const stamp = `${Date.now()}`;
  const api = await apiContext();
  const sellerName = `E2E Example Outlet ${stamp}`;
  const seller = await (await api.post("/parties", { data: { name: sellerName } })).json();
  const itemName = `E2E spare cable ${stamp}`;
  const item = await (
    await api.post("/items", { data: { form: "part", stage: "in_hand", name: itemName } })
  ).json();
  try {
    await page.goto("/orders/new");
    // The field starts as the instance's reference currency (#288), whatever that
    // is. This receipt is in AUD, which is typed over it.
    const settings = await (await api.get("/tenant-settings")).json();
    expect(settings.supported).toBe(true);
    await expect(page.getByLabel(label("Currency"))).toHaveValue(settings.reference_currency);
    await page.getByLabel(label("Currency")).fill("AUD");
    await page.getByLabel(/^Seller(?! type)/).selectOption({ label: sellerName });
    const line = page.getByTestId("line").nth(0);
    await line.getByLabel(label("Amount, in AUD")).fill("15.00");
    const share = line.getByTestId("share").nth(0);
    await share.getByLabel("An item already recorded").check();
    // Typed a character at a time, as a person types: each keystroke is kept.
    const reference = share.getByLabel(label("Item"));
    await reference.pressSequentially(item.id);
    await expect(reference).toHaveValue(item.id);
    await share.getByRole("button", { name: "Find" }).click();
    await expect(share.getByText(`Found: ${itemName}`)).toBeVisible();
    await expect(reference).toHaveValue(item.id);
    await page.getByRole("button", { name: "Record order" }).click();
    await expect(page.getByRole("heading", { level: 1, name: sellerName })).toBeVisible();
    await expect(page.getByTestId("receipt-share").filter({ hasText: itemName })).toContainText("AUD 15.00");
    const cost = (await (await api.get(`/items/${item.id}`)).json()).cost;
    expect(cost).toMatchObject({ amount: "15.00", currency: "AUD" });
  } finally {
    await api.patch(`/parties/${seller.id}`, { data: { archived: true } });
    await api.dispose();
  }
});
