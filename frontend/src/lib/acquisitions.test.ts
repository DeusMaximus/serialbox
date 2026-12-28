import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import type { Acquisition, Item, Line, NewLine, ReferenceCurrency } from "../api/types";
import {
  acquiredBody,
  appendOutcome,
  asShown,
  itemsToRead,
  lineBody,
  liveSnapshot,
  snapshotTyped,
  staleSnapshot,
  conversion,
  costState,
  lineEditDraft,
  newLine,
  newReceipt,
  newShare,
  planHeaderEdit,
  planLineEdit,
  snapshotElsewhere,
  snapshotShown,
  receiptBody,
  receiptErrors,
  receiptsOf,
  replacesFact,
  shareState,
  sharesExceed,
  takesFundedItem,
  uncertain,
  unfundable,
  type ReceiptDraft,
} from "./acquisitions";

/** The receipt screens' rules (#261, #278; `docs/m1.md` → *Acquisitions and item
 *  cost*): what a new receipt sends, what an edit sends and when it is a
 *  correction, what a conversion is offered in, and how an append whose answer
 *  never came is read back. */

const AUD: ReferenceCurrency = { reference_currency: "AUD", supported: true };

function draft(overrides: Partial<ReceiptDraft> = {}): ReceiptDraft {
  return { ...newReceipt(), currency: "USD", ...overrides };
}

function line(fields: Partial<Line> = {}): Line {
  return {
    id: "line-1",
    position: 1,
    kind: "item",
    description: null,
    amount: null,
    amount_minor: null,
    snapshot: null,
    shares: [],
    unallocated: null,
    unallocated_minor: null,
    ...fields,
  };
}

function share(id: string, item: string, allocated: string | null = null) {
  return { id, item_id: item, allocated, allocated_minor: allocated === null ? null : 1 };
}

const HEADER = {
  id: "r",
  kind: "purchase",
  currency: "USD",
  acquired_on: null,
  acquired_on_latest: null,
  acquired_precision: "unknown",
  seller_party_id: null,
  marketplace_party_id: null,
  seller_type: "unknown",
  condition: "unknown",
  order_reference: null,
  notes: null,
  created_at: "",
  updated_at: "",
} as const;

describe("what a line converts into", () => {
  it.each([
    [undefined, "USD", { offered: false, why: "unread" }],
    [{ reference_currency: null, supported: false }, "USD", { offered: false, why: "none" }],
    [{ reference_currency: "XAU", supported: false }, "USD", { offered: false, why: "unsupported" }],
    [AUD, "aud", { offered: false, why: "same" }],
    [AUD, "", { offered: false, why: "noCurrency" }],
    [AUD, "usd", { offered: true, currency: "AUD" }],
  ] as const)("reference %j, receipt %j", (reference, currency, expected) => {
    expect(conversion(reference, currency)).toEqual(expected);
  });
});

describe("a new receipt", () => {
  it("sends a sole share without a figure: it takes the whole line", () => {
    const body = receiptBody(
      draft({ lines: [{ ...newLine(), amount: "99.00", shares: [{ ...newShare(), name: "Drive", allocated: "5" }] }] }),
      AUD,
    );
    expect(body.lines[0].shares).toEqual([{ new_item: { form: "part", stage: "in_hand", name: "Drive" } }]);
  });

  it("leaves a blank bundle share out, which the server reads as unknown, never 0", () => {
    const shares = [
      { ...newShare(), name: "A", allocated: "129.00" },
      { ...newShare(), name: "B", allocated: "  " },
    ];
    const body = receiptBody(draft({ lines: [{ ...newLine(), amount: "258.00", shares }] }), AUD);
    expect(body.lines[0].shares?.map((s) => s.allocated)).toEqual(["129.00", undefined]);
    expect(body.lines[0].shares?.[1]).not.toHaveProperty("allocated");
  });

  it("sends the id an existing item was read as, not the text typed", () => {
    const existing = { ...newShare(), mode: "existing" as const, reference: "lab00019", resolved: { id: "uuid-9", label: "nas01" } };
    const body = receiptBody(draft({ lines: [{ ...newLine(), amount: "1", shares: [existing] }] }), AUD);
    expect(body.lines[0].shares).toEqual([{ item_id: "uuid-9" }]);
  });

  it("sends a conversion only where one is offered, in the reference currency", () => {
    const lines = [{ ...newLine("shipping"), amount: "10", snapshot: "15.20", snapshotIn: "AUD" }];
    expect(receiptBody(draft({ lines }), AUD).lines[0].snapshot).toEqual({ currency: "AUD", amount: "15.20" });
    expect(receiptBody(draft({ lines, currency: "AUD" }), AUD).lines[0]).not.toHaveProperty("snapshot");
    expect(receiptBody(draft({ lines }), { reference_currency: null, supported: false }).lines[0]).not.toHaveProperty(
      "snapshot",
    );
  });

  it("leaves an unknown amount out, and sends a date only when one was given", () => {
    const body = receiptBody(draft({ lines: [{ ...newLine("coverage") }] }), AUD);
    expect(body.lines[0]).toEqual({ kind: "coverage" });
    expect(body).not.toHaveProperty("acquired_on");
    const dated = receiptBody(draft({ date: { mode: "approximate", on: "", from: "2026-10-01", to: "2026-10-31" } }), AUD);
    expect(dated).toMatchObject({ acquired_on: "2026-10-01", acquired_on_latest: "2026-10-31" });
    expect(acquiredBody({ known: "exact", on: "2026-11-02" })).toEqual({
      acquired_on: "2026-11-02",
      acquired_on_latest: "2026-11-02",
    });
  });

  it("upper-cases the currency as the server stores it", () => {
    expect(receiptBody(draft({ currency: " usd " }), AUD).currency).toBe("USD");
  });
});

describe("what a receipt needs before it is sent", () => {
  it("a currency, and an amount on a shipping, discount or untracked line", () => {
    const errors = receiptErrors(
      draft({ currency: "", lines: [newLine("shipping"), newLine("discount"), { ...newLine("item"), amount: "" }] }),
      AUD,
    );
    expect(errors).toMatchObject({
      currency: "required",
      "lines.0.amount": "amountRequired",
      "lines.1.amount": "amountRequired",
      "lines.2.shares.0.name": "itemNeeded",
    });
    expect(errors).not.toHaveProperty("lines.2.amount");
  });

  it("refuses a known share under an unknown amount, and shares past the line (S8)", () => {
    const shares = [
      { ...newShare(), name: "A", allocated: "6" },
      { ...newShare(), name: "B", allocated: "5" },
    ];
    expect(receiptErrors(draft({ lines: [{ ...newLine(), amount: "", shares }] }), AUD)).toMatchObject({
      "lines.0.shares.0.allocated": "shareWithoutAmount",
    });
    expect(receiptErrors(draft({ lines: [{ ...newLine(), amount: "10", shares }] }), AUD)).toMatchObject({
      "lines.0.shares": "sharesExceed",
    });
    expect(receiptErrors(draft({ lines: [{ ...newLine(), amount: "11", shares }] }), AUD)).toEqual({});
  });

  it("names an existing item only once it was found, and only once on the receipt", () => {
    const found = { ...newShare(), mode: "existing" as const, reference: "LAB1", resolved: { id: "i", label: "x" } };
    const typed = { ...newShare(), mode: "existing" as const, reference: "LAB2", resolved: null };
    const errors = receiptErrors(
      draft({ lines: [{ ...newLine(), amount: "1", shares: [found, typed] }, { ...newLine(), amount: "1", shares: [found] }] }),
      AUD,
    );
    expect(errors).toMatchObject({
      "lines.0.shares.1.reference": "itemUnresolved",
      "lines.1.shares.0.reference": "itemTwice",
    });
  });

  it("holds one untracked line, and a conversion to a known amount", () => {
    const errors = receiptErrors(
      draft({ lines: [{ ...newLine("untracked"), amount: "1" }, { ...newLine("untracked"), amount: "2" }, { ...newLine("coverage"), snapshot: "3", snapshotIn: "AUD" }] }),
      AUD,
    );
    expect(errors).toMatchObject({ "lines.1.kind": "untrackedTwice", "lines.2.snapshot": "snapshotWithoutAmount" });
    expect(receiptErrors(draft({ lines: [{ ...newLine("shipping"), amount: "0", snapshot: "1", snapshotIn: "AUD" }] }), AUD)).toMatchObject({
      "lines.0.snapshot": "snapshotZero",
    });
  });

  it("compares shares as decimals, never through a float", () => {
    expect(sharesExceed("0.3", ["0.1", "0.2"])).toBe(false);
    expect(sharesExceed("92233720368547758.07", ["92233720368547758.07"])).toBe(false);
    expect(sharesExceed("92233720368547758.07", ["92233720368547758.08"])).toBe(true);
  });
});

describe("a correction or a first entry (rule 4)", () => {
  it.each([
    ["notes", null, "x", false],
    ["notes", "x", "y", true],
    ["notes", "x", null, true],
    ["notes", "x", "x", false],
    ["seller_type", "unknown", "private", false],
    ["condition", "unknown", "used", false],
    ["condition", "used", "unknown", true],
    ["kind", "purchase", "gift", true],
  ])("%s from %j to %j: %s", (field, before, after, expected) => {
    expect(replacesFact(field, before, after)).toBe(expected);
  });

  const values = {
    kind: "purchase",
    seller_party_id: null,
    marketplace_party_id: null,
    seller_type: "unknown",
    condition: "unknown",
    order_reference: null,
    notes: null,
  };

  it("sends nothing the person did not change, even where it differs", () => {
    const plan = planHeaderEdit({ ...HEADER, notes: "kept" }, { ...values, notes: null }, new Set(), {
      changed: false,
      choice: { known: "unknown" },
    });
    expect(plan).toEqual({ body: {}, corrections: [] });
  });

  it("fills a gap without a reason, and asks for one when a recorded fact changes", () => {
    const fill = planHeaderEdit(HEADER, { ...values, seller_party_id: "p1", seller_type: "business" }, new Set(["seller_party_id", "seller_type"]), {
      changed: true,
      choice: { known: "exact", on: "2026-11-02" },
    });
    expect(fill.corrections).toEqual([]);
    expect(fill.body).toEqual({
      seller_party_id: "p1",
      seller_type: "business",
      acquired_on: "2026-11-02",
      acquired_on_latest: "2026-11-02",
    });
    const recorded = { ...HEADER, seller_party_id: "p1", acquired_on: "2026-11-02", acquired_on_latest: "2026-11-02", acquired_precision: "exact" as const };
    const change = planHeaderEdit(recorded, { ...values, seller_party_id: "p2" }, new Set(["seller_party_id", "date"]), {
      changed: true,
      choice: { known: "approximate", from: "2026-11-01", to: "2026-11-03" },
    });
    expect(change.corrections).toEqual(["seller_party_id", "acquired_on"]);
  });

  it("does not send text typed into and put back to what its control showed", () => {
    expect(asShown("notes", "a\r\nb")).toBe("a\nb");
    expect(asShown("order_reference", "A\nB")).toBe("AB");
    const plan = planHeaderEdit({ ...HEADER, notes: "a\r\nb" }, { ...values, notes: "a\nb" }, new Set(["notes"]), {
      changed: false,
      choice: { known: "unknown" },
    });
    expect(plan.body).toEqual({});
  });
});

describe("correcting a line", () => {
  const to = { offered: true as const, currency: "AUD" };

  it("moves a sole share with its line's amount: the server corrects them together", () => {
    const sole = line({ amount: "10.00", shares: [share("s1", "i1", "10.00")] });
    const plan = planLineEdit(sole, { ...lineEditDraft(sole), amount: "12.00" }, new Set(["amount"]), to);
    expect(plan.body).toEqual({ lines: [{ id: "line-1", amount: "12.00", shares: [{ id: "s1", allocated: "12.00" }] }] });
    expect(plan.corrections).toEqual(["amount"]);
  });

  it("fills an unknown share as an ordinary update, and corrects a known one", () => {
    const bundle = line({ amount: "3000", shares: [share("s1", "i1"), share("s2", "i2", "1000")] });
    const edit = lineEditDraft(bundle);
    edit.shares[0].allocated = "1800";
    edit.shares[1].allocated = "1200";
    expect(planLineEdit(bundle, edit, new Set(["shares.0.allocated"]), to)).toMatchObject({
      body: { lines: [{ id: "line-1", shares: [{ id: "s1", allocated: "1800" }] }] },
      corrections: [],
    });
    expect(planLineEdit(bundle, edit, new Set(["shares.0.allocated", "shares.1.allocated"]), to).corrections).toEqual([
      "allocated",
    ]);
  });

  it("asks a reason for pointing a share at another item, whatever its figure", () => {
    const bundle = line({ amount: null, shares: [share("s1", "i1"), share("s2", "i2")] });
    const edit = lineEditDraft(bundle);
    edit.shares[1] = { ...edit.shares[1], reference: "LAB7", resolved: { id: "i7", label: "x" } };
    const plan = planLineEdit(bundle, edit, new Set(), to);
    expect(plan.body).toEqual({ lines: [{ id: "line-1", shares: [{ id: "s2", item_id: "i7" }] }] });
    expect(plan.corrections).toEqual(["item_id"]);
    edit.shares[1] = { ...edit.shares[1], resolved: null };
    expect(planLineEdit(bundle, edit, new Set(), to).errors).toEqual({ "shares.1.reference": "itemUnresolved" });
  });

  it("clears the conversion of a changed amount unless one is entered with it", () => {
    const converted = line({ kind: "shipping", amount: "10", snapshot: { currency: "AUD", amount: "15", amount_minor: 1500 } });
    const cleared = planLineEdit(converted, { ...lineEditDraft(converted), amount: "11", snapshot: "" }, new Set(["amount"]), to);
    expect(cleared.snapshotCleared).toBe(true);
    expect(cleared.body).toEqual({ lines: [{ id: "line-1", amount: "11" }] });
    const again = planLineEdit(converted, { ...lineEditDraft(converted), amount: "11", snapshot: "16.50", snapshotIn: "AUD" }, new Set(["amount", "snapshot"]), to);
    expect(again.body).toEqual({ lines: [{ id: "line-1", amount: "11", snapshot: { currency: "AUD", amount: "16.50" } }] });
    expect(again.snapshotCleared).toBe(false);
  });

  // A snapshot taken when the reference currency was AUD, read after it became GBP.
  const gbp = { offered: true, currency: "GBP" } as const;
  const inAud = line({ kind: "shipping", amount: "10", snapshot: { currency: "AUD", amount: "150", amount_minor: 15000 } });

  it("never puts a snapshot under a currency it is not in (rule 7)", () => {
    expect(lineEditDraft(inAud).snapshot).toBe("");
    // Focused, typed into and put back to what it showed: nothing is sent.
    expect(planLineEdit(inAud, { ...lineEditDraft(inAud), snapshot: "", snapshotIn: "GBP" }, new Set(["snapshot"]), gbp).body).toEqual({});
    // A conversion into today's reference currency replaces the old one: a correction.
    const replaced = planLineEdit(inAud, { ...lineEditDraft(inAud), snapshot: "160", snapshotIn: "GBP" }, new Set(["snapshot"]), gbp);
    expect(replaced.body).toEqual({ lines: [{ id: "line-1", snapshot: { currency: "GBP", amount: "160" } }] });
    expect(replaced.corrections).toEqual(["snapshot"]);
  });

  it("judges a snapshot in the reference currency against what the field showed", () => {
    const inGbp = line({ kind: "shipping", amount: "10", snapshot: { currency: "GBP", amount: "15", amount_minor: 1500 } });
    // The same figure written another way is no change.
    expect(planLineEdit(inGbp, { ...lineEditDraft(inGbp), snapshot: "15.00", snapshotIn: "GBP" }, new Set(["snapshot"]), gbp).body).toEqual({});
    const cleared = planLineEdit(inGbp, { ...lineEditDraft(inGbp), snapshot: "", snapshotIn: "GBP" }, new Set(["snapshot"]), gbp);
    expect(cleared.body).toEqual({ lines: [{ id: "line-1", snapshot: null }] });
    expect(cleared.corrections).toEqual(["snapshot"]);
  });

  it("shows a stored snapshot in the field only in the currency a conversion is entered in", () => {
    expect(snapshotShown(inAud, gbp)).toBe("");
    expect(snapshotElsewhere(inAud, gbp)).toEqual(inAud.snapshot);
    expect(snapshotShown(inAud, { offered: true, currency: "AUD" })).toBe("150");
    expect(snapshotElsewhere(inAud, { offered: true, currency: "AUD" })).toBeNull();
    expect(snapshotElsewhere(inAud, { offered: false, why: "same" })).toEqual(inAud.snapshot);
    expect(snapshotElsewhere(line(), gbp)).toBeNull();
  });

  it("compares money by value: 10 and 10.00 are one amount", () => {
    const converted = line({ kind: "shipping", amount: "10.00", snapshot: { currency: "AUD", amount: "15.00", amount_minor: 1500 } });
    const same = planLineEdit(converted, { ...lineEditDraft(converted), amount: "10" }, new Set(["amount"]), to);
    expect(same).toMatchObject({ body: {}, corrections: [], snapshotCleared: false });
    const bundle = line({ amount: "10.00", shares: [share("s1", "i1", "4.00"), share("s2", "i2", null)] });
    const edit = { ...lineEditDraft(bundle) };
    edit.shares = edit.shares.map((entry, index) => (index === 0 ? { ...entry, allocated: "4" } : entry));
    expect(planLineEdit(bundle, edit, new Set(["shares.0.allocated"]), to)).toMatchObject({ body: {}, corrections: [] });
  });

  it("judges a description against what the one-line input showed", () => {
    const twoLines = line({ kind: "shipping", amount: "10", description: "Courier\nexpress" });
    // Typed into and put back to what the input showed: the stored line break stays.
    const restored = planLineEdit(twoLines, { ...lineEditDraft(twoLines), description: "Courierexpress" }, new Set(["description"]), to);
    expect(restored).toMatchObject({ body: {}, corrections: [] });
    const renamed = planLineEdit(twoLines, { ...lineEditDraft(twoLines), description: "Post" }, new Set(["description"]), to);
    expect(renamed.body).toEqual({ lines: [{ id: "line-1", description: "Post" }] });
    expect(renamed.corrections).toEqual(["description"]);
  });

  it("refuses a cleared amount on a line that exists only to hold one", () => {
    const shipping = line({ kind: "shipping", amount: "10" });
    expect(planLineEdit(shipping, { ...lineEditDraft(shipping), amount: "" }, new Set(["amount"]), to).errors).toEqual({
      amount: "amountRequired",
    });
  });

  it("says before sending that a share would take an item the receipt already pays for", () => {
    const receipt = { lines: [line({ shares: [share("s1", "i1"), share("s2", "i2")] })] } as Acquisition;
    expect(takesFundedItem(receipt, "s1", "i2")).toBe(true);
    expect(takesFundedItem(receipt, "s1", "i1")).toBe(false);
    expect(takesFundedItem(receipt, "s1", "i9")).toBe(false);
  });
});

describe("a conversion belongs to the currency it was typed under", () => {
  const aud = { offered: true, currency: "AUD" } as const;
  const gbp = { offered: true, currency: "GBP" } as const;
  const none = { offered: false, why: "none" } as const;
  const typed = { ...newLine(), kind: "shipping" as const, amount: "10", snapshot: "15", snapshotIn: "AUD" };

  it("is sent and shown only under the currency it was typed under", () => {
    expect(liveSnapshot(typed, aud)).toBe("15");
    expect(lineBody(typed, aud).snapshot).toEqual({ currency: "AUD", amount: "15" });
    for (const to of [gbp, none]) {
      expect(liveSnapshot(typed, to)).toBe("");
      expect(lineBody(typed, to).snapshot).toBeUndefined();
    }
  });

  it("says what was set aside, and only when something was", () => {
    expect(staleSnapshot(typed, aud)).toBeNull();
    expect(staleSnapshot(typed, gbp)).toEqual({ currency: "AUD", amount: "15" });
    expect(staleSnapshot(typed, none)).toEqual({ currency: "AUD", amount: "15" });
    expect(staleSnapshot({ ...typed, snapshot: " " }, gbp)).toBeNull();
    expect(staleSnapshot({ ...typed, snapshotIn: null }, gbp)).toBeNull();
  });

  it("refuses nothing it won't send", () => {
    const wrong = { ...typed, snapshot: "abc" };
    expect(receiptErrors({ ...newReceipt(), currency: "USD", lines: [wrong] }, { reference_currency: "AUD", supported: true })).toHaveProperty(
      "lines.0.snapshot",
    );
    expect(receiptErrors({ ...newReceipt(), currency: "USD", lines: [wrong] }, { reference_currency: "GBP", supported: true })).not.toHaveProperty(
      "lines.0.snapshot",
    );
  });

  it("counts a correction's conversion as typed only under today's currency", () => {
    const draft = { ...lineEditDraft(line({ kind: "shipping", amount: "10" })), snapshot: "15", snapshotIn: "AUD" };
    const changed = new Set(["snapshot"]);
    expect(snapshotTyped(draft, changed, aud)).toBe(true);
    expect(snapshotTyped(draft, changed, gbp)).toBe(false);
    expect(snapshotTyped(draft, changed, none)).toBe(false);
    expect(snapshotTyped(draft, new Set(), aud)).toBe(false);
    const shipping = line({ kind: "shipping", amount: "10" });
    expect(planLineEdit(shipping, draft, changed, aud).body).toEqual({ lines: [{ id: "line-1", snapshot: { currency: "AUD", amount: "15" } }] });
    expect(planLineEdit(shipping, draft, changed, gbp).body).toEqual({});
  });
});

describe("an append whose answer never came", () => {
  it("is uncertain without an answer, or with a gateway's; certain when the API refused", () => {
    expect(uncertain(new TypeError("Failed to fetch"), null)).toBe(true);
    expect(uncertain(new ApiError(504, "Gateway Timeout"), 504)).toBe(true);
    expect(uncertain(new ApiError(502, "Bad Gateway"), 502)).toBe(true);
    expect(uncertain(new ApiError(422, "x"), 422)).toBe(false);
    expect(uncertain(new ApiError(500, "x"), 500)).toBe(false);
    // A request the page itself abandoned (the person left) is nobody's to retry.
    expect(uncertain(new DOMException("The operation was aborted.", "AbortError"), null)).toBe(false);
  });

  const before = { lines: [line({ id: "a" }), line({ id: "b", kind: "shipping" })] };
  const sent = [{ kind: "shipping" as const }];

  it.each([
    ["the lines are there", [...before.lines, line({ id: "c", kind: "shipping" })], "saved"],
    ["nothing was added", before.lines, "absent"],
    ["someone else appended something else", [...before.lines, line({ id: "c", kind: "item" })], "changed"],
    ["it was appended twice", [...before.lines, line({ id: "c", kind: "shipping" }), line({ id: "d", kind: "shipping" })], "changed"],
  ])("reads that %s", (_, lines, expected) => {
    expect(appendOutcome(before, { lines }, sent)).toBe(expected);
  });

  // What was sent: shipping of 12.50 with a conversion, and an existing item.
  const sentFully: NewLine[] = [
    { kind: "shipping", description: "Courier", amount: "12.50", snapshot: { currency: "AUD", amount: "19.00" } },
    { kind: "item", amount: "40", shares: [{ item_id: "i1" }] },
  ];
  const shipped = (fields: Partial<Line> = {}) =>
    line({
      id: "c",
      kind: "shipping",
      description: "Courier",
      amount: "12.50",
      snapshot: { currency: "AUD", amount: "19.00", amount_minor: 1900 },
      ...fields,
    });
  const bought = (fields: Partial<Line> = {}) =>
    line({ id: "d", kind: "item", amount: "40.00", shares: [share("s9", "i1", "40.00")], ...fields });

  it.each([
    ["the lines as sent, the amounts in the server's scale", [shipped({ amount: "12.5" }), bought()], "saved"],
    ["someone else's shipping of another amount", [shipped({ amount: "99.00" }), bought()], "changed"],
    ["another description", [shipped({ description: "Post" }), bought()], "changed"],
    ["no description", [shipped({ description: null }), bought()], "changed"],
    ["another conversion", [shipped({ snapshot: { currency: "AUD", amount: "20.00", amount_minor: 2000 } }), bought()], "changed"],
    ["no conversion", [shipped({ snapshot: null }), bought()], "changed"],
    ["a conversion in another currency", [shipped({ snapshot: { currency: "NZD", amount: "19.00", amount_minor: 1900 } }), bought()], "changed"],
    ["another item", [shipped(), bought({ shares: [share("s9", "i2", "40.00")] })], "changed"],
    ["an unknown amount", [shipped(), bought({ amount: null })], "changed"],
    ["no shares", [shipped(), bought({ shares: [] })], "changed"],
    ["the item sent and one more", [shipped(), bought({ shares: [share("s9", "i1", null), share("s10", "i3", null)] })], "changed"],
  ])("reads back %s", (_, appended, expected) => {
    expect(appendOutcome(before, { lines: [...before.lines, ...appended] }, sentFully)).toBe(expected);
  });
});

describe("what a read-back has to prove before it says saved", () => {
  const before = { lines: [line({ id: "a", shares: [share("s0", "held")] })] };
  type ReadItem = Pick<Item, "id" | "form" | "stage" | "name" | "serial" | "product_id">;
  const drive: ReadItem = { id: "n1", form: "part", stage: "in_use", name: "Example intended drive", serial: "SN-1", product_id: null };
  const readItems = (...list: ReadItem[]) => new Map(list.map((item) => [item.id, item]));
  const newDrive: NewLine = {
    kind: "item",
    amount: "40",
    shares: [{ new_item: { form: "part", stage: "in_use", name: "Example intended drive", serial: "SN-1" } }],
  };
  const arrived = (shares = [share("s1", "n1", "40.00")]) => line({ id: "c", kind: "item", amount: "40.00", shares });
  const after = (appended: Line) => ({ lines: [...before.lines, appended] });

  it("reads only the items the lines sent didn't name", () => {
    const sent: NewLine[] = [{ kind: "item", amount: "40", shares: [{ item_id: "i1" }, { new_item: { form: "part", stage: "in_use" } }] }];
    const appended = line({ id: "c", shares: [share("s1", "i1"), share("s2", "n1")] });
    expect(itemsToRead(before, after(appended), sent)).toEqual(["n1"]);
  });

  it.each([
    ["the new item as sent", readItems(drive), "saved"],
    ["a different new item", readItems({ ...drive, name: "Example unrelated cable" }), "changed"],
    ["another serial", readItems({ ...drive, serial: "SN-2" }), "changed"],
    ["no serial", readItems({ ...drive, serial: null }), "changed"],
    ["another form", readItems({ ...drive, form: "device" as never }), "changed"],
    ["another stage", readItems({ ...drive, stage: "spare" }), "changed"],
    ["a product nobody sent", readItems({ ...drive, product_id: "p1" }), "changed"],
    ["an item that couldn't be read", readItems(), "changed"],
  ])("a new item: %s", (_, items, expected) => {
    expect(appendOutcome(before, after(arrived()), [newDrive], items)).toBe(expected);
  });

  it("never takes an item the receipt already held for the one it created", () => {
    const held = { ...drive, id: "held" };
    expect(appendOutcome(before, after(arrived([share("s1", "held", "40.00")])), [newDrive], readItems(held))).toBe("changed");
  });

  it("compares a product sent, and a name left out as none", () => {
    const sent: NewLine[] = [{ kind: "item", amount: "40", shares: [{ new_item: { form: "part", stage: "in_use", product_id: "p1" } }] }];
    const productOnly = { ...drive, name: null, serial: null, product_id: "p1" };
    expect(appendOutcome(before, after(arrived()), sent, readItems(productOnly))).toBe("saved");
    expect(appendOutcome(before, after(arrived()), sent, readItems({ ...productOnly, product_id: "p2" }))).toBe("changed");
    expect(appendOutcome(before, after(arrived()), sent, readItems({ ...productOnly, name: "Example" }))).toBe("changed");
  });

  it("leaves a sole share's figure to the server: it fills it from the line", () => {
    const filled = arrived([share("s1", "n1", "40.00")]);
    const unfilled = arrived([share("s1", "n1", null)]);
    expect(appendOutcome(before, after(filled), [newDrive], readItems(drive))).toBe("saved");
    expect(appendOutcome(before, after(unfilled), [newDrive], readItems(drive))).toBe("saved");
  });

  const bundle: NewLine[] = [{ kind: "item", amount: "100", shares: [{ item_id: "i1", allocated: "60" }, { item_id: "i2" }] }];
  it.each([
    ["the figures sent, in the server's order", [share("s2", "i2", null), share("s1", "i1", "60.00")], "saved"],
    ["another figure for the share typed", [share("s1", "i1", "70.00"), share("s2", "i2", null)], "changed"],
    ["a figure for the share left blank", [share("s1", "i1", "60.00"), share("s2", "i2", "40.00")], "changed"],
    ["the figures on the other items", [share("s1", "i1", null), share("s2", "i2", "60.00")], "changed"],
    ["the typed share unknown", [share("s1", "i1", null), share("s2", "i2", null)], "changed"],
  ])("a bundle: %s", (_, shares, expected) => {
    expect(appendOutcome(before, after(line({ id: "c", kind: "item", amount: "100.00", shares })), bundle)).toBe(expected);
  });

  it("pairs new items one to one, whatever order the server returns them in", () => {
    const cable = { ...drive, id: "n2", name: "Example cable", serial: null };
    const sent: NewLine[] = [
      {
        kind: "item",
        amount: "50",
        shares: [
          { new_item: { form: "part", stage: "in_use", name: "Example intended drive", serial: "SN-1" }, allocated: "30" },
          { new_item: { form: "part", stage: "in_use", name: "Example cable" }, allocated: "20" },
        ],
      },
    ];
    const shares = [share("s1", "n2", "20.00"), share("s2", "n1", "30.00")];
    const appended = line({ id: "c", kind: "item", amount: "50.00", shares });
    expect(appendOutcome(before, after(appended), sent, readItems(drive, cable))).toBe("saved");
    // The figures swapped between the two items: not what was sent.
    const swapped = line({ id: "c", kind: "item", amount: "50.00", shares: [share("s1", "n2", "30.00"), share("s2", "n1", "20.00")] });
    expect(appendOutcome(before, after(swapped), sent, readItems(drive, cable))).toBe("changed");
    // Two shares of one item can't stand for two items sent alike.
    const twins: NewLine[] = [{ kind: "item", amount: "50", shares: [{ new_item: { form: "part", stage: "in_use", name: "Example intended drive", serial: "SN-1" } }, { new_item: { form: "part", stage: "in_use", name: "Example intended drive", serial: "SN-1" } }] }];
    const once = line({ id: "c", kind: "item", amount: "50.00", shares: [share("s1", "n1"), share("s2", "n1")] });
    expect(appendOutcome(before, after(once), twins, readItems(drive))).toBe("changed");
  });
});

describe("reading a receipt and an item's cost", () => {
  it("says why a share is unknown, never 0 (rule 6)", () => {
    expect(shareState({ amount: "10" }, { allocated: "0" })).toEqual({ known: true, amount: "0" });
    expect(shareState({ amount: "10" }, { allocated: null })).toEqual({ known: false, why: "undivided" });
    expect(shareState({ amount: null }, { allocated: null })).toEqual({ known: false, why: "unknownLine" });
  });

  it("draws nothing for an item read whose cost is masked (rule 11)", () => {
    expect(costState(undefined)).toEqual({ shown: false });
  });

  it.each(["assembly", "no_acquisition", "unknown_line", "unknown_share"] as const)("names why %s has no figure", (reason) => {
    const state = costState({ reason, acquisition_id: reason.startsWith("unknown") ? "r1" : null });
    expect(state).toMatchObject({ shown: true, known: false, why: reason });
  });

  it("gives a known cost its currency, its order and its line", () => {
    expect(
      costState({ acquisition_id: "r1", line_id: "l1", currency: "USD", amount: "129.00", amount_minor: 12900 }),
    ).toMatchObject({ shown: true, known: true, currency: "USD", amount: "129.00", acquisitionId: "r1", lineId: "l1" });
  });

  it("lists each receipt behind a set of items once, in order", () => {
    expect(receiptsOf([{ acquisition_id: "r2" }, { reason: "no_acquisition" }, { acquisition_id: "r1" }, { acquisition_id: "r2" }, undefined])).toEqual(["r2", "r1"]);
  });

  it("refuses an assembly and an item already paid for, and keeps a share's own item", () => {
    const item = (fields: Partial<Item>): Item => ({ id: "i", form: "part", name: null, serial: null, stage: "in_hand", product_id: null, ...fields });
    expect(unfundable(item({ form: "assembly", cost: { reason: "assembly" } }), null)).toBe("assembly");
    expect(unfundable(item({ cost: { acquisition_id: "r1" } }), null)).toBe("funded");
    expect(unfundable(item({ cost: { acquisition_id: "r1" } }), "i")).toBe(null);
    expect(unfundable(item({ cost: { reason: "no_acquisition" } }), null)).toBe(null);
  });
});
