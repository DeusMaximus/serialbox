/**
 * The Devices screens (#264), at a desktop's width and a phone's.
 *
 * - Build a system in the browser: an assembly, a case in it, a board in the
 *   case and a drive in a slot of the board. Move the drive to the board's other
 *   slot, then remove it to a place. The Parts tab's tree is checked after each
 *   step, and the drive's own page and history after the last.
 * - A refusal from the service, an occupied slot and a loop, is shown beside
 *   the action that caused it, in the catalogue's words.
 * - Each Devices entry opens its list, a row opens its record, and search finds
 *   an item by name, tag and serial.
 * - The menu's empty-entry rule hides and reveals as designed.
 * - No cost total and no coverage card is drawn.
 *
 * Items are never deleted (rule 4) and M1a cannot retire one, so what this
 * adds stays, under names no other run shares; the place and the product it
 * adds are archived as each test ends.
 */
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { apiContext } from "./api";

const WIDTHS = [
  { label: "desktop", viewport: { width: 1280, height: 800 }, phone: false },
  { label: "phone", viewport: { width: 390, height: 844 }, phone: true },
] as const;

function label(text: string): RegExp {
  return new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
}

async function noSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
}

async function openEntry(page: Page, phone: boolean, name: string): Promise<void> {
  if (phone) await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: new RegExp(`^${name}`) }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
}

async function post(api: APIRequestContext, path: string, data: Record<string, unknown>) {
  const response = await api.post(path, { data });
  expect(response.status(), `${path}: ${await response.text()}`).toBeLessThan(300);
  return response.json();
}

/** The tree as the Parts tab draws it: each part's name, depth and slot. */
async function treeOf(page: Page): Promise<string[]> {
  const rows = page.getByTestId("tree-row");
  const out: string[] = [];
  for (const row of await rows.all()) {
    const name = (await row.getByRole("link").first().innerText()).trim();
    const depth = await row.getAttribute("data-depth");
    const slot = (await row.getByTestId("tree-slot").count()) ? (await row.getByTestId("tree-slot").innerText()).trim() : "-";
    out.push(`${depth} ${name} @ ${slot}`);
  }
  return out;
}

async function freeSlots(page: Page): Promise<string[]> {
  return (await page.getByTestId("free-slot").allInnerTexts()).map((text) => text.split("\n")[0].replace(/ ·.*$/, "").trim());
}

/** Choose an item in a search picker: type, then pick the result by its name. */
async function pick(scope: Locator, field: RegExp, query: string, name: string): Promise<void> {
  await scope.getByLabel(field).fill(query);
  await scope.getByRole("button", { name: new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`) }).click();
}

for (const width of WIDTHS) {
  test.describe(`at a ${width.label}'s width`, () => {
    test.use({ viewport: width.viewport });

    test("build a system, move a drive between slots, remove it to a place; the tree is right after each step", async ({
      page,
    }) => {
      const stamp = `${Date.now()} ${width.label}`;
      const api = await apiContext();
      const shelf = await post(api, "/places", { name: `E2E Spares shelf ${stamp}`, kind: "shelf" });
      const board = await post(api, "/products", { name: `E2E Example board ${stamp}` });
      for (const name of ["M.2 slot 1", "M.2 slot 2"]) await post(api, "/product-slots", { product_id: board.id, name });
      const caseItem = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E case ${stamp}` });
      const boardItem = await post(api, "/items", {
        form: "part",
        stage: "in_hand",
        name: `E2E board ${stamp}`,
        product_id: board.id,
      });
      const drive = await post(api, "/items", {
        form: "part",
        stage: "in_hand",
        name: `E2E drive ${stamp}`,
        serial: `EX-NVME-${Date.now()}`,
      });
      const systemName = `E2E ATLAS ${stamp}`;
      try {
        await page.goto("/");
        await openEntry(page, width.phone, "Systems");

        // The assembly, through the form.
        await page.getByRole("link", { name: "Add an item" }).click();
        await expect(page.getByRole("heading", { level: 1, name: "Add an item" })).toBeVisible();
        await page.getByLabel(label("Kind")).selectOption("assembly");
        await page.getByLabel(label("Name")).fill(systemName);
        await expect(page.getByLabel(label("Serial"))).toHaveCount(0);
        await page.getByRole("button", { name: "Add an item" }).click();
        await expect(page.getByRole("heading", { level: 1, name: systemName })).toBeVisible();
        // An assembly starts at Building, and a system with no assignee chosen is its owner's.
        await expect(page.getByRole("main").getByText("Building", { exact: true }).first()).toBeVisible();
        await expect(page.getByRole("main").getByText("Assigned to").first()).toBeVisible();
        if (width.phone) await noSidewaysScroll(page);

        // The case, into the assembly, from the Parts tab.
        await page.getByRole("tab", { name: /^Parts/ }).click();
        const tab = page.getByTestId("parts-tab");
        await expect(tab.getByText("Nothing installed")).toBeVisible();
        await tab.getByRole("button", { name: "Install a part" }).click();
        let form = page.getByTestId("install-form");
        await pick(form, label("Part"), `E2E case ${stamp}`, `E2E case ${stamp}`);
        await expect(form.getByLabel(label("Install into"))).toHaveValue(/.+/);
        await form.getByRole("button", { name: "Install", exact: true }).click();
        await expect(form).toHaveCount(0);
        expect(await treeOf(page)).toEqual([`1 E2E case ${stamp} @ -`]);

        // The board, into the case: chosen from the tree.
        await tab.getByRole("button", { name: "Install a part" }).click();
        form = page.getByTestId("install-form");
        await pick(form, label("Part"), `E2E board ${stamp}`, `E2E board ${stamp}`);
        await form.getByLabel(label("Install into")).selectOption({ label: `\u2003E2E case ${stamp}` });
        await form.getByRole("button", { name: "Install", exact: true }).click();
        await expect(form).toHaveCount(0);
        expect(await treeOf(page)).toEqual([`1 E2E case ${stamp} @ -`, `2 E2E board ${stamp} @ -`]);
        expect(await freeSlots(page)).toEqual(["M.2 slot 1", "M.2 slot 2"]);

        // The drive, into the board's first slot, from the slot's own row.
        await page.getByRole("button", { name: `Install into M.2 slot 1 of E2E board ${stamp}`, exact: true }).click();
        form = page.getByTestId("install-form");
        await expect(form.getByLabel(label("Slot"))).toHaveValue(/.+/);
        await pick(form, label("Part"), drive.serial, `E2E drive ${stamp}`);
        await form.getByRole("radio", { name: "On a day" }).check();
        await form.getByLabel(label("Day")).fill("2025-01-01");
        await form.getByRole("button", { name: "Install", exact: true }).click();
        await expect(form).toHaveCount(0);
        expect(await treeOf(page)).toEqual([
          `1 E2E case ${stamp} @ -`,
          `2 E2E board ${stamp} @ -`,
          `3 E2E drive ${stamp} @ M.2 slot 1`,
        ]);
        expect(await freeSlots(page)).toEqual(["M.2 slot 2"]);
        await expect(tab.getByText("3 parts installed")).toBeVisible();
        if (width.phone) await noSidewaysScroll(page);

        // An occupied slot: another part takes slot 2 while the form is open,
        // and the service's refusal is said beside the button.
        await page.getByRole("button", { name: `Move E2E drive ${stamp}`, exact: true }).click();
        form = page.getByTestId("move-form");
        await form.getByLabel(label("Install into")).selectOption({ label: `\u2003\u2003E2E board ${stamp}` });
        await form.getByLabel(label("Slot")).selectOption({ label: "M.2 slot 2" });
        const slots = await (await api.get(`/items/${boardItem.id}/slots`)).json();
        const squatter = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E squatter ${stamp}` });
        await post(api, `/items/${squatter.id}/install`, {
          parent_item_id: boardItem.id,
          slot_id: slots.find((slot: { name: string }) => slot.name === "M.2 slot 2").id,
        });
        await form.getByRole("button", { name: "Move", exact: true }).click();
        await expect(form.getByRole("alert")).toHaveText(
          "That slot already has something in it. Choose another slot, or move what's there first.",
        );
        await expect(form.getByRole("button", { name: "Move", exact: true })).toBeVisible();
        await form.getByRole("button", { name: "Cancel" }).click();
        await post(api, `/items/${squatter.id}/remove`, {});
        await page.reload();
        await expect(page.getByTestId("tree-row")).toHaveCount(3);

        // Move the drive to slot 2.
        await page.getByRole("button", { name: `Move E2E drive ${stamp}`, exact: true }).click();
        form = page.getByTestId("move-form");
        await form.getByLabel(label("Install into")).selectOption({ label: `\u2003\u2003E2E board ${stamp}` });
        await form.getByLabel(label("Slot")).selectOption({ label: "M.2 slot 2" });
        await form.getByRole("radio", { name: "Some time between two days" }).check();
        await form.getByLabel(label("From")).fill("2025-02-01");
        await form.getByLabel(label("To")).fill("2025-02-28");
        await form.getByRole("button", { name: "Move", exact: true }).click();
        await expect(form).toHaveCount(0);
        expect(await treeOf(page)).toEqual([
          `1 E2E case ${stamp} @ -`,
          `2 E2E board ${stamp} @ -`,
          `3 E2E drive ${stamp} @ M.2 slot 2`,
        ]);
        expect(await freeSlots(page)).toEqual(["M.2 slot 1"]);

        // A loop: the case, moved into the board installed in it, found by search
        // (the tree's own choice leaves out what is under the case).
        await page.getByRole("button", { name: `Move E2E case ${stamp}`, exact: true }).click();
        form = page.getByTestId("move-form");
        await expect(form.getByLabel(label("Install into")).locator("option", { hasText: `E2E board ${stamp}` })).toHaveCount(0);
        await pick(form, label("Or into another item"), `E2E board ${stamp}`, `E2E board ${stamp}`);
        await form.getByRole("button", { name: "Move", exact: true }).click();
        await expect(form.getByRole("alert")).toHaveText(
          "That would install the item inside itself, through what is installed in it.",
        );
        await form.getByRole("button", { name: "Cancel" }).click();
        expect(await treeOf(page)).toHaveLength(3);

        // Remove the drive to the shelf.
        await page.getByRole("button", { name: `Remove E2E drive ${stamp}`, exact: true }).click();
        form = page.getByTestId("remove-form");
        await form.getByLabel(label("Where it goes")).selectOption({ label: shelf.name });
        await form.getByLabel(label("Position")).fill("Box 2");
        await form.getByRole("radio", { name: "On a day" }).check();
        await form.getByLabel(label("Day")).fill("2025-03-01");
        await form.getByRole("button", { name: "Remove", exact: true }).click();
        await expect(form).toHaveCount(0);
        expect(await treeOf(page)).toEqual([`1 E2E case ${stamp} @ -`, `2 E2E board ${stamp} @ -`]);
        expect(await freeSlots(page)).toEqual(["M.2 slot 1", "M.2 slot 2"]);

        // No cost total and no coverage card, on any tab of the system.
        for (const tabName of [/^Overview/, /^Parts/, /^History/]) {
          await page.getByRole("tab", { name: tabName }).click();
          await expect(page.getByRole("main").getByText(/total|coverage|warranty/i)).toHaveCount(0);
        }

        // The system's history names its parts' installs.
        await expect(page.getByTestId("history-row").filter({ hasText: `E2E drive ${stamp}` }).first()).toBeVisible();

        // The drive's own page: loose, on the shelf, with what happened to it.
        await page.goto(`/items/${drive.id}`);
        await expect(page.getByRole("heading", { level: 1, name: `E2E drive ${stamp}` })).toBeVisible();
        await expect(page.getByTestId("installation")).toContainText("Not installed in anything.");
        await expect(page.getByRole("main")).toContainText(`${shelf.name}, Box 2`);
        await page.getByRole("tab", { name: /^History/ }).click();
        const history = page.getByTestId("history-row");
        // Newest first: a removal to a place is two events, the removal and the placing.
        await expect(history.nth(0)).toContainText(`Put in ${shelf.name}, Box 2`);
        await expect(history.nth(1)).toContainText(`Removed from M.2 slot 2 of E2E board ${stamp}`);
        await expect(history.nth(2)).toContainText(`Moved from M.2 slot 1 of E2E board ${stamp} to M.2 slot 2 of E2E board ${stamp}`);
        await expect(history.nth(2)).toContainText("Between");
        await expect(history.filter({ hasText: `Installed in M.2 slot 1 of E2E board ${stamp}` })).toHaveCount(1);
        if (width.phone) await noSidewaysScroll(page);
        expect(caseItem.id).toBeTruthy();
      } finally {
        await api.patch(`/places/${shelf.id}`, { data: { archived: true } });
        await api.patch(`/products/${board.id}`, { data: { archived: true } });
        await api.dispose();
      }
    });

    test("each Devices entry opens its list, a row opens its record, and search finds by name, tag and serial", async ({
      page,
    }) => {
      const stamp = Date.now();
      const api = await apiContext();
      const serial = `EX-SER-${stamp}`;
      const tag = `E2E${stamp}`;
      const laptop = await post(api, "/items", {
        form: "device",
        stage: "in_service",
        name: `E2E laptop ${stamp} ${width.label}`,
        serial,
        asset_tag: tag,
      });
      const dock = await post(api, "/items", { form: "accessory", stage: "in_service", name: `E2E dock ${stamp} ${width.label}` });
      try {
        await page.goto("/");
        for (const [entry, heading] of [
          ["Systems", "Systems"],
          ["Parts", "Parts"],
          ["Accessories", "Accessories"],
        ] as const) {
          await openEntry(page, width.phone, entry);
          await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
        }
        await openEntry(page, width.phone, "Systems");
        await page.getByLabel(label("Filter")).fill(serial);
        await page.getByRole("link", { name: new RegExp(`E2E laptop ${stamp}`) }).click();
        await expect(page.getByRole("heading", { level: 1, name: laptop.name })).toBeVisible();
        await expect(page.getByTestId("asset-tag").first()).toHaveText(tag);

        await openEntry(page, width.phone, "Accessories");
        await page.getByLabel(label("Filter")).fill(dock.name);
        await page.getByRole("link", { name: new RegExp(dock.name) }).click();
        await expect(page.getByRole("heading", { level: 1, name: dock.name })).toBeVisible();
        // An accessory takes no parts.
        await expect(page.getByRole("tab", { name: /^Parts/ })).toHaveCount(0);

        for (const query of [laptop.name, tag, serial]) {
          const search = page.getByRole("search");
          await search.getByRole("searchbox").fill(query);
          await search.getByRole("searchbox").press("Enter");
          await expect(page.getByRole("heading", { level: 1, name: "Search" })).toBeVisible();
          await expect(page.getByRole("main").getByRole("link", { name: new RegExp(`E2E laptop ${stamp}`) })).toBeVisible();
        }
        if (width.phone) await noSidewaysScroll(page);
      } finally {
        await api.dispose();
      }
    });

    test("the menu hides an empty entry that may hide, and reveals it on request", async ({ page }) => {
      // The counts are answered in the page, so the rule is driven whatever
      // the database holds.
      await page.route("**/api/item-counts*", (route) =>
        route.fulfill({
          json: { systems: 0, phones_tablets: 0, parts: 4, accessories: 0, expansions: 0 },
        }),
      );
      await page.goto("/");
      if (width.phone) await page.getByRole("button", { name: "Menu" }).click();
      const menu = page.getByTestId("devices-menu");
      for (const always of ["Systems", "Parts", "Accessories"]) {
        await expect(menu.getByRole("link", { name: new RegExp(`^${always}`) })).toBeVisible();
      }
      await expect(menu.getByRole("link", { name: /^Phones & tablets/ })).toHaveCount(0);
      await expect(menu.getByRole("link", { name: /^Expansions/ })).toHaveCount(0);
      await menu.getByRole("button", { name: "+ 2 empty" }).click();
      await expect(menu.getByRole("link", { name: /^Phones & tablets/ })).toBeVisible();
      await expect(menu.getByRole("link", { name: /^Expansions/ })).toBeVisible();
      await menu.getByRole("button", { name: "Hide empty" }).click();
      await expect(menu.getByRole("link", { name: /^Expansions/ })).toHaveCount(0);
    });
  });
}

test("the tag settings decide whether a part's form has a tag field", async ({ page }) => {
  const api = await apiContext();
  const before = await (await api.get("/asset-tag-settings")).json();
  const tagField = async (shown: boolean) => {
    await page.goto("/items/new?form=part");
    await expect(page.getByLabel(label("Name"))).toBeVisible();
    await expect(page.getByLabel(label("Asset tag"))).toHaveCount(shown ? 1 : 0);
  };
  try {
    await tagField(before.asset_tags_parts);
    // Each switch, from whatever it is, and back.
    for (const on of [!before.asset_tags_parts, before.asset_tags_parts]) {
      await page.goto("/settings/tags");
      await expect(page.getByRole("heading", { name: "Asset tags" })).toBeVisible();
      await page.getByRole("checkbox", { name: "Parts", exact: true }).setChecked(on);
      await page.getByRole("button", { name: "Save" }).click();
      await expect(page.getByText("Saved.")).toBeVisible();
      await tagField(on);
    }
  } finally {
    await api.patch("/asset-tag-settings", { data: { asset_tags_parts: before.asset_tags_parts } });
    await api.dispose();
  }
});

test("an edit sends only what changed: a new name is chosen as one, and a recorded serial is corrected with a reason", async ({
  page,
}) => {
  const stamp = Date.now();
  const api = await apiContext();
  const laptop = await post(api, "/items", {
    form: "device",
    stage: "in_service",
    name: `E2E desk laptop ${stamp}`,
    serial: `EX-OLD-${stamp}`,
  });
  try {
    await page.goto(`/items/${laptop.id}`);
    await page.getByRole("link", { name: "Edit" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Edit item" })).toBeVisible();
    // The kind is never offered on an edit.
    await expect(page.getByLabel(label("Kind"))).toHaveCount(0);
    await page.getByLabel(label("Name")).fill(`E2E desk laptop ${stamp} renamed`);
    await page.getByLabel(label("Stage")).selectOption({ label: "In hand" });
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Say whether this is a new name or a correction.")).toBeVisible();
    await page.getByLabel("It has a new name").check();
    const renamed = page.waitForRequest((request) => request.method() === "PATCH");
    await page.getByRole("button", { name: "Save changes" }).click();
    expect((await renamed).postDataJSON()).toEqual({ rename: `E2E desk laptop ${stamp} renamed`, stage: "in_hand" });
    await expect(page.getByRole("heading", { level: 1, name: `E2E desk laptop ${stamp} renamed` })).toBeVisible();

    // Changing a recorded serial is a correction: a reason is asked for and sent.
    await page.getByRole("link", { name: "Edit" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Edit item" })).toBeVisible();
    await page.getByLabel(label("Serial")).fill(`EX-NEW-${stamp}`);
    const reason = page.getByLabel("Why is this a correction?");
    await expect(reason).toBeVisible();
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Give a reason for the correction.")).toBeVisible();
    await reason.fill("Read off the box, not the device.");
    const corrected = page.waitForRequest((request) => request.method() === "PATCH");
    await page.getByRole("button", { name: "Save changes" }).click();
    expect((await corrected).postDataJSON()).toEqual({ serial: `EX-NEW-${stamp}`, reason: "Read off the box, not the device." });
    await expect(page.getByRole("main").getByText(`EX-NEW-${stamp}`)).toBeVisible();
  } finally {
    await api.dispose();
  }
});

test("a nested slot is named under its parent, a lost answer keeps its warning, and a picker reads past its first page", async ({
  page,
}) => {
  const stamp = `${Date.now()} lost`;
  const api = await apiContext();
  const board = await post(api, "/products", { name: `E2E Example board ${stamp}` });
  await post(api, "/product-slots", { product_id: board.id, name: "M.2 slot 1" });
  const system = await post(api, "/items", { form: "assembly", stage: "building", name: `E2E ATLAS ${stamp}` });
  const boardItem = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E board ${stamp}`, product_id: board.id });
  const drive = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E drive ${stamp}` });
  try {
    await post(api, `/items/${boardItem.id}/install`, { parent_item_id: system.id });
    const slots = await (await api.get(`/items/${boardItem.id}/slots`)).json();
    await post(api, `/items/${drive.id}/install`, { parent_item_id: boardItem.id, slot_id: slots[0].id });

    // The slot is the board's own (rule 1), so a list names it under the board.
    await page.goto("/parts");
    await page.getByRole("radio", { name: "Installed" }).check();
    await page.getByLabel(label("Filter")).fill(drive.name);
    await expect(page.getByRole("main").getByText(`M.2 slot 1 of E2E board ${stamp}, in E2E ATLAS ${stamp}`)).toBeVisible();

    // Remove from the drive's own page, its answer lost after the server took it.
    let removals = 0;
    await page.route(`**/api/items/${drive.id}/remove`, async (route) => {
      removals += 1;
      await route.fetch();
      await route.fulfill({ status: 504, body: "" });
    });
    await page.goto(`/items/${drive.id}`);
    const installation = page.getByTestId("installation");
    await expect(installation).toContainText(`M.2 slot 1 of E2E board ${stamp}`);
    await installation.getByRole("button", { name: "Remove", exact: true }).click();
    const form = page.getByTestId("remove-form");
    await form.getByRole("button", { name: "Remove", exact: true }).click();
    // The page reads the item again and finds it loose; the form and its
    // warning stay until closed, with no way to send it again.
    await expect(installation).toContainText("Not installed in anything.");
    await expect(form.getByText(/isn't known whether this happened/)).toBeVisible();
    await expect(form.getByRole("button", { name: "Remove", exact: true })).toHaveCount(0);
    expect(removals).toBe(1);
    await form.getByRole("button", { name: "Close" }).click();
    await expect(form).toHaveCount(0);

    // A search past the first page: the next page is offered, not dropped.
    const probe = `zz-page-probe-${Date.now()}`;
    const fake = (id: string, name: string) => ({
      id,
      section_id: system.section_id,
      form: "part",
      role: null,
      name,
      serial: null,
      product_id: null,
      product_name: null,
      stage: "in_hand",
      disposition: null,
      path: [],
      root_id: id,
      place_id: null,
      place_name: null,
      position: null,
    });
    await page.route("**/api/items?*", async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("q") !== probe) return route.fallback();
      const offset = Number(url.searchParams.get("offset") ?? "0");
      const limit = Number(url.searchParams.get("limit") ?? "50");
      const items = offset === 0 ? [fake("00000000-0000-4000-8000-000000000001", "E2E page one")] : [fake("00000000-0000-4000-8000-000000000002", "E2E page two")];
      await route.fulfill({ json: { items, offset, limit, has_more: offset === 0 } });
    });
    await installation.getByRole("button", { name: "Install it" }).click();
    const install = page.getByTestId("install-form");
    await install.getByLabel(label("Or into another item")).fill(probe);
    await expect(install.getByRole("button", { name: /^E2E page one/ })).toBeVisible();
    await expect(install.getByRole("button", { name: /^E2E page two/ })).toHaveCount(0);
    await install.getByRole("button", { name: "Show more" }).click();
    await expect(install.getByRole("button", { name: /^E2E page two/ })).toBeVisible();
    await expect(install.getByRole("button", { name: /^E2E page one/ })).toBeVisible();
    await expect(install.getByRole("button", { name: "Show more" })).toHaveCount(0);
  } finally {
    await api.patch(`/products/${board.id}`, { data: { archived: true } });
    await api.dispose();
  }
});

test("a kit's unit count is sent as typed or refused, never rounded or defaulted", async ({ page }) => {
  const stamp = Date.now();
  const api = await apiContext();
  const kit = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E memory kit ${stamp}`, unit_count: 2 });
  try {
    let patches = 0;
    page.on("request", (request) => {
      if (request.method() === "PATCH" && request.url().includes(kit.id)) patches += 1;
    });
    await page.goto(`/items/${kit.id}/edit`);
    await expect(page.getByRole("heading", { level: 1, name: "Edit item" })).toBeVisible();
    const units = page.getByLabel(label("Units"));
    for (const typed of ["2.5", "0", ""]) {
      await units.fill(typed);
      await page.getByRole("button", { name: "Save changes" }).click();
      await expect(page.getByText("Enter a whole number, 1 or more.")).toBeVisible();
    }
    expect(patches).toBe(0);
    await units.fill("4");
    const sent = page.waitForRequest((request) => request.method() === "PATCH");
    await page.getByRole("button", { name: "Save changes" }).click();
    expect((await sent).postDataJSON()).toEqual({ unit_count: 4 });
  } finally {
    await api.dispose();
  }
});

test("a new item shows its product's default category, and sends the category it shows", async ({ page }) => {
  const stamp = Date.now();
  const api = await apiContext();
  const category = await post(api, "/categories", { name: `E2E Storage ${stamp}` });
  const product = await post(api, "/products", { name: `E2E Example SSD ${stamp}`, default_category_id: category.id });
  try {
    await page.goto("/items/new?form=part");
    await expect(page.getByRole("heading", { level: 1, name: "Add an item" })).toBeVisible();
    await page.getByLabel(label("Name")).fill(`E2E spare SSD ${stamp}`);
    await page.getByLabel(label("Product")).selectOption({ label: product.name });
    // The product's default is shown, so what is shown is what is sent.
    await expect(page.getByLabel(label("Category"))).toHaveValue(category.id);
    await page.getByLabel(label("Category")).selectOption({ label: "No category" });
    const created = page.waitForRequest((request) => request.method() === "POST" && new URL(request.url()).pathname.endsWith("/items"));
    await page.getByRole("button", { name: "Add an item" }).click();
    expect((await created).postDataJSON()).toMatchObject({ product_id: product.id, category_id: null });
    await expect(page.getByRole("heading", { level: 1, name: `E2E spare SSD ${stamp}` })).toBeVisible();
    const id = page.url().split("/items/")[1];
    expect((await (await api.get(`/items/${id}`)).json()).category_id).toBeNull();
  } finally {
    await api.patch(`/products/${product.id}`, { data: { archived: true } });
    await api.patch(`/categories/${category.id}`, { data: { archived: true } });
    await api.dispose();
  }
});

test("an action answered after another form replaced it leaves the new form open", async ({ page }) => {
  const stamp = `${Date.now()} late`;
  const api = await apiContext();
  const system = await post(api, "/items", { form: "assembly", stage: "building", name: `E2E ATLAS ${stamp}` });
  const caseItem = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E case ${stamp}` });
  const fan = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E fan ${stamp}` });
  try {
    await post(api, `/items/${caseItem.id}/install`, { parent_item_id: system.id });
    await post(api, `/items/${fan.id}/install`, { parent_item_id: system.id });
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    let answered: () => void = () => {};
    const done = new Promise<void>((resolve) => (answered = resolve));
    await page.route(`**/api/items/${fan.id}/move`, async (route) => {
      await held;
      await route.continue();
      answered();
    });
    await page.goto(`/items/${system.id}?tab=parts`);
    await page.getByRole("button", { name: `Move E2E fan ${stamp}`, exact: true }).click();
    const move = page.getByTestId("move-form");
    await move.getByLabel(label("Install into")).selectOption({ label: `\u2003E2E case ${stamp}` });
    await move.getByRole("button", { name: "Move", exact: true }).click();
    // While the move is on its way, another action replaces its form.
    await page.getByRole("button", { name: `Remove E2E case ${stamp}`, exact: true }).click();
    const remove = page.getByTestId("remove-form");
    await expect(remove).toBeVisible();
    await remove.getByRole("radio", { name: "On a day" }).check();
    await remove.getByLabel(label("Day")).fill("2025-04-01");
    release();
    await done;
    // The move landed (the tree reads it), and the form opened in its place is untouched.
    await expect(page.getByTestId("tree-row").filter({ hasText: `E2E fan ${stamp}` })).toHaveAttribute("data-depth", "2");
    await expect(remove).toBeVisible();
    await expect(remove.getByLabel(label("Day"))).toHaveValue("2025-04-01");
  } finally {
    await api.dispose();
  }
});

/** The settings read again for real: past the query's stale time, a window
 *  shown again refetches `GET /asset-tag-settings`. */
async function refetchTagSettings(page: Page): Promise<void> {
  const read = page.waitForResponse(
    (response) => response.request().method() === "GET" && new URL(response.url()).pathname.endsWith("/asset-tag-settings"),
  );
  await page.waitForTimeout(5_500);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await read;
}

test("a tag setting edited and put back is not sent after another writer moves it", async ({ page }) => {
  const api = await apiContext();
  const before = await (await api.get("/asset-tag-settings")).json();
  const start = before.asset_tag_next as number;
  try {
    await page.goto("/settings/tags");
    const next = page.getByLabel(label("Next number"));
    await expect(next).toHaveValue(String(start));
    await next.fill(String(start + 1));
    await next.fill(String(start));
    // Another writer moves the counter on; the open form reads it for real.
    const moved = await api.patch("/asset-tag-settings", { data: { asset_tag_next: start + 30 } });
    expect(moved.status()).toBe(200);
    await refetchTagSettings(page);
    await expect(next).toHaveValue(String(start + 30));
    await page.getByRole("checkbox", { name: "Parts", exact: true }).setChecked(!before.asset_tags_parts);
    const sent = page.waitForRequest((request) => request.method() === "PATCH" && request.url().endsWith("/asset-tag-settings"));
    await page.getByRole("button", { name: "Save" }).click();
    expect((await sent).postDataJSON()).toEqual({ asset_tags_parts: !before.asset_tags_parts });
    await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
    const after = await (await api.get("/asset-tag-settings")).json();
    expect(after.asset_tag_next).toBe(start + 30);
    expect(after.asset_tags_parts).toBe(!before.asset_tags_parts);

    // An edit a refetch finds already saved is no longer an edit: when the
    // counter moves on again, the form shows it, and a save leaves it alone.
    await next.fill(String(start + 40));
    expect((await api.patch("/asset-tag-settings", { data: { asset_tag_next: start + 40 } })).status()).toBe(200);
    await refetchTagSettings(page);
    expect((await api.patch("/asset-tag-settings", { data: { asset_tag_next: start + 50 } })).status()).toBe(200);
    await refetchTagSettings(page);
    await expect(next).toHaveValue(String(start + 50));
    await page.getByRole("checkbox", { name: "Parts", exact: true }).setChecked(before.asset_tags_parts);
    const again = page.waitForRequest((request) => request.method() === "PATCH" && request.url().endsWith("/asset-tag-settings"));
    await page.getByRole("button", { name: "Save" }).click();
    expect((await again).postDataJSON()).toEqual({ asset_tags_parts: before.asset_tags_parts });
    await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
    expect((await (await api.get("/asset-tag-settings")).json()).asset_tag_next).toBe(start + 50);
  } finally {
    await api.patch("/asset-tag-settings", { data: { asset_tags_parts: before.asset_tags_parts } });
    await api.dispose();
  }
});

test("a tag settings save answered under a newer edit says the newer edit isn't saved", async ({ page }) => {
  const api = await apiContext();
  const before = await (await api.get("/asset-tag-settings")).json();
  try {
    let committed: () => void = () => {};
    const stored = new Promise<void>((resolve) => (committed = resolve));
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/asset-tag-settings", async (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      const response = await route.fetch();
      committed();
      await held;
      await route.fulfill({ response });
    });
    await page.goto("/settings/tags");
    const prefix = page.getByLabel(label("Prefix"));
    await expect(prefix).toHaveValue(before.asset_tag_prefix);
    await prefix.fill("E2E-SENT-");
    await page.getByRole("button", { name: "Save" }).click();
    await stored;
    await prefix.fill("E2E-UNSENT-");
    release();
    await expect(page.getByRole("status")).toHaveText("What you sent is saved. What you have changed since isn't saved yet.");
    await expect(page.getByText("Saved.", { exact: true })).toHaveCount(0);
    await expect(prefix).toHaveValue("E2E-UNSENT-");
    expect((await (await api.get("/asset-tag-settings")).json()).asset_tag_prefix).toBe("E2E-SENT-");
    // Putting it back to what is now saved leaves nothing unsaved.
    await prefix.fill("E2E-SENT-");
    await expect(page.getByRole("status")).toHaveCount(0);
  } finally {
    await api.patch("/asset-tag-settings", { data: { asset_tag_prefix: before.asset_tag_prefix } });
    await api.dispose();
  }
});

test("a category the person chose is kept when the product changes; one they never touched follows it", async ({ page }) => {
  const stamp = Date.now();
  const api = await apiContext();
  const storage = await post(api, "/categories", { name: `E2E Storage ${stamp}` });
  const memory = await post(api, "/categories", { name: `E2E Memory ${stamp}` });
  const ssd = await post(api, "/products", { name: `E2E Example SSD ${stamp}`, default_category_id: storage.id });
  const dimm = await post(api, "/products", { name: `E2E Example DIMM ${stamp}`, default_category_id: memory.id });
  const plain = await post(api, "/products", { name: `E2E Example bracket ${stamp}` });
  const existing = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E loose part ${stamp}` });
  try {
    const product = () => page.getByLabel(label("Product"));
    const category = () => page.getByLabel(label("Category"));
    const open = async () => {
      await page.goto("/items/new?form=part");
      await expect(page.getByRole("heading", { level: 1, name: "Add an item" })).toBeVisible();
    };

    // Never touched: the category follows each product, and none without one.
    await open();
    await product().selectOption({ label: ssd.name });
    await expect(category()).toHaveValue(storage.id);
    await product().selectOption({ label: dimm.name });
    await expect(category()).toHaveValue(memory.id);
    await product().selectOption({ label: plain.name });
    await expect(category()).toHaveValue("");
    await product().selectOption({ label: dimm.name });
    await expect(category()).toHaveValue(memory.id);
    await product().selectOption({ label: "No product" });
    await expect(category()).toHaveValue("");

    // Chosen as "No category" after a default was filled in: kept through a
    // change of product, and sent as none (Greptile's sequence).
    await open();
    await page.getByLabel(label("Name")).fill(`E2E chosen none ${stamp}`);
    await product().selectOption({ label: ssd.name });
    await category().selectOption({ label: "No category" });
    await product().selectOption({ label: dimm.name });
    await expect(category()).toHaveValue("");
    const none = page.waitForRequest((request) => request.method() === "POST" && new URL(request.url()).pathname.endsWith("/items"));
    await page.getByRole("button", { name: "Add an item" }).click();
    expect((await none).postDataJSON()).toMatchObject({ product_id: dimm.id, category_id: null });
    await expect(page.getByRole("heading", { level: 1, name: `E2E chosen none ${stamp}` })).toBeVisible();
    expect((await (await api.get(`/items/${page.url().split("/items/")[1]}`)).json()).category_id).toBeNull();

    // Chosen as a category: kept through a change of product and a cleared product.
    await open();
    await category().selectOption({ label: storage.name });
    await product().selectOption({ label: dimm.name });
    await expect(category()).toHaveValue(storage.id);
    await product().selectOption({ label: "No product" });
    await expect(category()).toHaveValue(storage.id);

    // An edit never follows a default: the item's category stays, and is not sent.
    await page.goto(`/items/${existing.id}/edit`);
    await expect(page.getByRole("heading", { level: 1, name: "Edit item" })).toBeVisible();
    await product().selectOption({ label: ssd.name });
    await expect(category()).toHaveValue("");
    const edited = page.waitForRequest((request) => request.method() === "PATCH");
    await page.getByRole("button", { name: "Save changes" }).click();
    expect((await edited).postDataJSON()).toEqual({ product_id: ssd.id });
  } finally {
    for (const row of [ssd, dimm, plain]) await api.patch(`/products/${row.id}`, { data: { archived: true } });
    for (const row of [storage, memory]) await api.patch(`/categories/${row.id}`, { data: { archived: true } });
    await api.dispose();
  }
});

test("a later page of a picker's search that fails keeps what was read, and can be tried again", async ({ page }) => {
  const stamp = `${Date.now()} retry`;
  const api = await apiContext();
  const loose = await post(api, "/items", { form: "part", stage: "in_hand", name: `E2E loose part ${stamp}` });
  try {
    const probe = `zz-retry-probe-${Date.now()}`;
    const fake = (id: string, name: string) => ({
      id,
      section_id: loose.section_id,
      form: "part",
      role: null,
      name,
      serial: null,
      product_id: null,
      product_name: null,
      stage: "in_hand",
      disposition: null,
      path: [],
      root_id: id,
      place_id: null,
      place_name: null,
      position: null,
    });
    let failing = true;
    await page.route("**/api/items?*", async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("q") !== probe) return route.fallback();
      const offset = Number(url.searchParams.get("offset") ?? "0");
      const limit = Number(url.searchParams.get("limit") ?? "50");
      if (offset > 0 && failing) return route.fulfill({ status: 500, json: { detail: "unavailable" } });
      const items = offset === 0 ? [fake("00000000-0000-4000-8000-000000000011", "E2E page one")] : [fake("00000000-0000-4000-8000-000000000012", "E2E page two")];
      await route.fulfill({ json: { items, offset, limit, has_more: offset === 0 } });
    });
    await page.goto(`/items/${loose.id}`);
    await page.getByTestId("installation").getByRole("button", { name: "Install it" }).click();
    const install = page.getByTestId("install-form");
    await install.getByLabel(label("Or into another item")).fill(probe);
    await expect(install.getByRole("button", { name: /^E2E page one/ })).toBeVisible();
    await install.getByRole("button", { name: "Show more" }).click();
    await expect(install.getByText("The search couldn't be read. Try again.")).toBeVisible();
    await expect(install.getByRole("button", { name: /^E2E page one/ })).toBeVisible();
    failing = false;
    await install.getByRole("button", { name: "Show more" }).click();
    await expect(install.getByRole("button", { name: /^E2E page two/ })).toBeVisible();
    await expect(install.getByText("The search couldn't be read. Try again.")).toHaveCount(0);
    await expect(install.getByRole("button", { name: /^E2E page one/ })).toBeVisible();
  } finally {
    await api.dispose();
  }
});
