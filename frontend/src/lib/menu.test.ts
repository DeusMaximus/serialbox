import { describe, expect, it } from "vitest";

import { MENU_GROUPS, menuFor, parseCollapsed, serializeCollapsed } from "./menu";

/** The menu's one remembered choice, and what it lists. */

const DEVICES = ["/systems", "/phones-tablets", "/parts", "/accessories", "/expansions"];

describe("the collapsed groups, as stored", () => {
  it.each([
    [null, []],
    ["", []],
    ["not json", []],
    ["{}", []],
    ['"records"', []],
    ["[1, null]", []],
    ['["devices"]', ["devices"]],
    ['["infrastructure"]', []],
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
  // A literal, not derived from the menu: Coverage and claims, Changesets and
  // Infrastructure are left out until their issues build them.
  const entries = MENU_GROUPS.flatMap((group) => group.entries.map((entry) => entry.to));
  expect(entries).toEqual([...DEVICES, "/orders", "/locations", "/people", "/products", "/suppliers"]);
  expect(MENU_GROUPS.map((group) => group.id)).toEqual(["devices", "records"]);
});

it.each([
  ["administrator", [...DEVICES, "/orders", "/locations", "/people", "/products", "/suppliers"]],
  // A user never sees costs or receipts (rule 11): no Orders entry, not a disabled one.
  ["user", [...DEVICES, "/locations", "/people", "/products", "/suppliers"]],
  [null, [...DEVICES, "/locations", "/people", "/products", "/suppliers"]],
  ["owner", [...DEVICES, "/locations", "/people", "/products", "/suppliers"]],
])("a %s is shown %j", (role, expected) => {
  expect(menuFor(role).flatMap((group) => group.entries.map((entry) => entry.to))).toEqual(expected);
});
