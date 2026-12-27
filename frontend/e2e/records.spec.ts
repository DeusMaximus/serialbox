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
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Page, type Route } from "@playwright/test";

import { ADMIN_LOGIN_NAME, ADMIN_PASSWORD, apiContext } from "./api";

const WIDTHS = [
  { label: "desktop", viewport: { width: 1280, height: 800 }, phone: false },
  { label: "phone", viewport: { width: 390, height: 844 }, phone: true },
] as const;

const BACKEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../backend");

/** How many corrections the server recorded against a record: read from the
 *  database the API uses, in the backend's environment and through its own
 *  settings, as `first-claim.spec.ts` reads its own. No route lists them. */
function correctionsOf(id: string): number {
  const query = [
    "import asyncio, sys",
    "from sqlalchemy import NullPool, text",
    "from sqlalchemy.ext.asyncio import create_async_engine",
    "from app.config import get_settings",
    "async def main():",
    "    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)",
    "    async with engine.connect() as connection:",
    "        count = await connection.scalar(text(",
    "            'SELECT count(*) FROM corrections WHERE entity_id = CAST(:id AS uuid)'), {'id': sys.argv[1]})",
    "    await engine.dispose()",
    "    print(count)",
    "asyncio.run(main())",
  ].join("\n");
  return Number(
    execFileSync("uv", ["run", "python", "-c", query, id], {
      cwd: BACKEND,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    }).trim(),
  );
}

/** A control's accessible name begins with its label; a required mark and a
 *  hint follow it, with no space before the hint. */
function startsWith(label: string): RegExp {
  return new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`);
}

/** Focus a control and leave it, typing nothing: what the browser does to its
 *  value then (a textarea reads CRLF as LF, a one-line input drops a line
 *  break) is not the person's change. */
async function focusAndLeave(page: Page, label: string): Promise<void> {
  await page.getByLabel(startsWith(label)).focus();
  await page.keyboard.press("Tab");
}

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

test.describe("a form against what happens around it", () => {
  test("an edit sends what the person changed, not what changed since the form opened", async ({
    page,
  }) => {
    const api = await apiContext();
    const name = `E2E Casey ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (
        await api.post("/people", { data: { name, notes: "Before" } })
      ).json()) as { id: string };
      created.push({ collection: "people", id: person.id });
      await page.goto(`/people/${person.id}/edit`);
      await expect(page.getByLabel("Notes")).toHaveValue("Before");

      // Another tab changes the notes, and this one reads the record again:
      // the window regains focus once what it read has gone stale.
      await api.patch(`/people/${person.id}`, { data: { notes: "From another tab" } });
      await page.waitForTimeout(5_500);
      const reread = page.waitForResponse(
        (response) =>
          response.request().method() === "GET" && response.url().endsWith(`/people/${person.id}`),
      );
      await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
      await reread;

      await page.getByLabel("Name").fill(`${name} renamed`);
      await page.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `${name} renamed` });
      await expect(page.getByRole("heading", { level: 1, name: `${name} renamed` })).toBeVisible();
      await expect(page.getByText("From another tab")).toBeVisible();
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("leaving a form while it saves takes nobody back to it", async ({ page }) => {
    const api = await apiContext();
    const name = `E2E Jordan ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (await api.post("/people", { data: { name } })).json()) as {
        id: string;
      };
      created.push({ collection: "people", id: person.id });
      let release: () => void = () => undefined;
      const held = new Promise<void>((resolve) => {
        release = resolve;
      });
      await page.route(`**/people/${person.id}`, async (route) => {
        if (route.request().method() !== "PATCH") return route.fallback();
        await held;
        return route.fallback();
      });
      await page.goto(`/people/${person.id}/edit`);
      await page.getByLabel("Notes").fill("Saved after leaving");
      const sent = page.waitForResponse((response) => response.request().method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      await page.getByRole("link", { name: "Cancel" }).click();
      await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "People" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "People" })).toBeVisible();

      const reread = page.waitForResponse(
        (response) => response.request().method() === "GET" && /\/people\?/.test(response.url()),
      );
      release();
      expect((await sent).ok()).toBe(true);
      // The save lands: the open list is read again. Then nothing moves.
      await reread;
      await page.waitForTimeout(500);
      expect(new URL(page.url()).pathname).toBe("/people");
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("a slot saved after its editor was left leaves the next editor open", async ({ page }) => {
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const product = (await (
        await api.post("/products", { data: { name: `E2E bay ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      const slots: { id: string }[] = [];
      for (const [index, name] of ["Bay 1", "Bay 2"].entries()) {
        const slot = (await (
          await api.post("/product-slots", {
            data: { name, product_id: product.id, sort_order: index },
          })
        ).json()) as { id: string };
        created.push({ collection: "product-slots", id: slot.id });
        slots.push(slot);
      }
      let release: () => void = () => undefined;
      const held = new Promise<void>((resolve) => {
        release = resolve;
      });
      await page.route(`**/product-slots/${slots[0].id}`, async (route) => {
        if (route.request().method() !== "PATCH") return route.fallback();
        await held;
        return route.fallback();
      });
      await page.goto(`/products/${product.id}`);
      const list = page.getByTestId("slot-list");
      await list.getByRole("listitem").filter({ hasText: "Bay 1" }).getByRole("button", { name: "Edit" }).click();
      // A first type is no correction: the save goes straight out, and is held.
      await list.getByLabel("Slot type").fill("sata");
      const sent = page.waitForResponse((response) => response.request().method() === "PATCH");
      await list.getByRole("button", { name: "Save changes" }).click();
      await list.getByRole("button", { name: "Cancel" }).click();
      await list.getByRole("listitem").filter({ hasText: "Bay 2" }).getByRole("button", { name: "Edit" }).click();
      await expect(list.getByLabel("Name")).toHaveValue("Bay 2");

      const reread = page.waitForResponse(
        (response) =>
          response.request().method() === "GET" && /\/product-slots\?/.test(response.url()),
      );
      release();
      expect((await sent).ok()).toBe(true);
      await reread;
      await page.waitForTimeout(500);
      await expect(list.getByLabel("Name")).toHaveValue("Bay 2");
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await archiveAll(created);
      await api.dispose();
    }
  });

  for (const { form, list } of [
    { form: "/products/new", list: "parties" },
    { form: "/locations/new", list: "places" },
  ]) {
    test(`${form} says so when the records it chooses from cannot be read`, async ({ page }) => {
      await page.route(new RegExp(`/${list}\\?`), (route) =>
        route.fulfill({ status: 503, json: { detail: "unavailable" } }),
      );
      await page.goto(form);
      await expect(page.getByRole("alert")).toBeVisible();
      await expect(page.getByText("Loading…")).toHaveCount(0);
    });
  }

  test("a location's page says what it contains is unknown when the locations cannot be read", async ({
    page,
  }) => {
    const api = await apiContext();
    const created: { collection: string; id: string }[] = [];
    try {
      const place = (await (
        await api.post("/places", { data: { name: `E2E loft ${Date.now()}`, kind: "room" } })
      ).json()) as { id: string };
      created.push({ collection: "places", id: place.id });
      await page.route(/\/places\?/, (route) =>
        route.fulfill({ status: 503, json: { detail: "unavailable" } }),
      );
      await page.goto(`/locations/${place.id}`);
      await expect(page.getByRole("alert")).toBeVisible();
      await expect(
        page.getByRole("definition").filter({ hasText: "Couldn't be read" }),
      ).toBeVisible();
      await expect(page.getByText("No other locations")).toHaveCount(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });
  test("a product's page says its maker is unknown when the suppliers cannot be read", async ({
    page,
  }) => {
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const maker = (await (
        await api.post("/parties", { data: { name: `E2E works ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "parties", id: maker.id });
      const product = (await (
        await api.post("/products", {
          data: { name: `E2E hub ${stamp}`, manufacturer_party_id: maker.id },
        })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      await page.route(/\/parties\?/, (route) =>
        route.fulfill({ status: 503, json: { detail: "unavailable" } }),
      );
      await page.goto(`/products/${product.id}`);
      await expect(page.getByRole("alert")).toBeVisible();
      await expect(page.getByRole("link", { name: "Couldn't be read" })).toBeVisible();
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });
});

test.describe("text the server keeps as it was sent", () => {
  // Stored text the API accepts and the browser's trim() would rewrite: a
  // byte-order mark the request model keeps, a line break a textarea reads
  // back differently. A field the person did not touch is never sent.
  test("untouched notes with a byte-order mark are not sent with a rename", async ({ page }) => {
    const api = await apiContext();
    const name = `E2E Morgan ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (
        await api.post("/people", { data: { name, notes: "\uFEFFkeep note" } })
      ).json()) as { id: string; notes: string };
      created.push({ collection: "people", id: person.id });
      expect(person.notes).toBe("\uFEFFkeep note");
      await page.goto(`/people/${person.id}/edit`);
      await page.getByLabel("Name").fill(`${name} renamed`);
      await page.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `${name} renamed` });
      await expect(page.getByRole("heading", { level: 1, name: `${name} renamed` })).toBeVisible();
      const after = (await (await api.get(`/people/${person.id}`)).json()) as { notes: string };
      expect(after.notes).toBe("\uFEFFkeep note");
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("an untouched model number with a byte-order mark asks for no correction", async ({ page }) => {
    const api = await apiContext();
    const created: { collection: string; id: string }[] = [];
    try {
      const product = (await (
        await api.post("/products", {
          data: { name: `E2E modem ${Date.now()}`, model_number: "\uFEFFMODEL" },
        })
      ).json()) as { id: string; model_number: string };
      created.push({ collection: "products", id: product.id });
      expect(product.model_number).toBe("\uFEFFMODEL");
      await page.goto(`/products/${product.id}/edit`);
      await page.getByLabel("Notes").fill("Bought second-hand.");
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: "Bought second-hand." });
      await expect(page.getByText("Bought second-hand.")).toBeVisible();
      const after = (await (await api.get(`/products/${product.id}`)).json()) as {
        model_number: string;
        notes: string;
      };
      expect(after.model_number).toBe("\uFEFFMODEL");
      expect(after.notes).toBe("Bought second-hand.");
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("untouched notes over two lines are not sent with a rename", async ({ page }) => {
    // A textarea reads a stored CRLF back as LF: the form compares the notes it
    // opened with, so leaving them sends nothing.
    const api = await apiContext();
    const name = `E2E Avery ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (
        await api.post("/people", { data: { name, notes: "line one\r\nline two" } })
      ).json()) as { id: string };
      created.push({ collection: "people", id: person.id });
      await page.goto(`/people/${person.id}/edit`);
      await page.getByLabel("Name").fill(`${name} renamed`);
      await page.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `${name} renamed` });
      const after = (await (await api.get(`/people/${person.id}`)).json()) as { notes: string };
      expect(after.notes).toBe("line one\r\nline two");
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });
});

test.describe("a field the person did not change, whatever its control does to it", () => {
  // The reviewer's reproductions at `ecde8da`: a stored line break the control
  // rewrites on focus and blur. The request, the stored record and the
  // corrections table are each asserted.
  test("person: notes over two lines, focused and left, are not sent with a rename", async ({
    page,
  }) => {
    const api = await apiContext();
    const name = `E2E Quinn ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (
        await api.post("/people", { data: { name, notes: "line one\r\nline two" } })
      ).json()) as { id: string };
      created.push({ collection: "people", id: person.id });
      await page.goto(`/people/${person.id}/edit`);
      await focusAndLeave(page, "Notes");
      await page.getByLabel("Name").fill(`${name} renamed`);
      await page.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `${name} renamed` });
      await expect(page.getByRole("heading", { level: 1, name: `${name} renamed` })).toBeVisible();
      const after = (await (await api.get(`/people/${person.id}`)).json()) as { notes: string };
      expect(after.notes).toBe("line one\r\nline two");
      expect(correctionsOf(person.id)).toBe(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("supplier: notes over two lines, focused and left, are not sent with a rename", async ({
    page,
  }) => {
    const api = await apiContext();
    const name = `E2E Example Traders ${Date.now()}`;
    const created: { collection: string; id: string }[] = [];
    try {
      const party = (await (
        await api.post("/parties", {
          data: { name, url: "https://example.com", notes: "line one\r\nline two" },
        })
      ).json()) as { id: string };
      created.push({ collection: "parties", id: party.id });
      await page.goto(`/suppliers/${party.id}/edit`);
      await focusAndLeave(page, "Notes");
      await focusAndLeave(page, "Website");
      await page.getByLabel("Name").fill(`${name} renamed`);
      await page.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `${name} renamed` });
      await expect(page.getByRole("heading", { level: 1, name: `${name} renamed` })).toBeVisible();
      const after = (await (await api.get(`/parties/${party.id}`)).json()) as { notes: string };
      expect(after.notes).toBe("line one\r\nline two");
      expect(correctionsOf(party.id)).toBe(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("product: a model number over two lines, focused and left, asks for no correction", async ({
    page,
  }) => {
    const api = await apiContext();
    const created: { collection: string; id: string }[] = [];
    try {
      const product = (await (
        await api.post("/products", {
          data: {
            name: `E2E access point ${Date.now()}`,
            model_number: "MODEL\r\nNUMBER",
            end_of_life_on: "2027-03-01",
            end_of_life_on_latest: "2027-03-01",
          },
        })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      await page.goto(`/products/${product.id}/edit`);
      await expect(page.getByRole("heading", { level: 1, name: "Edit product" })).toBeVisible();
      await focusAndLeave(page, "Model number");
      await focusAndLeave(page, "Maker");
      await focusAndLeave(page, "Day");
      await page.getByLabel("Notes").fill("changed");
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: "changed" });
      await expect(page.getByText("changed", { exact: true })).toBeVisible();
      const after = (await (await api.get(`/products/${product.id}`)).json()) as {
        model_number: string;
        end_of_life_on: string;
        end_of_life_on_latest: string;
      };
      expect(after.model_number).toBe("MODEL\r\nNUMBER");
      expect([after.end_of_life_on, after.end_of_life_on_latest]).toEqual(["2027-03-01", "2027-03-01"]);
      expect(correctionsOf(product.id)).toBe(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("location: a name and notes over two lines, focused and left, send only the kind's change", async ({
    page,
  }) => {
    const api = await apiContext();
    const created: { collection: string; id: string }[] = [];
    try {
      const place = (await (
        await api.post("/places", {
          data: { name: `E2E loft\r\n${Date.now()}`, kind: "room", notes: "line one\r\nline two" },
        })
      ).json()) as { id: string; name: string };
      created.push({ collection: "places", id: place.id });
      await page.goto(`/locations/${place.id}/edit`);
      await focusAndLeave(page, "Name");
      await focusAndLeave(page, "Kind");
      await focusAndLeave(page, "Inside");
      await focusAndLeave(page, "Notes");
      // Nothing changed yet: no choice of rename or correction is asked.
      await expect(page.getByLabel("It has a new name")).toHaveCount(0);
      await page.getByLabel("Kind").selectOption("shelf");
      await page.getByLabel("Why is this a correction?").fill("It was always a shelf.");
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ kind: "shelf", reason: "It was always a shelf." });
      const after = (await (await api.get(`/places/${place.id}`)).json()) as {
        name: string;
        notes: string;
      };
      expect(after.name).toBe(place.name);
      expect(after.notes).toBe("line one\r\nline two");
      // The one correction is the kind the person changed.
      expect(correctionsOf(place.id)).toBe(1);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("slot: a type over two lines, focused and left, is not sent with a rename", async ({
    page,
  }) => {
    const api = await apiContext();
    const created: { collection: string; id: string }[] = [];
    try {
      const product = (await (
        await api.post("/products", { data: { name: `E2E caddy ${Date.now()}` } })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      const slot = (await (
        await api.post("/product-slots", {
          data: { name: "Bay 1", product_id: product.id, slot_type: "m2\r\n2280", sort_order: 0 },
        })
      ).json()) as { id: string };
      created.push({ collection: "product-slots", id: slot.id });
      await page.goto(`/products/${product.id}`);
      const list = page.getByTestId("slot-list");
      await list.getByRole("button", { name: "Edit" }).click();
      await list.getByLabel("Slot type").focus();
      await page.keyboard.press("Tab");
      await list.getByLabel("Name").fill("Bay A");
      await list.getByLabel("It has a new name").check();
      const sent = page.waitForRequest((request) => request.method() === "PATCH");
      await list.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: "Bay A" });
      await expect(list).toContainText("Bay A");
      const slots = (await (
        await api.get(`/product-slots?product_id=${product.id}`)
      ).json()) as { items: { slot_type: string }[] };
      expect(slots.items[0].slot_type).toBe("m2\r\n2280");
      expect(correctionsOf(slot.id)).toBe(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("a select whose stored value is not among its options is not sent when focused and left", async ({
    page,
  }) => {
    // A linked record the list does not offer (as one rule 11 masked would
    // be): the select shows no option, and reads back empty on blur.
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const maker = (await (
        await api.post("/parties", { data: { name: `E2E unseen maker ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "parties", id: maker.id });
      const product = (await (
        await api.post("/products", {
          data: { name: `E2E repeater ${stamp}`, manufacturer_party_id: maker.id },
        })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      const parent = (await (
        await api.post("/places", { data: { name: `E2E unseen site ${stamp}`, kind: "site" } })
      ).json()) as { id: string };
      created.push({ collection: "places", id: parent.id });
      const place = (await (
        await api.post("/places", {
          data: { name: `E2E attic ${stamp}`, kind: "room", parent_id: parent.id },
        })
      ).json()) as { id: string };
      created.push({ collection: "places", id: place.id });
      const without = (id: string) => async (route: Route) => {
        const response = await route.fetch();
        const page = (await response.json()) as { items: { id: string }[] };
        await route.fulfill({
          response,
          json: { ...page, items: page.items.filter((item) => item.id !== id) },
        });
      };

      await page.route(/\/parties\?/, without(maker.id));
      await page.goto(`/products/${product.id}/edit`);
      await expect(page.getByRole("heading", { level: 1, name: "Edit product" })).toBeVisible();
      await focusAndLeave(page, "Maker");
      await page.getByLabel("Notes").fill("Maker not offered.");
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      let sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: "Maker not offered." });
      await expect(page.getByText("Maker not offered.")).toBeVisible();
      const storedProduct = (await (await api.get(`/products/${product.id}`)).json()) as {
        manufacturer_party_id: string;
      };
      expect(storedProduct.manufacturer_party_id).toBe(maker.id);
      expect(correctionsOf(product.id)).toBe(0);

      await page.route(/\/places\?/, without(parent.id));
      await page.goto(`/locations/${place.id}/edit`);
      await expect(page.getByRole("heading", { level: 1, name: "Edit location" })).toBeVisible();
      await focusAndLeave(page, "Inside");
      await page.getByLabel("Notes").fill("Parent not offered.");
      sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: "Parent not offered." });
      const storedPlace = (await (await api.get(`/places/${place.id}`)).json()) as {
        parent_id: string;
      };
      expect(storedPlace.parent_id).toBe(parent.id);
      expect(correctionsOf(place.id)).toBe(0);
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await archiveAll(created);
      await api.dispose();
    }
  });

  test("what the person does is still sent: a clear, a paste, a typed-then-restored field, a first entry, a date", async ({
    page,
  }) => {
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const person = (await (
        await api.post("/people", {
          data: { name: `E2E Rowan ${stamp}`, notes: "line one\r\nline two" },
        })
      ).json()) as { id: string };
      created.push({ collection: "people", id: person.id });

      // Typed into and put back as the textarea showed it: not sent.
      await page.goto(`/people/${person.id}/edit`);
      const notes = page.getByLabel("Notes");
      await notes.focus();
      await page.keyboard.press("End");
      await page.keyboard.type("x");
      await page.keyboard.press("Backspace");
      await page.getByLabel("Name").fill(`E2E Rowan ${stamp} renamed`);
      await page.getByLabel("It has a new name").check();
      let sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ rename: `E2E Rowan ${stamp} renamed` });
      await expect(page.getByRole("heading", { level: 1, name: /renamed/ })).toBeVisible();

      // A clear is sent as null.
      await page.goto(`/people/${person.id}/edit`);
      await page.getByLabel("Notes").clear();
      sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: null });
      await expect(page.getByRole("heading", { level: 1, name: /renamed/ })).toBeVisible();

      // Text inserted as a paste inserts it is sent.
      await page.goto(`/people/${person.id}/edit`);
      await page.getByLabel("Notes").focus();
      await page.keyboard.insertText("Pasted in.");
      sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({ notes: "Pasted in." });
      await expect(page.getByText("Pasted in.")).toBeVisible();

      // A first model number and a day picked by radio and date are sent, no correction.
      const product = (await (
        await api.post("/products", { data: { name: `E2E bridge ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      await page.goto(`/products/${product.id}/edit`);
      await expect(page.getByRole("heading", { level: 1, name: "Edit product" })).toBeVisible();
      await page.getByLabel("Model number").fill("BR-1");
      await page.getByLabel("On a day").check();
      await page.getByLabel(startsWith("Day")).fill("2028-06-30");
      await expect(page.getByLabel("Why is this a correction?")).toHaveCount(0);
      sent = page.waitForRequest((request) => request.method() === "PATCH");
      await page.getByRole("button", { name: "Save changes" }).click();
      expect((await sent).postDataJSON()).toEqual({
        model_number: "BR-1",
        end_of_life_on: "2028-06-30",
        end_of_life_on_latest: "2028-06-30",
      });
      await expect(page.getByText("BR-1")).toBeVisible();
      expect(correctionsOf(person.id)).toBe(0);
      expect(correctionsOf(product.id)).toBe(0);
    } finally {
      await archiveAll(created);
      await api.dispose();
    }
  });
});

test.describe("a product's slots before they are read", () => {
  test("no slot is added until the slots are read, and a draft outlives a failed read", async ({
    page,
  }) => {
    const api = await apiContext();
    const stamp = String(Date.now());
    const created: { collection: string; id: string }[] = [];
    try {
      const product = (await (
        await api.post("/products", { data: { name: `E2E shelf unit ${stamp}` } })
      ).json()) as { id: string };
      created.push({ collection: "products", id: product.id });
      const existing = (await (
        await api.post("/product-slots", {
          data: { name: "Bay 1", product_id: product.id, sort_order: 9 },
        })
      ).json()) as { id: string };
      created.push({ collection: "product-slots", id: existing.id });
      const slotsRead = /\/product-slots\?/;
      const refuse = (route: Route) =>
        route.request().method() === "GET"
          ? route.fulfill({ status: 503, json: { detail: "unavailable" } })
          : route.fallback();

      // Unread: the refusal is said and no slot can be added.
      await page.route(slotsRead, refuse);
      await page.goto(`/products/${product.id}`);
      await expect(page.getByRole("alert")).toBeVisible();
      await expect(page.getByRole("heading", { name: "Add a slot" })).toHaveCount(0);
      await expect(page.getByRole("button", { name: "Add slot" })).toHaveCount(0);

      // Read: the add form appears. A draft, then a read that fails.
      await page.unroute(slotsRead);
      await page.reload();
      await expect(page.getByTestId("slot-list")).toContainText("Bay 1");
      const name = page.getByRole("textbox", { name: "Name" });
      await name.fill("Bay 2");
      await page.route(slotsRead, refuse);
      await page.waitForTimeout(5_500);
      const failed = page.waitForResponse(
        (response) => slotsRead.test(response.url()) && response.status() === 503,
      );
      await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
      await failed;
      await expect(page.getByRole("alert")).toBeVisible();
      await expect(name).toHaveValue("Bay 2");

      // The draft is added after every slot read.
      await page.unroute(slotsRead);
      const sent = page.waitForRequest(
        (request) => request.method() === "POST" && request.url().includes("/product-slots"),
      );
      await page.getByRole("button", { name: "Add slot" }).click();
      const body = (await sent).postDataJSON() as { name: string; sort_order: number };
      expect(body).toMatchObject({ name: "Bay 2", sort_order: 10 });
      await expect(page.getByTestId("slot-list")).toContainText("Bay 2");
      const slots = (await (
        await api.get(`/product-slots?product_id=${product.id}&include_archived=true`)
      ).json()) as { items: { id: string; name: string; sort_order: number }[] };
      for (const slot of slots.items) {
        if (slot.id !== existing.id) created.push({ collection: "product-slots", id: slot.id });
      }
      expect(slots.items.map((slot) => [slot.name, slot.sort_order])).toEqual([
        ["Bay 1", 9],
        ["Bay 2", 10],
      ]);
    } finally {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await archiveAll(created);
      await api.dispose();
    }
  });
});

test.describe("the phone's menu by keyboard", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("Escape closes the menu and hands focus back to the Menu button", async ({ page }) => {
    await page.goto("/");
    const menu = page.getByRole("button", { name: "Menu" });
    await menu.focus();
    await page.keyboard.press("Enter");
    await expect(menu).toHaveAttribute("aria-expanded", "true");
    const home = page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Home" });
    await home.focus();
    await expect(home).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(menu).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
    await expect(menu).toBeFocused();
  });
});

test("at a desktop's width Escape in the menu leaves focus where it was", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  const people = page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "People" });
  await people.focus();
  await page.keyboard.press("Escape");
  await expect(people).toBeFocused();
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
