import { describe, expect, it } from "vitest";

import type { ItemCounts, ItemSlot, TagSettings, TreeNode } from "../api/types";
import containmentRules from "./__fixtures__/containment-rules.json";
import {
  containmentRule,
  dayBody,
  dayOf,
  entryOf,
  entryPath,
  menuEntries,
  nextTag,
  nodeAndBelow,
  occurrence,
  shortPath,
  tagsInUse,
  takesParts,
  NO_TAG_DRAFT,
  settledEdits,
  tagDraftAnswered,
  tagDraftEdited,
  tagDraftRead,
  tagDraftRefused,
  tagDraftSent,
  tagSettingsEdit,
  treeRows,
  unitCount,
} from "./items";

/** What the Devices screens decide before they draw or send anything (#264). */

const COUNTS: ItemCounts = { systems: 0, phones_tablets: 0, parts: 0, accessories: 0, expansions: 0 };

const shown = (counts: ItemCounts | undefined, current = "/") => menuEntries(counts, current).shown.map((row) => row.entry);

describe("the Devices menu's empty-entry rule", () => {
  it("hides an empty entry that may hide, and never one that always shows", () => {
    expect(shown(COUNTS)).toEqual(["systems", "parts", "accessories"]);
    expect(menuEntries(COUNTS, "/").hidden.map((row) => row.entry)).toEqual(["phones_tablets", "expansions"]);
  });

  it("shows an entry once it has something in it", () => {
    expect(shown({ ...COUNTS, expansions: 1 })).toEqual(["systems", "parts", "accessories", "expansions"]);
    expect(shown({ ...COUNTS, phones_tablets: 3 })).toEqual(["systems", "phones_tablets", "parts", "accessories"]);
  });

  it("hides nothing while the counts are unknown (rule 6: unknown is not zero)", () => {
    expect(shown(undefined)).toEqual(["systems", "phones_tablets", "parts", "accessories", "expansions"]);
    expect(menuEntries(undefined, "/").hidden).toEqual([]);
  });

  it("keeps the entry the person is on, even when it is empty", () => {
    expect(shown(COUNTS, "/expansions")).toContain("expansions");
    expect(shown(COUNTS, "/expansions")).not.toContain("phones_tablets");
  });
});

describe("an item's kind decides its list and whether it takes parts", () => {
  it.each([
    ["device", "systems", "/systems"],
    ["assembly", "systems", "/systems"],
    ["part", "parts", "/parts"],
    ["accessory", "accessories", "/accessories"],
    ["expansion", "expansions", "/expansions"],
  ] as const)("a %s goes back to %s", (form, entry, path) => {
    expect(entryOf(form)).toBe(entry);
    expect(entryPath(entryOf(form))).toBe(path);
  });

  it("everything but an accessory takes parts (rule 1)", () => {
    expect(takesParts("accessory")).toBe(false);
    expect(takesParts(null)).toBe(false);
    for (const form of ["device", "assembly", "part", "expansion"] as const) expect(takesParts(form)).toBe(true);
  });
});

describe("a row's short path", () => {
  it("is nothing for a loose item and for a masked path", () => {
    expect(shortPath([])).toBeNull();
    expect(shortPath(null)).toBeNull();
  });

  it("names the slot, the parent and the root, at depth", () => {
    const path = [
      { item_id: "b", name: "Board", slot_id: "s2", slot: "M.2 slot 2" },
      { item_id: "c", name: "Case", slot_id: null, slot: null },
      { item_id: "a", name: "ATLAS", slot_id: null, slot: null },
    ];
    expect(shortPath(path)).toEqual({ slot: "M.2 slot 2", parent: "Board", root: "ATLAS" });
    expect(shortPath(path.slice(2))).toEqual({ slot: null, parent: "ATLAS", root: null });
  });
});

const TAGS: TagSettings = {
  asset_tag_auto: true,
  asset_tag_digits: 5,
  asset_tag_next: 19,
  asset_tag_prefix: "LAB",
  asset_tags_systems: true,
  asset_tags_parts: false,
  asset_tags_accessories: true,
  asset_tags_expansions: false,
  sections: [],
};

describe("the tag field follows the tag setting (asset_tags.enabled)", () => {
  it("defers to the kind's switch when neither category nor section says", () => {
    expect(tagsInUse("device", null, null, TAGS)).toBe(true);
    expect(tagsInUse("assembly", null, null, TAGS)).toBe(true);
    expect(tagsInUse("part", null, null, TAGS)).toBe(false);
    expect(tagsInUse("accessory", { asset_tags_in_use: null }, { asset_tags_in_use: null }, TAGS)).toBe(true);
    expect(tagsInUse("expansion", null, null, TAGS)).toBe(false);
  });

  it("a section's own setting beats the kind's, and a category's beats both", () => {
    expect(tagsInUse("part", null, { asset_tags_in_use: true }, TAGS)).toBe(true);
    expect(tagsInUse("device", null, { asset_tags_in_use: false }, TAGS)).toBe(false);
    expect(tagsInUse("part", { asset_tags_in_use: false }, { asset_tags_in_use: true }, TAGS)).toBe(false);
    expect(tagsInUse("part", { asset_tags_in_use: true }, { asset_tags_in_use: false }, TAGS)).toBe(true);
  });

  it("previews the next tag zero-filled to the digits", () => {
    expect(nextTag(TAGS)).toBe("LAB00019");
    expect(nextTag({ ...TAGS, asset_tag_prefix: "", asset_tag_digits: 1, asset_tag_next: 123 })).toBe("123");
  });
});

describe("dated facts", () => {
  it("reads each recorded shape back", () => {
    expect(dayOf("2025-01-01", null, "exact")).toEqual({ known: "exact", on: "2025-01-01" });
    expect(dayOf("2025-01-01", "2025-03-31", "approximate")).toEqual({ known: "approximate", from: "2025-01-01", to: "2025-03-31" });
    expect(dayOf(null, null, "unknown")).toEqual({ known: "unknown" });
  });

  it("sends a fact under its own two names: a day as both, unknown as two nulls", () => {
    expect(dayBody("manufactured_on", { known: "exact", on: "2024-06-01" })).toEqual({
      manufactured_on: "2024-06-01",
      manufactured_on_latest: "2024-06-01",
    });
    expect(dayBody("manufactured_on", { known: "unknown" })).toEqual({ manufactured_on: null, manufactured_on_latest: null });
  });

  it("sends an unknown occurrence as nothing at all (rules 5 and 6)", () => {
    expect(occurrence({ known: "unknown" })).toEqual({});
    expect(occurrence({ known: "exact", on: "2025-02-01" })).toEqual({ occurred_at: "2025-02-01" });
    expect(occurrence({ known: "approximate", from: "2025-02-01", to: "2025-03-01" })).toEqual({
      occurred_at: "2025-02-01",
      occurred_at_latest: "2025-03-01",
    });
  });
});

const node = (item_id: string, parent: string | null, depth: number, slot: [string, string] | null = null): TreeNode => ({
  item_id,
  name: item_id.toUpperCase(),
  form: depth === 0 ? "assembly" : "part",
  parent_item_id: parent,
  installation_id: parent ? `i-${item_id}` : null,
  slot_id: slot?.[0] ?? null,
  slot: slot?.[1] ?? null,
  purpose: null,
  depth,
});

const slot = (id: string, name: string, sort_order: number): ItemSlot => ({
  id,
  product_slot_id: null,
  name,
  slot_type: null,
  sort_order,
});

describe("the tree as drawn", () => {
  // ATLAS ⊃ case ⊃ board ⊃ drive in M.2 slot 2; a second drive in the case.
  // The server orders by depth, so the rows arrive breadth first.
  const NODES = [
    node("atlas", null, 0),
    node("case", "atlas", 1),
    node("board", "case", 2),
    node("hdd", "case", 2),
    node("nvme", "board", 3, ["m2-2", "M.2 slot 2"]),
  ];
  const SLOTS = new Map<string, ItemSlot[] | undefined>([
    ["atlas", []],
    ["case", undefined],
    ["board", [slot("m2-1", "M.2 slot 1", 0), slot("m2-2", "M.2 slot 2", 1)]],
    ["hdd", []],
    ["nvme", []],
  ]);

  it("puts each node's children under it, depth first", () => {
    expect(treeRows(NODES, SLOTS).map((row) => row.item_id)).toEqual(["atlas", "case", "board", "nvme", "hdd"]);
  });

  it("marks the free slots, unread slots as unknown, and a node with none", () => {
    const rows = new Map(treeRows(NODES, SLOTS).map((row) => [row.item_id, row]));
    expect(rows.get("board")?.free?.map((free) => free.id)).toEqual(["m2-1"]);
    expect(rows.get("case")?.free).toBeNull();
    expect(rows.get("case")?.noSlots).toBe(false);
    expect(rows.get("atlas")?.noSlots).toBe(true);
    expect(rows.get("atlas")?.free).toEqual([]);
  });

  it("orders children by their parent's slot order, then the unslotted by name", () => {
    const nodes = [
      node("board", null, 0),
      node("z", "board", 1),
      node("b", "board", 1, ["m2-2", "M.2 slot 2"]),
      node("a", "board", 1),
      node("c", "board", 1, ["m2-1", "M.2 slot 1"]),
    ];
    const slots = new Map([["board", [slot("m2-1", "M.2 slot 1", 0), slot("m2-2", "M.2 slot 2", 1)]]]);
    expect(treeRows(nodes, slots).map((row) => row.item_id)).toEqual(["board", "c", "b", "a", "z"]);
  });

  it("drops no node, even one whose parent is missing", () => {
    expect(treeRows([node("atlas", null, 0), node("lost", "gone", 1)], new Map()).map((row) => row.item_id)).toEqual([
      "atlas",
      "lost",
    ]);
    expect(treeRows([], new Map())).toEqual([]);
  });

  it("knows what is under a node, at depth, whatever order the rows come in", () => {
    expect([...nodeAndBelow(NODES, "case")].sort()).toEqual(["board", "case", "hdd", "nvme"]);
    expect([...nodeAndBelow(NODES, "board")].sort()).toEqual(["board", "nvme"]);
    expect([...nodeAndBelow(NODES, "nvme")]).toEqual(["nvme"]);
    expect([...nodeAndBelow([...NODES].reverse(), "case")].sort()).toEqual(["board", "case", "hdd", "nvme"]);
  });
});

describe("a containment refusal is matched to its rule by the server's exact sentence", () => {
  it.each(Object.entries(containmentRules.rules))("%s", (rule, sentence) => {
    expect(containmentRule(sentence)).toBe(rule);
  });

  it("matches nothing else", () => {
    expect(containmentRule(undefined)).toBeNull();
    expect(containmentRule("")).toBeNull();
    expect(containmentRule(`${containmentRules.rules.occupied} `)).toBeNull();
    expect(containmentRule("slot_id is occupied")).toBeNull();
  });

  it("the fixture is not empty", () => {
    expect(Object.keys(containmentRules.rules)).toContain("occupied");
    expect(Object.keys(containmentRules.rules)).toContain("loop");
  });
});

describe("a kit's unit count as typed", () => {
  it("takes a whole number from 1, digits only, between spaces", () => {
    expect(unitCount("1")).toBe(1);
    expect(unitCount(" 12 ")).toBe(12);
    expect(unitCount("2147483647")).toBe(2_147_483_647);
  });

  it("refuses rather than rounds, truncates or defaults", () => {
    for (const text of ["", "  ", "0", "00", "-1", "2.5", "2.0", "1e2", "0x10", "+3", "2147483648", "1 2"]) {
      expect(unitCount(text), text).toBeNull();
    }
  });
});

describe("a tag settings save sends only what was edited", () => {
  const saved: TagSettings = {
    asset_tag_auto: true,
    asset_tag_prefix: "LAB",
    asset_tag_digits: 5,
    asset_tag_next: 18,
    asset_tags_systems: true,
    asset_tags_parts: false,
    asset_tags_accessories: false,
    asset_tags_expansions: false,
    sections: [],
  };

  it("leaves out a control the person did not touch, though another tab moved it", () => {
    // Read when the next number was 17; another tab has since advanced it to 18.
    expect(tagSettingsEdit(saved, { asset_tags_parts: true })).toEqual({ asset_tags_parts: true });
  });

  it("sends an edited number as a number, and nothing edited back to what is saved", () => {
    expect(tagSettingsEdit(saved, { asset_tag_digits: "6", asset_tag_next: "18", asset_tag_prefix: "LAB" })).toEqual({
      asset_tag_digits: 6,
    });
    expect(tagSettingsEdit(saved, {})).toEqual({});
  });

  it("sends a switch turned off, and an emptied prefix", () => {
    expect(tagSettingsEdit(saved, { asset_tag_auto: false, asset_tag_prefix: "", asset_tags_systems: false })).toEqual({
      asset_tag_auto: false,
      asset_tag_prefix: "",
      asset_tags_systems: false,
    });
  });
});

describe("a tag settings save settles only what it sent", () => {
  it("keeps a control edited while the save was on its way, and settles the rest", () => {
    const sent = { asset_tags_parts: true, asset_tag_prefix: "LAB" };
    const now = { asset_tags_parts: true, asset_tag_prefix: "LABX", asset_tag_digits: "6" };
    expect(settledEdits(now, sent)).toEqual({ asset_tag_prefix: "LABX", asset_tag_digits: "6" });
    expect(settledEdits(sent, sent)).toEqual({});
  });
});

describe("the tag settings draft: each control whose entered value differs from what is saved", () => {
  const saved: TagSettings = {
    asset_tag_auto: true,
    asset_tag_prefix: "LAB",
    asset_tag_digits: 5,
    asset_tag_next: 148,
    asset_tags_systems: true,
    asset_tags_parts: false,
    asset_tags_accessories: false,
    asset_tags_expansions: false,
    sections: [],
  };
  const advanced = { ...saved, asset_tag_next: 178 };

  it("an edit is held; an edit back to the saved value is dropped, compared as sent", () => {
    let draft = tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_next: "149" });
    expect(draft.edits).toEqual({ asset_tag_next: "149" });
    draft = tagDraftEdited(draft, saved, { asset_tag_next: "0148" });
    expect(draft.edits).toEqual({});
    expect(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_next: "" }).edits).toEqual({ asset_tag_next: "" });
    expect(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tags_parts: false }).edits).toEqual({});
  });

  it("a control put back is not sent after a refetch moves what is saved (the briefed round's sequence)", () => {
    let draft = tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_next: "149" });
    draft = tagDraftEdited(draft, saved, { asset_tag_next: "148" });
    draft = tagDraftRead(draft, advanced);
    draft = tagDraftEdited(draft, advanced, { asset_tags_parts: true });
    expect(tagDraftSent(draft, advanced).body).toEqual({ asset_tags_parts: true });
  });

  it("a refetch drops each edit it now equals, and keeps the rest", () => {
    const draft = tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_next: "178", asset_tag_prefix: "SRV" });
    expect(tagDraftRead(draft, advanced).edits).toEqual({ asset_tag_prefix: "SRV" });
  });

  it("a save sent leaves the draft as shown and remembers what it sent", () => {
    const draft = tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tags_parts: true });
    const sent = tagDraftSent(draft, saved);
    expect(sent.body).toEqual({ asset_tags_parts: true });
    expect(sent.draft).toEqual({ edits: { asset_tags_parts: true }, sending: { asset_tags_parts: true } });
  });

  it("while a save is on its way, putting a sent control back to the saved value is an undo, and survives", () => {
    const sent = tagDraftSent(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tags_parts: true }), saved).draft;
    const undone = tagDraftEdited(sent, saved, { asset_tags_parts: false });
    expect(undone.edits).toEqual({ asset_tags_parts: false });
    // A refetch while it is on its way does not take the undo either.
    expect(tagDraftRead(undone, saved).edits).toEqual({ asset_tags_parts: false });
    const answer = { ...saved, asset_tags_parts: true };
    const after = tagDraftAnswered(undone, answer);
    expect(after).toEqual({ edits: { asset_tags_parts: false }, sending: null });
    expect(tagDraftSent(after, answer).body).toEqual({ asset_tags_parts: false });
  });

  it("while a save is on its way, an edit back to saved of a control it did not send is dropped", () => {
    const sent = tagDraftSent(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tags_parts: true }), saved).draft;
    const typed = tagDraftEdited(tagDraftEdited(sent, saved, { asset_tag_prefix: "X" }), saved, { asset_tag_prefix: "LAB" });
    expect(typed.edits).toEqual({ asset_tags_parts: true });
  });

  it("a save answered settles what it sent, keeps what was edited since, and reads the answer", () => {
    const sent = tagDraftSent(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_prefix: "SENT-" }), saved).draft;
    const later = tagDraftEdited(sent, saved, { asset_tag_prefix: "UNSENT-" });
    const answer = { ...saved, asset_tag_prefix: "SENT-" };
    expect(tagDraftAnswered(sent, answer)).toEqual(NO_TAG_DRAFT);
    expect(tagDraftAnswered(later, answer)).toEqual({ edits: { asset_tag_prefix: "UNSENT-" }, sending: null });
  });

  it("a save answered settles a control as sent even when the answer reads it otherwise", () => {
    const sent = tagDraftSent(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tag_prefix: "SENT-" }), saved).draft;
    expect(tagDraftAnswered(sent, { ...saved, asset_tag_prefix: "STORED-" })).toEqual(NO_TAG_DRAFT);
  });

  it("a save refused stores nothing: the draft stays, less an undo that only undid it", () => {
    const sent = tagDraftSent(tagDraftEdited(NO_TAG_DRAFT, saved, { asset_tags_parts: true, asset_tag_prefix: "SRV" }), saved)
      .draft;
    const undone = tagDraftEdited(sent, saved, { asset_tags_parts: false });
    expect(tagDraftRefused(undone, saved)).toEqual({ edits: { asset_tag_prefix: "SRV" }, sending: null });
  });
});
