import { describe, expect, it } from "vitest";

import { MENU_GROUPS, menuFor, parseCollapsed, serializeCollapsed } from "./menu";

/** The menu's one remembered choice, and what it lists. */

describe("the collapsed groups, as stored", () => {
  it.each([
    [null, []],
    ["", []],
    ["not json", []],
    ["{}", []],
    ['"records"', []],
    ["[1, null]", []],
    ['["devices"]', []],
    ['["records"]', ["records"]],
    ['["records", "records", "nope"]', ["records"]],
  ])("%j reads as %j", (raw, expected) => {
    expect([...parseCollapsed(raw)]).toEqual(expected);
  });

  it("round-trips", () => {
    expect([...parseCollapsed(serializeCollapsed(new Set(["records"])))]).toEqual(["records"]);
    expect(serializeCollapsed(new Set())).toBe("[]");
  });
});

it("the menu lists only entries whose lists exist, and every entry is unique", () => {
  // A literal, not derived from the menu: Devices, Coverage and claims,
  // Changesets and Infrastructure are left out until their issues build them.
  const entries = MENU_GROUPS.flatMap((group) => group.entries.map((entry) => entry.to));
  expect(entries).toEqual(["/orders", "/locations", "/people", "/products", "/suppliers"]);
  expect(MENU_GROUPS.map((group) => group.id)).toEqual(["records"]);
});

it.each([
  ["administrator", ["/orders", "/locations", "/people", "/products", "/suppliers"]],
  // A user never sees costs or receipts (rule 11): no Orders entry, not a disabled one.
  ["user", ["/locations", "/people", "/products", "/suppliers"]],
  [null, ["/locations", "/people", "/products", "/suppliers"]],
  ["owner", ["/locations", "/people", "/products", "/suppliers"]],
])("a %s is shown %j", (role, expected) => {
  expect(menuFor(role).flatMap((group) => group.entries.map((entry) => entry.to))).toEqual(expected);
});
