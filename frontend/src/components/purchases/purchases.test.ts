import { QueryClient, QueryClientProvider, type UseQueryResult } from "@tanstack/react-query";
import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import "../../i18n";
import { acquisitionKeys, itemKeys, recordKeys } from "../../api/client";
import type { Acquisition, Item } from "../../api/types";
import { ItemCost } from "./ItemCost";
import { PurchasesTab } from "./PurchasesTab";
import { ShareItem } from "./ShareItem";

/** The pieces #264's item and system pages mount, rendered from the answers
 *  the API gives: a cost, an unknown cost with why, and a principal who may
 *  not see costs, for whom nothing is drawn (rule 11). */

function render(element: ReactElement, seed: (client: QueryClient) => void = () => {}): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  seed(client);
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(MemoryRouter, null, element)),
  );
}

function item(id: string, fields: Partial<Item> = {}): Item {
  return { id, form: "part", name: `Drive ${id}`, serial: null, stage: "in_hand", product_id: null, ...fields };
}

const RECEIPT: Acquisition = {
  id: "r1",
  kind: "purchase",
  currency: "USD",
  acquired_on: "2026-11-02",
  acquired_on_latest: "2026-11-02",
  acquired_precision: "exact",
  seller_party_id: "p1",
  marketplace_party_id: null,
  seller_type: "business",
  condition: "new",
  order_reference: "EX-1",
  notes: null,
  created_at: "",
  updated_at: "",
  lines: [
    {
      id: "l1",
      position: 1,
      kind: "item",
      description: null,
      amount: "258.00",
      amount_minor: 25800,
      snapshot: null,
      unallocated: "129.00",
      unallocated_minor: 12900,
      shares: [
        { id: "s1", item_id: "a", allocated: "129.00", allocated_minor: 12900 },
        { id: "s2", item_id: "b", allocated: null, allocated_minor: null },
      ],
    },
  ],
};

describe("an item's own cost", () => {
  it("draws nothing when the item read carries no cost", () => {
    expect(render(createElement(ItemCost, { item: item("a") }))).toBe("");
  });

  it("shows a share in its own currency, with its basis and its order", () => {
    const html = render(
      createElement(ItemCost, {
        item: item("a", {
          cost: {
            acquisition_id: "r1",
            line_id: "l1",
            currency: "USD",
            amount: "129.00",
            amount_minor: 12900,
            snapshot: { currency: "AUD", amount: "197.55", amount_minor: 19755 },
          },
        }),
      }),
    );
    expect(html).toContain("USD 129.00");
    expect(html).toContain("AUD 197.55");
    expect(html).toContain('href="/orders/r1"');
  });

  it.each([
    ["unknown_share", "Unknown", "hasn’t been divided"],
    ["unknown_line", "Unknown", "no amount recorded"],
    ["no_acquisition", "Unknown", "No order records it"],
    ["assembly", "None of its own", "in its parts"],
  ] as const)("says %s as unknown, with why, never 0", (reason, headline, why) => {
    const html = render(createElement(ItemCost, { item: item("a", { cost: { reason, acquisition_id: null } }) }));
    expect(html).toContain(headline);
    expect(html).toContain(why);
    expect(html).not.toMatch(/\b0(\.0+)?\b/);
  });
});

describe("the Purchases tab", () => {
  const seed = (items: Item[]) => (client: QueryClient) => {
    for (const row of items) client.setQueryData(itemKeys.one(row.id), row);
    client.setQueryData(acquisitionKeys.one("r1"), RECEIPT);
    client.setQueryData(recordKeys.list("parties", true), [
      { id: "p1", name: "Example Parts", url: null, notes: null, archived_at: null, created_at: "", updated_at: "" },
    ]);
  };
  const funded = [
    item("a", { cost: { acquisition_id: "r1", line_id: "l1", currency: "USD", amount: "129.00", amount_minor: 12900 } }),
    item("b", { cost: { acquisition_id: "r1", line_id: "l1", reason: "unknown_share" } }),
  ];

  it("lists the order once, with each item's share or why it is unknown", () => {
    const html = render(createElement(PurchasesTab, { itemIds: ["a", "b"] }), seed(funded));
    expect(html.match(/href="\/orders\/r1"/g)).toHaveLength(1);
    expect(html).toContain("Example Parts");
    expect(html).toContain("USD 129.00");
    expect(html).toContain("Unknown");
    expect(html).toContain("hasn’t been divided");
    // No total: what was paid is M1d's.
    expect(html).not.toContain("258.00");
  });

  it("is not drawn when the service masks costs for this principal", () => {
    expect(render(createElement(PurchasesTab, { itemIds: ["a", "c"] }), seed([funded[0], item("c")]))).toBe("");
  });

  it("says when no order records the items", () => {
    const html = render(
      createElement(PurchasesTab, { itemIds: ["c"] }),
      seed([item("c", { cost: { reason: "no_acquisition" } })]),
    );
    expect(html).toContain("No order records any of these items.");
  });
});

describe("the item a receipt's share pays for", () => {
  const query = (fields: Partial<UseQueryResult<Item>>) =>
    ({ data: undefined, isError: false, isFetching: false, refetch: async () => ({}), ...fields }) as UseQueryResult<Item>;

  it("names it once read, says it is being read, and says a failed read failed", () => {
    expect(render(createElement(ShareItem, { query: query({ data: item("i1") }) }))).toContain("Drive i1");
    expect(render(createElement(ShareItem, { query: query({}) }))).toContain("Reading the item…");
    const failed = render(createElement(ShareItem, { query: query({ isError: true }) }));
    expect(failed).toContain("The item couldn&#x27;t be read");
    expect(failed).toContain("Read it again");
    expect(failed).not.toContain("Reading the item");
  });
});
