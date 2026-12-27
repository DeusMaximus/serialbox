import { describe, expect, it } from "vitest";

import { MENU_GROUPS, parseCollapsed, serializeCollapsed } from "./menu";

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
  // A literal, not derived from the menu: Devices, Orders, Coverage and claims,
  // Changesets and Infrastructure are left out until their issues build them.
  const entries = MENU_GROUPS.flatMap((group) => group.entries.map((entry) => entry.to));
  expect(entries).toEqual(["/locations", "/people", "/products", "/suppliers"]);
  expect(MENU_GROUPS.map((group) => group.id)).toEqual(["records"]);
});
