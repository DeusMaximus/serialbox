/**
 * The shell and the Records lists (#263), at a desktop's width and a phone's:
 * sign in through the form, add a location, a person and a product through the
 * menu's lists, and find each in its list, where its row opens it. Then, at the
 * desktop width, the edit forms' two ways of changing a name and the reason a
 * correction asks for, and the menu's remembered group.
 *
 * Reference records are never deleted (rule 4), so what a test adds it
 * archives as it ends, under a name no other run shares.
 */
import { expect, test, type Page } from "@playwright/test";

import { ADMIN_LOGIN_NAME, ADMIN_PASSWORD, apiContext } from "./api";

const WIDTHS = [
  { label: "desktop", viewport: { width: 1280, height: 800 }, phone: false },
  { label: "phone", viewport: { width: 390, height: 844 }, phone: true },
] as const;

/** Every record a test added, by collection, archived after it. */
async function archiveAll(created: { collection: string; id: string }[]): Promise<void> {
  const api = await apiContext();
  try {
    for (const { collection, id } of created) {
      await api.patch(`/${collection}/${id}`, { data: { archived: true } });
    }
  } finally {
    await api.dispose();
  }
}

/** The id at the end of a record page's address. */
function recordId(page: Page): string {
  const id = new URL(page.url()).pathname.split("/")[2];
  expect(id).toMatch(/^[0-9a-f-]{36}$/);
  return id;
}

async function openEntry(page: Page, phone: boolean, entry: string): Promise<void> {
  const menu = page.getByRole("button", { name: "Menu" });
  if (phone) {
    await expect(menu).toHaveAttribute("aria-expanded", "false");
    await menu.click();
    await expect(menu).toHaveAttribute("aria-expanded", "true");
  } else {
    await expect(menu).toBeHidden();
  }
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: entry }).click();
  await expect(page.getByRole("heading", { level: 1, name: entry })).toBeVisible();
  // Taking you somewhere closes a phone's menu.
  if (phone) await expect(menu).toHaveAttribute("aria-expanded", "false");
}

/** The list's row for a name, found by filtering: the list may hold rows other
 *  runs left behind, archived or not. Clicking it opens the record. */
async function findInList(page: Page, name: string): Promise<void> {
  await page.getByRole("searchbox", { name: "Filter this list" }).fill(name);
  const row = page.getByTestId("record-list").getByRole("link", { name: new RegExp(name) });
  await expect(row).toHaveCount(1);
  await row.click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

for (const width of WIDTHS) {
  test.describe(`at a ${width.label}'s width`, () => {
    test.use({ viewport: width.viewport, storageState: { cookies: [], origins: [] } });

    test("sign in, add a location, a person and a product, and find each in its list", async ({
      page,
    }) => {
      const stamp = `${Date.now()} ${width.label}`;
      const created: { collection: string; id: string }[] = [];
      try {
        await page.goto("/");
        await page.getByLabel("Sign-in name").fill(ADMIN_LOGIN_NAME);
        await page.getByLabel("Password").fill(ADMIN_PASSWORD);
        await page.getByRole("button", { name: "Sign in" }).click();
        await expect(page.getByRole("heading", { level: 1, name: "Home" })).toBeVisible();
        // No sideways scroll at either width.
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(overflow).toBeLessThanOrEqual(0);

        // A location: a room at the top level.
        const placeName = `E2E room ${stamp}`;
        await openEntry(page, width.phone, "Locations");
        await page.getByRole("link", { name: "Add a location" }).click();
        await page.getByLabel("Name").fill(placeName);
        await page.getByLabel("Kind").selectOption("room");
        await page.getByRole("button", { name: "Add a location" }).click();
        await expect(page.getByRole("heading", { level: 1, name: placeName })).toBeVisible();
        created.push({ collection: "places", id: recordId(page) });
        await openEntry(page, width.phone, "Locations");
        await findInList(page, placeName);
        await expect(page.getByText("Top level")).toBeVisible();

        // A person.
        const personName = `E2E person ${stamp}`;
        await openEntry(page, width.phone, "People");
        await page.getByRole("link", { name: "Add a person" }).click();
        await page.getByLabel("Name").fill(personName);
        await page.getByLabel("Notes").fill("Borrows the spare laptop.");
        await page.getByRole("button", { name: "Add a person" }).click();
        await expect(page.getByRole("heading", { level: 1, name: personName })).toBeVisible();
        created.push({ collection: "people", id: recordId(page) });
        await openEntry(page, width.phone, "People");
        await findInList(page, personName);
        await expect(page.getByText("Borrows the spare laptop.")).toBeVisible();

        // A product, with its model number, and nothing recorded of its maker.
        const productName = `E2E switch ${stamp}`;
        await openEntry(page, width.phone, "Products");
        await page.getByRole("link", { name: "Add a product" }).click();
        await page.getByLabel("Name").fill(productName);
        await page.getByLabel("Model number").fill("SW-8P");
        await page.getByRole("button", { name: "Add a product" }).click();
        await expect(page.getByRole("heading", { level: 1, name: productName })).toBeVisible();
        created.push({ collection: "products", id: recordId(page) });
        await openEntry(page, width.phone, "Products");
        await findInList(page, productName);
        await expect(page.getByText("SW-8P")).toBeVisible();
        // Unknown is shown as unknown (rule 6).
        await expect(
          page.getByRole("definition").filter({ hasText: "Not recorded" }).first(),
        ).toBeVisible();
      } finally {
        await archiveAll(created);
      }
    });
  });
}

test.describe("editing a record", () => {
  test("a new name needs no reason, and a correction asks for one", async ({ page }) => {
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const maker = (await (
        await api.post("/parties", { data: { name: `E2E maker ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "parties", id: maker.id });
      const product = (await (
        await api.post("/products", {
          data: { name: `E2E router ${stamp}`, model_number: "RT-1" },
        })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });

      // A new name: chosen as a rename, sent as one, no reason asked.
      await page.goto(`/products/${product.id}`);
      await page.getByRole("link", { name: "Edit" }).click();
      // The product page has a Name field of its own (a new slot's): wait for the form.
      await expect(page.getByRole("heading", { level: 1, name: "Edit product" })).toBeVisible();
      await page.getByLabel("Name").fill(`E2E router ${stamp} renamed`);
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByText("Say whether this is a new name or a correction.")).toBeVisible();
      await page.getByLabel("It has a new name").check();
      // A first maker where none was recorded is no correction either.
      await page.getByLabel("Maker").selectOption({ label: `E2E maker ${stamp}` });
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      const renamed = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await renamed).postDataJSON()).toEqual({
        rename: `E2E router ${stamp} renamed`,
        manufacturer_party_id: maker.id,
      });
      await expect(
        page.getByRole("heading", { level: 1, name: `E2E router ${stamp} renamed` }),
      ).toBeVisible();

      // Changing a recorded model number is a correction: the reason is asked
      // for, refused blank by the form, and sent with the change.
      await page.getByRole("link", { name: "Edit" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Edit product" })).toBeVisible();
      await page.getByLabel("Model number").fill("RT-1X");
      const reason = page.getByLabel("Why is this a correction?");
      await expect(reason).toBeVisible();
      await expect(page.getByText("You're changing what was recorded for Model number.")).toBeVisible();
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByText("Give a reason for the correction.")).toBeVisible();
      await reason.fill("Read off the label wrongly.");
      const corrected = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await corrected).postDataJSON()).toEqual({
        model_number: "RT-1X",
        reason: "Read off the label wrongly.",
      });
      await expect(page.getByText("RT-1X")).toBeVisible();

      // Archived is hidden from the list, one toggle away, and says so.
      await page.getByRole("button", { name: "Archive" }).click();
      await expect(page.getByRole("button", { name: "Restore" })).toBeVisible();
      await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Products" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Products" })).toBeVisible();
      await page.getByRole("searchbox", { name: "Filter this list" }).fill(`E2E router ${stamp}`);
      const row = page.getByRole("link", { name: new RegExp(stamp) });
      await expect(page.getByText(/Nothing in this list matches the filter\.|No products yet\./)).toBeVisible();
      await expect(row).toHaveCount(0);
      await page.getByLabel("Show archived").check();
      await expect(row).toHaveCount(1);
      await expect(row).toContainText("Archived");
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("a name the server refuses as taken is said in the form", async ({ page }) => {
    const api = await apiContext();
    const name = `E2E shed ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const first = (await (await api.post("/places", { data: { name, kind: "site" } })).json()) as {
        id: string;
      };
      created.push({ collection: "places", id: first.id });
      await page.goto("/locations/new");
      await page.getByLabel("Name").fill(name);
      await page.getByLabel("Kind").selectOption("site");
      await page.getByRole("button", { name: "Add a location" }).click();
      await expect(page.getByRole("alert")).toHaveText(/already in use here/);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });
});

test("the menu's Records group collapses, and stays collapsed after a reload", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  const group = nav.getByRole("button", { name: "Records" });
  await expect(group).toHaveAttribute("aria-expanded", "true");
  await expect(nav.getByRole("link", { name: "People" })).toBeVisible();
  await group.click();
  await expect(group).toHaveAttribute("aria-expanded", "false");
  await expect(nav.getByRole("link", { name: "People" })).toBeHidden();
  await page.reload();
  await expect(nav.getByRole("button", { name: "Records" })).toHaveAttribute("aria-expanded", "false");
  await nav.getByRole("button", { name: "Records" }).click();
  await expect(nav.getByRole("link", { name: "People" })).toBeVisible();
});
