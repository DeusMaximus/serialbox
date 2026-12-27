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
import { recordStrip } from "./serviceText";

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
    // The request model's set, not trim()'s: it keeps a byte-order mark…
    ["\uFEFFkeep note", "\uFEFFkeep note"],
    ["\uFEFF", "\uFEFF"],
    // …and U+001C–U+001F, which Python's str.strip() would remove…
    ["\x1cMODEL\x1f", "\x1cMODEL\x1f"],
    // …and strips U+0085, which trim() keeps, and the rest of White_Space.
    ["\x85MODEL\x85", "MODEL"],
    ["\u00a0\u2007\u202f\u3000Bay\u2028\u2029", "Bay"],
    ["\x85", null],
  ])("%j is %j", (value, expected) => {
    expect(stored(value)).toBe(expected);
  });
});

it("the strip is the request model's, over every code point", () => {
  // Measured against `EditPerson` in backend/app/schemas/records.py at #263:
  // each code point on both sides of "a", kept or stripped. Unicode's
  // White_Space, which pydantic's core trims; restated as a literal.
  const SERVER = [
    0x9, 0xa, 0xb, 0xc, 0xd, 0x20, 0x85, 0xa0, 0x1680, 0x2000, 0x2001, 0x2002, 0x2003,
    0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a, 0x2028, 0x2029, 0x202f, 0x205f,
    0x3000,
  ];
  const stripped: number[] = [];
  for (let cp = 1; cp < 0x110000; cp++) {
    if (cp >= 0xd800 && cp <= 0xdfff) continue;
    const c = String.fromCodePoint(cp);
    if (recordStrip(`${c}a${c}`) === "a") stripped.push(cp);
  }
  expect(stripped).toEqual(SERVER);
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

/** What an edit sends and what it corrects; whether the name changed is
 *  asserted on its own below. */
function sent(...args: Parameters<typeof planEdit>) {
  const { body, corrections } = planEdit(...args);
  return { body, corrections };
}

describe("planEdit", () => {
  const place = { name: "Garage", kind: "room", parent_id: "p1", notes: null };

  it("an unchanged form sends nothing and corrects nothing", () => {
    expect(sent(place, { name: "Garage", kind: "room", parent_id: "p1", notes: null }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it("a new name is a rename and needs no reason", () => {
    expect(sent(place, { name: "Workshop" }, "rename")).toEqual({
      body: { rename: "Workshop" },
      corrections: [],
    });
  });

  it("a name recorded wrongly is sent as name and is a correction", () => {
    expect(sent(place, { name: "Garaje" }, "correct")).toEqual({
      body: { name: "Garaje" },
      corrections: ["name"],
    });
  });

  it("the choice of rename or correction is ignored while the name is unchanged", () => {
    expect(sent(place, { name: "Garage" }, "correct")).toEqual({ body: {}, corrections: [] });
  });

  it("changing a recorded kind is a correction", () => {
    expect(sent(place, { kind: "shelf" }, "rename")).toEqual({
      body: { kind: "shelf" },
      corrections: ["kind"],
    });
  });

  it("moving a place or changing its notes is no correction", () => {
    expect(sent(place, { parent_id: null, notes: "Left side" }, "rename")).toEqual({
      body: { parent_id: null, notes: "Left side" },
      corrections: [],
    });
  });

  const product = { name: "DS920+", model_number: null, manufacturer_party_id: "m1" };

  it("filling in a model number nobody recorded is an ordinary update", () => {
    expect(sent(product, { model_number: "DS920+" }, "rename")).toEqual({
      body: { model_number: "DS920+" },
      corrections: [],
    });
  });

  it("changing a recorded maker is a correction", () => {
    expect(sent(product, { manufacturer_party_id: "m2" }, "rename")).toEqual({
      body: { manufacturer_party_id: "m2" },
      corrections: ["manufacturer_party_id"],
    });
  });

  it("clearing a recorded maker is a correction, sent as null", () => {
    expect(sent(product, { manufacturer_party_id: null }, "rename")).toEqual({
      body: { manufacturer_party_id: null },
      corrections: ["manufacturer_party_id"],
    });
  });

  it("clearing a recorded slot type and filling another field: one correction", () => {
    const slot = { name: "M.2 slot 1", slot_type: "m2-2280", sort_order: 0 };
    expect(sent(slot, { name: "M.2 slot A", slot_type: null }, "correct")).toEqual({
      body: { name: "M.2 slot A", slot_type: null },
      corrections: ["name", "slot_type"],
    });
  });

  it("a rename beside a kind correction sends both, and only the kind is corrected", () => {
    expect(sent(place, { name: "Workshop", kind: "site" }, "rename")).toEqual({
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

describe("planEdit: a field the person did not change is never sent", () => {
  // The stored text as the API keeps it, spelled in ways trim() and the server
  // read differently, and the form holding it untouched.
  it.each([
    ["a leading byte-order mark", "\uFEFFkeep note"],
    ["a trailing byte-order mark", "keep note\uFEFF"],
    ["a separator Python would strip", "\x1ckeep note"],
    ["a line break inside", "line one\nline two"],
  ])("untouched notes with %s", (_label, notes) => {
    const person = { name: "Sam", notes };
    const plan = planEdit(person, { name: "Sam Example", notes: stored(notes) }, "rename");
    expect(plan.body).toEqual({ rename: "Sam Example" });
    expect(plan.corrections).toEqual([]);
  });

  it("an untouched identity fact with a byte-order mark asks for no correction", () => {
    const product = { name: "Hub", model_number: "\uFEFFMODEL", notes: null };
    const plan = planEdit(
      product,
      { name: "Hub", model_number: stored("\uFEFFMODEL"), notes: stored("Bought second-hand") },
      "rename",
    );
    expect(plan.body).toEqual({ notes: "Bought second-hand" });
    expect(plan.corrections).toEqual([]);
  });

  it("an identity fact the server would store unchanged is no change", () => {
    // U+0085 and ordinary spaces at the edges: the server strips them, so
    // the model number it would store is the one already recorded.
    const product = { name: "Hub", model_number: "MODEL" };
    expect(sent(product, { name: "Hub", model_number: stored("\x85 MODEL \x85") }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it("a stored edge the server would strip is compared as the server stores it", () => {
    // A row the API could not have written (a migration's, an import's): its
    // notes compare as their stripped text, so leaving them is no change.
    expect(sent({ notes: "  kept  " }, { notes: stored("  kept  ") }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it.each([
    ["null", null],
    ["empty", ""],
  ])("a %s field typed in and then cleared is no change", (_label, recorded) => {
    // The form opened with "" for it; the person typed and cleared it again.
    expect(sent({ slot_type: recorded }, { slot_type: stored("") }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it("whitespace alone typed into an unknown field is no change", () => {
    expect(sent({ model_number: null }, { model_number: stored(" \t\x85 ") }, "rename")).toEqual({
      body: {},
      corrections: [],
    });
  });

  it("a stored fact that is only whitespace is still recorded: changing it is a correction", () => {
    // The server counts a fact as recorded by the stored value being there,
    // stripped or not (`getattr(row, field) is not None`).
    expect(sent({ model_number: " " }, { model_number: stored("MODEL") }, "rename")).toEqual({
      body: { model_number: "MODEL" },
      corrections: ["model_number"],
    });
  });

  it("a real change is sent as the server would store it, and a recorded fact changed is a correction", () => {
    expect(
      sent({ model_number: "\uFEFFMODEL" }, { model_number: stored("  MODEL-2\x85") }, "rename"),
    ).toEqual({ body: { model_number: "MODEL-2" }, corrections: ["model_number"] });
  });

  it("a byte-order mark removed by the person is a change, and a correction of a recorded fact", () => {
    expect(sent({ model_number: "\uFEFFMODEL" }, { model_number: stored("MODEL") }, "rename")).toEqual({
      body: { model_number: "MODEL" },
      corrections: ["model_number"],
    });
  });

  it("the name counts as changed only when what the server would store differs", () => {
    expect(planEdit({ name: "\uFEFFSam" }, { name: stored("\uFEFFSam") }, "rename").nameChanged).toBe(false);
    expect(planEdit({ name: "Sam" }, { name: stored(" Sam\x85") }, "rename").nameChanged).toBe(false);
    expect(planEdit({ name: "Sam" }, { name: stored("\uFEFFSam") }, "rename").nameChanged).toBe(true);
    expect(planEdit({ name: "Sam" }, { notes: null }, "rename").nameChanged).toBe(false);
  });
});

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
