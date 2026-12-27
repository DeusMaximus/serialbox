import { describe, expect, it } from "vitest";

import type { Place, Product } from "../api/types";
import {
  characters,
  endOfLife,
  endOfLifeBody,
  IDENTITY_FIELDS,
  matchesFilter,
  placeAndDescendants,
  placePaths,
  planEdit,
  stored,
} from "./records";

/** What an edit form sends (#258's edit rule, `docs/m1.md` → the conventions):
 *  only what changed; a changed name as a rename or as a correction, as the
 *  person chose; and a correction wherever a recorded identity fact is changed
 *  or cleared, never where one is filled in for the first time. */

describe("stored: a field as the server keeps it", () => {
  it.each([
    [null, null],
    [undefined, null],
    ["", null],
    ["   ", null],
    ["\t\n", null],
    ["  ATLAS  ", "ATLAS"],
    ["Bay 3", "Bay 3"],
  ])("%j is %j", (value, expected) => {
    expect(stored(value)).toBe(expected);
  });
});

it("a name's length is counted in characters, as Python counts them", () => {
  expect(characters("ab")).toBe(2);
  expect(characters("😀")).toBe(1);
  expect("😀".length).toBe(2);
});

it("the identity facts are the server's five", () => {
  // `_IDENTITY` in backend/app/services/records.py, restated as a literal.
  expect([...IDENTITY_FIELDS].sort()).toEqual(
    ["kind", "manufacturer_party_id", "model_number", "name", "slot_type"].sort(),
  );
});

describe("planEdit", () => {
  const place = { name: "Garage", kind: "room", parent_id: "p1", notes: null };

  it("an unchanged form sends nothing and corrects nothing", () => {
    expect(planEdit(place, { name: "Garage", kind: "room", parent_id: "p1", notes: null }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it("a new name is a rename and needs no reason", () => {
    expect(planEdit(place, { name: "Workshop" }, "rename")).toEqual({
      body: { rename: "Workshop" },
      corrections: [],
    });
  });

  it("a name recorded wrongly is sent as name and is a correction", () => {
    expect(planEdit(place, { name: "Garaje" }, "correct")).toEqual({
      body: { name: "Garaje" },
      corrections: ["name"],
    });
  });

  it("the choice of rename or correction is ignored while the name is unchanged", () => {
    expect(planEdit(place, { name: "Garage" }, "correct")).toEqual({ body: {}, corrections: [] });
  });

  it("changing a recorded kind is a correction", () => {
    expect(planEdit(place, { kind: "shelf" }, "rename")).toEqual({
      body: { kind: "shelf" },
      corrections: ["kind"],
    });
  });

  it("moving a place or changing its notes is no correction", () => {
    expect(planEdit(place, { parent_id: null, notes: "Left side" }, "rename")).toEqual({
      body: { parent_id: null, notes: "Left side" },
      corrections: [],
    });
  });

  const product = { name: "DS920+", model_number: null, manufacturer_party_id: "m1" };

  it("filling in a model number nobody recorded is an ordinary update", () => {
    expect(planEdit(product, { model_number: "DS920+" }, "rename")).toEqual({
      body: { model_number: "DS920+" },
      corrections: [],
    });
  });

  it("changing a recorded maker is a correction", () => {
    expect(planEdit(product, { manufacturer_party_id: "m2" }, "rename")).toEqual({
      body: { manufacturer_party_id: "m2" },
      corrections: ["manufacturer_party_id"],
    });
  });

  it("clearing a recorded maker is a correction, sent as null", () => {
    expect(planEdit(product, { manufacturer_party_id: null }, "rename")).toEqual({
      body: { manufacturer_party_id: null },
      corrections: ["manufacturer_party_id"],
    });
  });

  it("clearing a recorded slot type and filling another field: one correction", () => {
    const slot = { name: "M.2 slot 1", slot_type: "m2-2280", sort_order: 0 };
    expect(planEdit(slot, { name: "M.2 slot A", slot_type: null }, "correct")).toEqual({
      body: { name: "M.2 slot A", slot_type: null },
      corrections: ["name", "slot_type"],
    });
  });

  it("a rename beside a kind correction sends both, and only the kind is corrected", () => {
    expect(planEdit(place, { name: "Workshop", kind: "site" }, "rename")).toEqual({
      body: { rename: "Workshop", kind: "site" },
      corrections: ["kind"],
    });
  });
});

function place(id: string, name: string, parent_id: string | null, archived = false): Place {
  return {
    id,
    name,
    parent_id,
    kind: "other",
    notes: null,
    archived_at: archived ? "2026-12-01T00:00:00Z" : null,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  };
}

describe("place paths", () => {
  // Three deep, an archived middle, and a second top-level tree.
  const places = [
    place("home", "Home", null),
    place("garage", "Garage", "home", true),
    place("box", "Spares box", "garage"),
    place("cabin", "Cabin", null),
  ];

  it("names every place from the top down, through an archived parent", () => {
    const paths = placePaths(places);
    expect(paths.get("box")).toEqual(["Home", "Garage", "Spares box"]);
    expect(paths.get("garage")).toEqual(["Home", "Garage"]);
    expect(paths.get("home")).toEqual(["Home"]);
    expect(paths.get("cabin")).toEqual(["Cabin"]);
  });

  it("a parent the reader cannot see ends the path", () => {
    expect(placePaths([place("box", "Spares box", "unseen")]).get("box")).toEqual(["Spares box"]);
  });

  it("a loop ends the path rather than hanging", () => {
    const paths = placePaths([place("a", "A", "b"), place("b", "B", "a")]);
    expect(paths.get("a")).toEqual(["B", "A"]);
  });

  it("a place's own subtree is itself and everything under it, at any depth", () => {
    expect([...placeAndDescendants(places, "home")].sort()).toEqual(["box", "garage", "home"]);
    expect([...placeAndDescendants(places, "box")]).toEqual(["box"]);
    expect([...placeAndDescendants(places, "cabin")]).toEqual(["cabin"]);
  });

  it("a loop the server would refuse still ends the walk", () => {
    const loop = [place("a", "A", "b"), place("b", "B", "a")];
    expect([...placeAndDescendants(loop, "a")].sort()).toEqual(["a", "b"]);
  });
});

function eol(
  precision: Product["end_of_life_precision"],
  from: string | null,
  to: string | null,
): Pick<Product, "end_of_life_on" | "end_of_life_on_latest" | "end_of_life_precision"> {
  return { end_of_life_precision: precision, end_of_life_on: from, end_of_life_on_latest: to };
}

describe("end of life", () => {
  it("unknown is not recorded, never a day", () => {
    expect(endOfLife(eol("unknown", null, null))).toEqual({ known: "unknown" });
  });

  it("exact is the one day", () => {
    expect(endOfLife(eol("exact", "2027-06-30", "2027-06-30"))).toEqual({
      known: "exact",
      on: "2027-06-30",
    });
  });

  it("approximate is the range", () => {
    expect(endOfLife(eol("approximate", "2027-01-01", "2027-12-31"))).toEqual({
      known: "approximate",
      from: "2027-01-01",
      to: "2027-12-31",
    });
  });

  it("the precision decides, not a date standing alone", () => {
    expect(endOfLife(eol("unknown", "2027-01-01", null))).toEqual({ known: "unknown" });
  });

  it("each choice sends both dates, and unknown sends two nulls", () => {
    expect(endOfLifeBody({ known: "unknown" })).toEqual({
      end_of_life_on: null,
      end_of_life_on_latest: null,
    });
    expect(endOfLifeBody({ known: "exact", on: "2027-06-30" })).toEqual({
      end_of_life_on: "2027-06-30",
      end_of_life_on_latest: "2027-06-30",
    });
    expect(endOfLifeBody({ known: "approximate", from: "2027-01-01", to: "2027-12-31" })).toEqual({
      end_of_life_on: "2027-01-01",
      end_of_life_on_latest: "2027-12-31",
    });
  });
});

describe("a list's filter", () => {
  it.each([
    ["", true],
    ["   ", true],
    ["garage", true],
    ["GARAGE box", true],
    ["box garage", true],
    ["shed", false],
    ["garage shed", false],
  ])("%j against 'Home › Garage › Spares box' is %s", (query, expected) => {
    expect(matchesFilter("Home › Garage › Spares box", query)).toBe(expected);
  });
});
