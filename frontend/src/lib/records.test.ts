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
  type FormInput,
  type NameChange,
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

/** Every field in `after` changed by the person, through a control whose
 *  rendered text was the stored text: what an edit sends and what it corrects.
 *  The record of input is driven on its own below. */
function sent(before: object, after: Record<string, string | number | boolean | null>, change: NameChange) {
  const { body, corrections } = planEdit(before, after, change, typed(after));
  return { body, corrections };
}

function typed(after: object, rendered: Record<string, string> = {}): FormInput {
  return {
    changed: new Set(Object.keys(after)),
    rendered: new Map(Object.entries(rendered)),
    now: after,
  };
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

describe("planEdit: only what the person changed is sent", () => {
  // The control's value can differ from the stored text with no input at all:
  // a textarea reads CRLF as LF on blur, a one-line input drops line breaks,
  // a select shows an option the stored value is not. `after` here is what the
  // form then holds; the field is not in `changed`, so nothing is sent.
  it.each([
    ["notes", "line one\r\nline two", "line one\nline two"],
    ["model_number", "MODEL\r\nNUMBER", "MODELNUMBER"],
    ["notes", "\uFEFFkeep note", "keep note"],
    ["model_number", "\x1cMODEL", "\x1cMODEL"],
    ["parent_id", "p-archived", null],
  ] as const)("untouched %s stored as %j and held as %j is not sent", (field, recorded, held) => {
    const before = { name: "Sam", [field]: recorded };
    const input: FormInput = { changed: new Set(["name"]), rendered: new Map(), now: {} };
    const plan = planEdit(before, { name: "Sam Example", [field]: held }, "rename", input);
    expect(plan.body).toEqual({ rename: "Sam Example" });
    expect(plan.corrections).toEqual([]);
  });

  it("an identity fact the person did not touch asks for no correction", () => {
    const before = { name: "Hub", model_number: "MODEL\r\nNUMBER", notes: null };
    const input: FormInput = { changed: new Set(["notes"]), rendered: new Map(), now: {} };
    const plan = planEdit(
      before,
      { name: "Hub", model_number: "MODELNUMBER", notes: "changed" },
      "rename",
      input,
    );
    expect(plan.body).toEqual({ notes: "changed" });
    expect(plan.corrections).toEqual([]);
    expect(plan.nameChanged).toBe(false);
  });

  it("a field typed into and put back as the control showed it is not sent", () => {
    // The textarea rendered the stored CRLF as LF; the person typed and then
    // restored what they saw.
    const before = { notes: "line one\r\nline two" };
    const after = { notes: "line one\nline two" };
    expect(planEdit(before, after, "rename", typed(after, { notes: "line one\nline two" })).body).toEqual({});
  });

  it("a field typed into and put back as the server would store it is not sent", () => {
    // A trailing space the server strips: what it would store is what it holds.
    const after = { name: stored("Sam ") };
    const plan = planEdit({ name: "Sam" }, after, "rename", typed({ name: "Sam " }, { name: "Sam" }));
    expect(plan.body).toEqual({});
    expect(plan.nameChanged).toBe(false);
  });

  it("whitespace alone typed into an unknown field is not sent", () => {
    const after = { model_number: stored(" \t\x85 ") };
    expect(planEdit({ model_number: null }, after, "rename", typed({ model_number: " \t\x85 " }, { model_number: "" })).body).toEqual({});
  });

  it.each([
    ["null", null],
    ["empty", ""],
  ])("a %s field typed into and then cleared is not sent", (_label, recorded) => {
    const after = { slot_type: stored("") };
    expect(planEdit({ slot_type: recorded }, after, "rename", typed({ slot_type: "" }, { slot_type: "" })).body).toEqual({});
  });

  it("a first entry is sent stripped, and is no correction", () => {
    expect(sent({ model_number: null }, { model_number: stored("  MODEL-2\x85") }, "rename")).toEqual({
      body: { model_number: "MODEL-2" },
      corrections: [],
    });
  });

  it("a change to a recorded fact is sent stripped and is a correction", () => {
    expect(sent({ model_number: "MODEL\r\nNUMBER" }, { model_number: stored("MODEL-2 ") }, "rename")).toEqual({
      body: { model_number: "MODEL-2" },
      corrections: ["model_number"],
    });
  });

  it("a byte-order mark removed by the person is a change, and a correction", () => {
    expect(sent({ model_number: "\uFEFFMODEL" }, { model_number: stored("MODEL") }, "rename")).toEqual({
      body: { model_number: "MODEL" },
      corrections: ["model_number"],
    });
  });

  it("clearing a recorded fact that is only whitespace is sent, and is a correction", () => {
    // What the server would store of the cleared field (null) is not what it
    // holds (" "), and the control showed " ": a deliberate clear is never
    // mistaken for no change, whatever the strip set.
    const plan = planEdit(
      { model_number: " " },
      { model_number: stored("") },
      "rename",
      typed({ model_number: "" }, { model_number: " " }),
    );
    expect(plan.body).toEqual({ model_number: null });
    expect(plan.corrections).toEqual(["model_number"]);
  });

  it("clearing a recorded fact is sent as null and is a correction", () => {
    expect(sent({ manufacturer_party_id: "m1" }, { manufacturer_party_id: null }, "rename")).toEqual({
      body: { manufacturer_party_id: null },
      corrections: ["manufacturer_party_id"],
    });
  });

  it("the name counts as changed only when the person changed it to something else", () => {
    const untouched: FormInput = { changed: new Set(), rendered: new Map(), now: {} };
    expect(planEdit({ name: "Sam" }, { name: "Sam" }, "rename", untouched).nameChanged).toBe(false);
    expect(planEdit({ name: "Sam\r\n" }, { name: "Sam" }, "rename", untouched).nameChanged).toBe(false);
    expect(planEdit({ name: "Sam" }, { name: "Sam Example" }, "rename", typed({ name: "Sam Example" })).nameChanged).toBe(true);
    expect(planEdit({ name: "Sam" }, { name: "Sam" }, "rename", typed({ name: "Sam" })).nameChanged).toBe(false);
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
