import type {
  Acquisition,
  AcquisitionCreate,
  AcquisitionEdit,
  AcquisitionHeader,
  Cost,
  EditLine,
  EditShare,
  Item,
  ItemForm,
  Line,
  LineKind,
  Money,
  NewLine,
  NewShare,
  ReferenceCurrency,
  Share,
} from "../api/types";
import { amountText, currencyCode, isDecimalText } from "./money";
import { endOfLife, endOfLifeBody, stored, type EndOfLife } from "./records";

/** What the receipt screens decide before they send anything (#261's and #278's
 *  conventions, `docs/m1.md` → *Acquisitions and item cost*). Pure, so
 *  `acquisitions.test.ts` drives every rule without a browser. The server still
 *  judges everything: these checks say what is missing where the person is, and
 *  never stand in for its refusals. */

/* ----------------------------------------------------------------------------
 * Dates. An acquisition's date is a dated fact like a product's end of life:
 * not recorded, one day, or some time between two days (rule 5). */

export type DayChoice = EndOfLife;

export function acquiredOn(
  header: Pick<AcquisitionHeader, "acquired_on" | "acquired_on_latest" | "acquired_precision">,
): DayChoice {
  return endOfLife({
    end_of_life_on: header.acquired_on,
    end_of_life_on_latest: header.acquired_on_latest,
    end_of_life_precision: header.acquired_precision,
  });
}

/** Both bounds, always: one day is sent as that day twice, which the server
 *  reads as exact whatever was stored before, and unknown as two nulls. */
export function acquiredBody(choice: DayChoice): {
  acquired_on: string | null;
  acquired_on_latest: string | null;
} {
  const body = endOfLifeBody(choice);
  return { acquired_on: body.end_of_life_on, acquired_on_latest: body.end_of_life_on_latest };
}

/** The form's three controls for a dated fact. */
export interface DayDraft {
  mode: DayChoice["known"];
  on: string;
  from: string;
  to: string;
}

export function dayDraft(choice: DayChoice): DayDraft {
  return {
    mode: choice.known,
    on: choice.known === "exact" ? choice.on : "",
    from: choice.known === "approximate" ? choice.from : "",
    to: choice.known === "approximate" ? choice.to : "",
  };
}

export function dayChoice(draft: DayDraft): DayChoice {
  if (draft.mode === "exact") return { known: "exact", on: draft.on };
  if (draft.mode === "approximate") return { known: "approximate", from: draft.from, to: draft.to };
  return { known: "unknown" };
}

/** What is missing from a day the person chose to give. */
export function dayErrors(draft: DayDraft): Partial<Record<"on" | "from" | "to", ErrorKey>> {
  if (draft.mode === "exact") return draft.on ? {} : { on: "required" };
  if (draft.mode === "approximate") {
    const errors: Partial<Record<"from" | "to", ErrorKey>> = {};
    if (!draft.from) errors.from = "required";
    if (!draft.to) errors.to = "required";
    else if (draft.from && draft.to < draft.from) errors.to = "rangeOrder";
    return errors;
  }
  return {};
}

/* ----------------------------------------------------------------------------
 * The conversion a line may carry. */

/** Whether a line on this receipt can take a snapshot, and if not, why. A
 *  snapshot is in the tenant's current reference currency and in no other, so
 *  with no code, an unsupported one, or a receipt already in it, there is
 *  nothing to convert. */
export type Conversion =
  | { offered: true; currency: string }
  | { offered: false; why: "unread" | "none" | "unsupported" | "same" | "noCurrency" };

export function conversion(
  reference: ReferenceCurrency | undefined,
  receiptCurrency: string,
): Conversion {
  if (!reference) return { offered: false, why: "unread" };
  if (!reference.reference_currency) return { offered: false, why: "none" };
  if (!reference.supported) return { offered: false, why: "unsupported" };
  const code = currencyCode(receiptCurrency);
  if (!code) return { offered: false, why: "noCurrency" };
  if (code === reference.reference_currency) return { offered: false, why: "same" };
  return { offered: true, currency: reference.reference_currency };
}

/* ----------------------------------------------------------------------------
 * A receipt being entered: lines, and each item line's shares. */

/** A check's verdict, named by a catalogue key under `orders.errors`. */
export type ErrorKey =
  | "required"
  | "decimal"
  | "currency"
  | "rangeOrder"
  | "amountRequired"
  | "shareNeeded"
  | "itemNeeded"
  | "itemUnresolved"
  | "itemTwice"
  | "untrackedTwice"
  | "sharesExceed"
  | "shareWithoutAmount"
  | "snapshotWithoutAmount"
  | "snapshotZero";

export interface ShareDraft {
  key: string;
  /** Create the item on the receipt, or name one that exists. */
  mode: "new" | "existing";
  name: string;
  form: ItemForm;
  stage: string;
  serial: string;
  productId: string;
  /** An asset tag or a UUID, as typed. */
  reference: string;
  /** The item the reference was read as, once the lookup answered. */
  resolved: { id: string; label: string } | null;
  allocated: string;
}

export interface LineDraft {
  key: string;
  kind: LineKind;
  description: string;
  amount: string;
  snapshot: string;
  /** The currency the conversion was typed under: the reference currency the
   *  form offered then. Typed text is never moved to another currency (rule 7). */
  snapshotIn: string | null;
  shares: ShareDraft[];
}

export interface ReceiptDraft {
  kind: string;
  currency: string;
  sellerId: string;
  marketplaceId: string;
  sellerType: string;
  condition: string;
  orderReference: string;
  notes: string;
  date: DayDraft;
  lines: LineDraft[];
}

let counter = 0;
/** A key for a row the person added, stable while they edit around it. */
export function draftKey(): string {
  counter += 1;
  return `draft-${counter}`;
}

export function newShare(): ShareDraft {
  return {
    key: draftKey(),
    mode: "new",
    name: "",
    form: "part",
    stage: "in_hand",
    serial: "",
    productId: "",
    reference: "",
    resolved: null,
    allocated: "",
  };
}

export function newLine(kind: LineKind = "item"): LineDraft {
  return {
    key: draftKey(),
    kind,
    description: "",
    amount: "",
    snapshot: "",
    snapshotIn: null,
    shares: kind === "item" ? [newShare()] : [],
  };
}

export function newReceipt(): ReceiptDraft {
  return {
    kind: "purchase",
    currency: "",
    sellerId: "",
    marketplaceId: "",
    sellerType: "unknown",
    condition: "unknown",
    orderReference: "",
    notes: "",
    date: { mode: "unknown", on: "", from: "", to: "" },
    lines: [newLine()],
  };
}

/** Errors by path: `currency`, `date.on`, `lines.0.amount`,
 *  `lines.0.shares.1.reference`. Empty means the draft may be sent. */
export type DraftErrors = Record<string, ErrorKey>;

/** Whether a sole share's line gives it the whole line: the server refuses any
 *  other figure for a single item, so the form asks for none. */
export function soleShare(line: Pick<LineDraft, "shares">): boolean {
  return line.shares.length === 1;
}

/** A decimal string's value compared without a float: digits only, padded to
 *  the longer fraction. Used only to say a sum is too large before the server
 *  does, never to compute a figure that is shown or sent. */
function toScaled(text: string, places: number): bigint {
  const [whole, fraction = ""] = text.split(".");
  return BigInt(whole + fraction.padEnd(places, "0"));
}

function places(texts: string[]): number {
  return Math.max(0, ...texts.map((text) => (text.split(".")[1] ?? "").length));
}

/** Whether explicit shares add up to more than the line (S8). */
export function sharesExceed(amount: string, shares: string[]): boolean {
  const scale = places([amount, ...shares]);
  const total = shares.reduce((sum, share) => sum + toScaled(share, scale), 0n);
  return total > toScaled(amount, scale);
}

/** A typed conversion as it stands for the conversion offered now: its text
 *  only when it was typed under that same currency, and blank otherwise. A
 *  reference currency that changes while a form is open (a refetch) never
 *  relabels what was typed, so it is neither shown nor sent under the new code. */
export function liveSnapshot(line: Pick<LineDraft, "snapshot" | "snapshotIn">, to: Conversion): string {
  return to.offered && line.snapshotIn === to.currency ? line.snapshot : "";
}

/** A conversion typed under a currency that is no longer the one offered: what
 *  the form says it set aside, in the currency it was typed under. */
export function staleSnapshot(
  line: Pick<LineDraft, "snapshot" | "snapshotIn">,
  to: Conversion,
): { currency: string; amount: string } | null {
  const amount = amountText(line.snapshot);
  if (amount === null || line.snapshotIn === null) return null;
  return to.offered && line.snapshotIn === to.currency ? null : { currency: line.snapshotIn, amount };
}

export function lineErrors(
  line: LineDraft,
  prefix: string,
  to: Conversion,
): DraftErrors {
  const errors: DraftErrors = {};
  const amount = amountText(line.amount);
  if (amount === null) {
    if (line.kind !== "item" && line.kind !== "coverage") errors[`${prefix}.amount`] = "amountRequired";
  } else if (!isDecimalText(amount)) {
    errors[`${prefix}.amount`] = "decimal";
  }
  const snapshot = amountText(liveSnapshot(line, to));
  if (snapshot !== null) {
    if (!isDecimalText(snapshot)) errors[`${prefix}.snapshot`] = "decimal";
    else if (amount === null) errors[`${prefix}.snapshot`] = "snapshotWithoutAmount";
    else if (isDecimalText(amount) && /^[0.]+$/.test(amount) && !/^[0.]+$/.test(snapshot)) {
      errors[`${prefix}.snapshot`] = "snapshotZero";
    }
  }
  if (line.kind !== "item") return errors;
  if (line.shares.length === 0) errors[`${prefix}.shares`] = "shareNeeded";
  const explicit: string[] = [];
  line.shares.forEach((share, index) => {
    const at = `${prefix}.shares.${index}`;
    if (share.mode === "new") {
      if (stored(share.name) === null && !share.productId) errors[`${at}.name`] = "itemNeeded";
    } else if (stored(share.reference) === null) {
      errors[`${at}.reference`] = "required";
    } else if (!share.resolved) {
      errors[`${at}.reference`] = "itemUnresolved";
    }
    if (soleShare(line)) return;
    const allocated = amountText(share.allocated);
    if (allocated === null) return;
    if (!isDecimalText(allocated)) errors[`${at}.allocated`] = "decimal";
    else if (amount === null) errors[`${at}.allocated`] = "shareWithoutAmount";
    else explicit.push(allocated);
  });
  if (amount !== null && isDecimalText(amount) && explicit.length > 0 && sharesExceed(amount, explicit)) {
    errors[`${prefix}.shares`] = "sharesExceed";
  }
  return errors;
}

/** Every check on a set of lines: each line's, at most one untracked line, and
 *  no item named twice (an item is funded once, rule 8). */
export function linesErrors(lines: LineDraft[], to: Conversion, prefix = "lines"): DraftErrors {
  const errors: DraftErrors = {};
  lines.forEach((line, index) => Object.assign(errors, lineErrors(line, `${prefix}.${index}`, to)));
  const untracked = lines.map((line, index) => [line.kind, index] as const).filter(([kind]) => kind === "untracked");
  for (const [, index] of untracked.slice(1)) errors[`${prefix}.${index}.kind`] = "untrackedTwice";
  const seen = new Set<string>();
  lines.forEach((line, index) => {
    if (line.kind !== "item") return;
    line.shares.forEach((share, at) => {
      if (share.mode !== "existing" || !share.resolved) return;
      if (seen.has(share.resolved.id)) errors[`${prefix}.${index}.shares.${at}.reference`] = "itemTwice";
      seen.add(share.resolved.id);
    });
  });
  return errors;
}

export function receiptErrors(draft: ReceiptDraft, reference: ReferenceCurrency | undefined): DraftErrors {
  const errors: DraftErrors = {};
  if (currencyCode(draft.currency) === null) {
    errors.currency = stored(draft.currency) === null ? "required" : "currency";
  }
  for (const [field, key] of Object.entries(dayErrors(draft.date))) errors[`date.${field}`] = key;
  if (draft.lines.length === 0) errors.lines = "required";
  return { ...errors, ...linesErrors(draft.lines, conversion(reference, draft.currency)) };
}

function shareBody(share: ShareDraft, sole: boolean): NewShare {
  const body: NewShare =
    share.mode === "existing"
      ? // The id the lookup answered with, not the text typed: what was shown is what is sent.
        { item_id: share.resolved?.id ?? stored(share.reference) ?? "" }
      : {
          new_item: {
            form: share.form,
            stage: share.stage,
            ...(stored(share.name) !== null ? { name: stored(share.name) } : {}),
            ...(stored(share.serial) !== null ? { serial: stored(share.serial) } : {}),
            ...(share.productId ? { product_id: share.productId } : {}),
          },
        };
  // A sole item takes the whole line; in a bundle a blank share is unknown,
  // which omitting it says.
  const allocated = amountText(share.allocated);
  if (!sole && allocated !== null) body.allocated = allocated;
  return body;
}

/** One line as the POST and `add_lines` shape take it. */
export function lineBody(line: LineDraft, conversionTo: Conversion): NewLine {
  const body: NewLine = { kind: line.kind };
  const description = stored(line.description);
  if (description !== null) body.description = description;
  const amount = amountText(line.amount);
  if (amount !== null) body.amount = amount;
  const snapshot = amountText(liveSnapshot(line, conversionTo));
  if (conversionTo.offered && amount !== null && snapshot !== null) {
    body.snapshot = { currency: conversionTo.currency, amount: snapshot };
  }
  if (line.kind === "item") body.shares = line.shares.map((share) => shareBody(share, soleShare(line)));
  return body;
}

/** The POST body. An unknown seller type or condition is the server's own
 *  default, so it is sent as chosen; a blank optional fact is left out. */
export function receiptBody(draft: ReceiptDraft, reference: ReferenceCurrency | undefined): AcquisitionCreate {
  const currency = currencyCode(draft.currency) ?? draft.currency;
  const to = conversion(reference, currency);
  const body: AcquisitionCreate = {
    kind: draft.kind,
    currency,
    seller_type: draft.sellerType,
    condition: draft.condition,
    lines: draft.lines.map((line) => lineBody(line, to)),
  };
  if (draft.sellerId) body.seller_party_id = draft.sellerId;
  if (draft.marketplaceId) body.marketplace_party_id = draft.marketplaceId;
  const reference_ = stored(draft.orderReference);
  if (reference_ !== null) body.order_reference = reference_;
  const notes = stored(draft.notes);
  if (notes !== null) body.notes = notes;
  const choice = dayChoice(draft.date);
  if (choice.known !== "unknown") Object.assign(body, acquiredBody(choice));
  return body;
}

/* ----------------------------------------------------------------------------
 * Corrections. Filling in what was not recorded is an ordinary update; changing
 * or clearing a recorded fact is a correction and needs a reason (rule 4). */

/** `_replaces_fact` in `backend/app/services/acquisitions.py`: a known value
 *  changed or cleared. A vocabulary's `unknown` is a default, never a fact, so
 *  choosing a value over it is a first entry. */
export function replacesFact(field: string, before: unknown, after: unknown): boolean {
  if (before === null || before === undefined || before === after) return false;
  return !(["seller_type", "condition"].includes(field) && before === "unknown");
}

/** Stored text as its control first showed it: a textarea reads CRLF as LF,
 *  and a one-line input drops line breaks. Text typed into and put back to
 *  what the control showed is not a change (`docs/design.md` → *Reference
 *  records: pages and forms*). */
export function asShown(field: string, value: unknown): unknown {
  if (typeof value !== "string") return value;
  return field === "notes" ? value.replace(/\r\n?/g, "\n") : value.replace(/[\r\n]/g, "");
}

/** The header facts an edit form shows. */
export const HEADER_FIELDS = [
  "kind",
  "seller_party_id",
  "marketplace_party_id",
  "seller_type",
  "condition",
  "order_reference",
  "notes",
] as const;

export interface HeaderPlan {
  body: AcquisitionEdit;
  /** The facts this edit corrects, in the form's order. Non-empty: a reason. */
  corrections: string[];
}

/** The header PATCH, from the fields the person changed (`useFormInput`) and
 *  the date they chose. `before` is the receipt as the form opened it. The date
 *  is sent whole when any of its controls changed and it now differs. */
export function planHeaderEdit(
  before: AcquisitionHeader,
  after: Record<(typeof HEADER_FIELDS)[number], string | null>,
  changed: ReadonlySet<string>,
  date: { changed: boolean; choice: DayChoice },
): HeaderPlan {
  const body: AcquisitionEdit = {};
  const corrections: string[] = [];
  for (const field of HEADER_FIELDS) {
    if (!changed.has(field)) continue;
    const recorded = before[field] ?? null;
    const value = after[field];
    if (value === recorded || asShown(field, recorded) === value) continue;
    (body as Record<string, unknown>)[field] = value;
    if (replacesFact(field, recorded, value)) corrections.push(field);
  }
  if (date.changed) {
    const was = acquiredBody(acquiredOn(before));
    const now = acquiredBody(date.choice);
    if (was.acquired_on !== now.acquired_on || was.acquired_on_latest !== now.acquired_on_latest) {
      Object.assign(body, now);
      if (before.acquired_precision !== "unknown") corrections.push("acquired_on");
    }
  }
  return { body, corrections };
}

/** One line's corrections, as its edit form holds them. Text as typed; a share's
 *  `reference` is blank until the person names another item. */
export interface LineEditDraft {
  description: string;
  amount: string;
  snapshot: string;
  /** The currency the conversion was typed under (`LineDraft.snapshotIn`). */
  snapshotIn: string | null;
  shares: { id: string; allocated: string; reference: string; resolved: { id: string; label: string } | null }[];
}

export function lineEditDraft(line: Line): LineEditDraft {
  return {
    description: line.description ?? "",
    amount: line.amount ?? "",
    snapshot: "",
    snapshotIn: null,
    shares: line.shares.map((share) => ({
      id: share.id,
      allocated: share.allocated ?? "",
      reference: "",
      resolved: null,
    })),
  };
}

/** What a line's conversion field shows before anyone types in it: the stored
 *  snapshot only when it is in the currency a conversion is now entered in.
 *  A snapshot in another currency, the reference currency when it was taken,
 *  is never shown under the current one (rule 7): the form shows it in its own
 *  currency beside an empty field. */
export function snapshotShown(line: Pick<Line, "snapshot">, to: Conversion): string {
  return to.offered && line.snapshot?.currency === to.currency ? line.snapshot.amount : "";
}

/** A stored snapshot the conversion field cannot show: in a currency other
 *  than the one a conversion is now entered in, or none is offered. */
export function snapshotElsewhere(line: Pick<Line, "snapshot">, to: Conversion): Money | null {
  if (!line.snapshot) return null;
  return to.offered && line.snapshot.currency === to.currency ? null : line.snapshot;
}

/** Whether a line's conversion field holds what the person typed under the
 *  currency offered now. */
export function snapshotTyped(
  draft: Pick<LineEditDraft, "snapshotIn">,
  changed: ReadonlySet<string>,
  to: Conversion,
): boolean {
  return to.offered && changed.has("snapshot") && draft.snapshotIn === to.currency;
}

export interface LinePlan {
  body: AcquisitionEdit;
  corrections: string[];
  errors: DraftErrors;
  /** The line had a snapshot and its amount changed: the snapshot goes unless
   *  it is entered again (`docs/m1.md`). */
  snapshotCleared: boolean;
}

/** The PATCH that corrects one line, its amount, snapshot and shares. Only
 *  what the person changed is sent. A sole share follows its line's amount,
 *  since the server corrects the two together. A share pointed at another item
 *  is a correction whatever its amount. */
export function planLineEdit(
  line: Line,
  draft: LineEditDraft,
  changed: ReadonlySet<string>,
  to: Conversion,
): LinePlan {
  const errors: DraftErrors = {};
  const corrections: string[] = [];
  const edit: EditLine = { id: line.id };
  if (changed.has("description")) {
    // Judged against what the one-line input showed: a stored line break it
    // dropped from view is no change the person made.
    const value = stored(draft.description);
    if (value !== stored(asShown("description", line.description) as string | null)) {
      edit.description = value;
      if (replacesFact("description", line.description, value)) corrections.push("description");
    }
  }
  const amount = amountText(draft.amount);
  let amountChanged = false;
  // Money is compared by value: 10 and 10.00 are one amount to the server.
  if (changed.has("amount") && !sameDecimal(amount, line.amount)) {
    if (amount === null && line.kind !== "item" && line.kind !== "coverage") errors.amount = "amountRequired";
    else if (amount !== null && !isDecimalText(amount)) errors.amount = "decimal";
    edit.amount = amount;
    amountChanged = true;
    if (replacesFact("amount", line.amount, amount)) corrections.push("amount");
  }
  // A changed amount clears its snapshot unless one is entered with it: the
  // old conversion was of the old amount. The form clears the field to say so.
  // What the field showed is what a typed-and-restored entry is judged against;
  // replacing or clearing a snapshot that was recorded, in any currency, is a
  // correction (rule 4).
  const snapshotWas = line.snapshot ? `${line.snapshot.currency} ${line.snapshot.amount}` : null;
  const shown = amountText(snapshotShown(line, to));
  // Only a conversion typed under the currency offered now counts as typed: one
  // typed under an earlier reference currency is set aside, never relabelled.
  const touched = snapshotTyped(draft, changed, to);
  const snapshot = touched ? amountText(draft.snapshot) : null;
  let snapshotCleared = false;
  const sendSnapshot = () => {
    const known = amountChanged ? amount : line.amount;
    if (snapshot !== null && !isDecimalText(snapshot)) errors.snapshot = "decimal";
    else if (snapshot !== null && known === null) errors.snapshot = "snapshotWithoutAmount";
    edit.snapshot = snapshot === null || !to.offered ? null : { currency: to.currency, amount: snapshot };
  };
  if (amountChanged) {
    if (touched && snapshot !== null) sendSnapshot();
    else snapshotCleared = snapshotWas !== null;
  } else if (touched && !sameDecimal(snapshot, shown)) {
    sendSnapshot();
    const next = snapshot === null || !to.offered ? null : `${to.currency} ${snapshot}`;
    if (replacesFact("snapshot", snapshotWas, next)) corrections.push("snapshot");
  }
  const shares: EditShare[] = [];
  line.shares.forEach((share: Share, index) => {
    const entry = draft.shares[index];
    const change: EditShare = { id: share.id };
    if (line.shares.length === 1) {
      if (amountChanged && !sameDecimal(share.allocated, amount)) change.allocated = amount;
    } else if (changed.has(`shares.${index}.allocated`)) {
      const allocated = amountText(entry.allocated);
      if (!sameDecimal(allocated, share.allocated)) {
        if (allocated !== null && !isDecimalText(allocated)) errors[`shares.${index}.allocated`] = "decimal";
        change.allocated = allocated;
        if (replacesFact("allocated", share.allocated, allocated)) corrections.push("allocated");
      }
    }
    if (stored(entry.reference) !== null) {
      if (!entry.resolved) errors[`shares.${index}.reference`] = "itemUnresolved";
      else if (entry.resolved.id !== share.item_id) {
        change.item_id = entry.resolved.id;
        corrections.push("item_id");
      }
    }
    if (Object.keys(change).length > 1) shares.push(change);
  });
  if (shares.length) edit.shares = shares;
  return {
    body: Object.keys(edit).length > 1 ? { lines: [edit] } : {},
    corrections: [...new Set(corrections)],
    errors,
    snapshotCleared,
  };
}

/** Whether two shares of a receipt would swap items, or a share would take an
 *  item another share on it already pays for: an item is funded once, so the
 *  server refuses either (409 on `item_id`). Said before sending. */
export function takesFundedItem(receipt: Acquisition, shareId: string, itemId: string): boolean {
  return receipt.lines.some((line) => line.shares.some((share) => share.id !== shareId && share.item_id === itemId));
}

/* ----------------------------------------------------------------------------
 * An append whose answer did not arrive. */

/** Whether a failure leaves the write's outcome unknown: no answer at all (the
 *  network, a timeout), or a gateway's that may have come after the API
 *  committed. A refusal the API wrote is certain: nothing was saved. */
export function uncertain(error: unknown, status: number | null): boolean {
  if (status === null) return !(error instanceof DOMException && error.name === "AbortError");
  return status === 502 || status === 503 || status === 504;
}

/** Two decimal texts as one number, or both unknown. */
function sameDecimal(a: string | null | undefined, b: string | null | undefined): boolean {
  if (a == null || b == null) return a == null && b == null;
  if (!isDecimalText(a) || !isDecimalText(b)) return a === b;
  const scale = places([a, b]);
  return toScaled(a, scale) === toScaled(b, scale);
}

/* What `saved` has to prove, for every line sent, against the line read back
 * in its place (#265, the briefed round's third finding):
 *
 *  - every line: the same kind; the same description, none when none was
 *    sent; the same amount by value, unknown when none was sent; the same
 *    conversion by currency and value, none when none was sent;
 *  - its shares: as many as were sent, paired one to one, each pair proving:
 *    - an existing item sent: the share names that item;
 *    - a new item sent: the share's item was read back, is no item the
 *      receipt already held nor one another appended share names, and has
 *      the form, stage, name, serial and product sent (an omitted one is
 *      none);
 *    - an allocation typed (only a bundle's): the same figure by value;
 *    - none typed in a bundle: the share is unknown;
 *    - none typed for a sole share: nothing, since the server fills it from
 *      the line and a figure there says nothing about who wrote it.
 *
 * Whatever can't be proved (an item that couldn't be read) is not saved. */

/** The items a read-back has to read before it can say `saved`: those the
 *  appended lines' shares name and the lines sent didn't. */
export function itemsToRead(before: Pick<Acquisition, "lines">, after: Pick<Acquisition, "lines">, sent: NewLine[]): string[] {
  const named = new Set(sent.flatMap((line) => (line.shares ?? []).flatMap((share) => (share.item_id ? [share.item_id] : []))));
  const tail = after.lines.slice(before.lines.length);
  return [...new Set(tail.flatMap((line) => line.shares.map((share) => share.item_id)))].filter((id) => !named.has(id));
}

/** Items read back by id. Absent: not read, so nothing about it is known. */
export type ReadItems = ReadonlyMap<string, Pick<Item, "id" | "form" | "stage" | "name" | "serial" | "product_id">>;

function sameShare(share: Share, sent: NewShare, sole: boolean, items: ReadItems, held: ReadonlySet<string>): boolean {
  if (sent.item_id !== undefined) {
    if (share.item_id !== sent.item_id) return false;
  } else if (sent.new_item) {
    const item = items.get(share.item_id);
    const wanted = sent.new_item;
    if (!item || held.has(share.item_id)) return false;
    if (item.form !== wanted.form || item.stage !== wanted.stage) return false;
    if (item.name !== (wanted.name ?? null) || item.serial !== (wanted.serial ?? null)) return false;
    if (item.product_id !== (wanted.product_id ?? null)) return false;
  } else {
    return false;
  }
  if (sent.allocated != null) return sameDecimal(share.allocated, sent.allocated);
  return sole || share.allocated === null;
}

/** A one-to-one pairing of the shares read back with the shares sent:
 *  shares come back in the server's order, not the order typed. */
function sharesPair(shares: Share[], sent: NewShare[], items: ReadItems, held: ReadonlySet<string>): boolean {
  if (shares.length !== sent.length) return false;
  const sole = sent.length === 1;
  const owner: (number | null)[] = shares.map(() => null);
  const fits = sent.map((entry) => shares.map((share) => sameShare(share, entry, sole, items, held)));
  const place = (index: number, seen: boolean[]): boolean => {
    for (let at_ = 0; at_ < shares.length; at_++) {
      if (!fits[index][at_] || seen[at_]) continue;
      seen[at_] = true;
      const other = owner[at_];
      if (other === null || place(other, seen)) {
        owner[at_] = index;
        return true;
      }
    }
    return false;
  };
  return sent.every((_, index) => place(index, shares.map(() => false)));
}

/** Whether a line read back is the one sent, by the list above. */
function sameLine(line: Line, sent: NewLine, items: ReadItems, held: ReadonlySet<string>): boolean {
  if (line.kind !== sent.kind) return false;
  if (line.description !== (sent.description ?? null)) return false;
  if (!sameDecimal(line.amount, sent.amount)) return false;
  const snapshot = sent.snapshot ?? null;
  if ((line.snapshot === null) !== (snapshot === null)) return false;
  if (line.snapshot && snapshot) {
    if (line.snapshot.currency !== snapshot.currency || !sameDecimal(line.snapshot.amount, snapshot.amount)) return false;
  }
  return sharesPair(line.shares, sent.shares ?? [], items, held);
}

/** What reading the receipt back says about lines appended without an answer:
 *  `saved` when the receipt now ends with exactly the lines sent, in order,
 *  each proved by the list above; `absent` when it has the lines it had;
 *  `changed` otherwise, when someone else wrote too or what arrived can't be
 *  shown to be what was sent, so nothing is retried and nothing is taken as
 *  saved. */
export function appendOutcome(
  before: Pick<Acquisition, "lines">,
  after: Pick<Acquisition, "lines">,
  sent: NewLine[],
  items: ReadItems = new Map(),
): "saved" | "absent" | "changed" {
  const had = before.lines.map((line) => line.id);
  const now = after.lines.map((line) => line.id);
  if (now.length === had.length && now.every((id, index) => id === had[index])) return "absent";
  const tail = after.lines.slice(had.length);
  const kept = had.every((id, index) => now[index] === id);
  const held = new Set(before.lines.flatMap((line) => line.shares.map((share) => share.item_id)));
  // One item can't be two of the items sent: the server never pays for one twice.
  const appended = tail.flatMap((line) => line.shares.map((share) => share.item_id));
  if (new Set(appended).size !== appended.length) return "changed";
  if (kept && tail.length === sent.length && tail.every((line, index) => sameLine(line, sent[index], items, held))) {
    return "saved";
  }
  return "changed";
}

/* ----------------------------------------------------------------------------
 * Reading a receipt. */

/** What a share is worth, as the order page says it (rule 6): a figure, or
 *  unknown with the reason. A share is unknown because its line's amount is,
 *  or because a bundle was never divided. */
export type ShareState =
  | { known: true; amount: string }
  | { known: false; why: "unknownLine" | "undivided" };

export function shareState(line: Pick<Line, "amount">, share: Pick<Share, "allocated">): ShareState {
  if (share.allocated !== null) return { known: true, amount: share.allocated };
  return { known: false, why: line.amount === null ? "unknownLine" : "undivided" };
}

/** An item's own cost, as its page says it: a figure with its basis, or why
 *  there is none. `undefined`: the principal may not see costs, and nothing is
 *  drawn (rule 11). */
export type CostState =
  | { shown: false }
  | { shown: true; known: true; currency: string; amount: string; snapshot: Cost["snapshot"]; acquisitionId: string; lineId: string }
  | { shown: true; known: false; why: NonNullable<Cost["reason"]>; acquisitionId: string | null };

export function costState(cost: Cost | undefined): CostState {
  if (cost === undefined) return { shown: false };
  if (cost.amount && cost.currency && cost.acquisition_id && cost.line_id) {
    return {
      shown: true,
      known: true,
      currency: cost.currency,
      amount: cost.amount,
      snapshot: cost.snapshot ?? null,
      acquisitionId: cost.acquisition_id,
      lineId: cost.line_id,
    };
  }
  return {
    shown: true,
    known: false,
    why: cost.reason ?? "no_acquisition",
    acquisitionId: cost.acquisition_id ?? null,
  };
}

/** The receipts behind a set of items, each once, in the order the items name
 *  them: what a Purchases tab lists. An item with no receipt names none. */
export function receiptsOf(costs: (Cost | undefined)[]): string[] {
  const ids: string[] = [];
  for (const cost of costs) {
    const id = cost?.acquisition_id;
    if (id && !ids.includes(id)) ids.push(id);
  }
  return ids;
}

/** An item as a share's row names it: its name, its tag, or failing both its
 *  form. Never an invented name. */
export function itemLabel(item: { name: string | null; asset_tag?: string | null }): string | null {
  return item.name ?? item.asset_tag ?? null;
}

/** Why a looked-up item cannot be the one a share pays for, or null. */
export function unfundable(item: Item, current: string | null): "assembly" | "funded" | null {
  if (item.form === "assembly") return "assembly";
  // An item is funded once (rule 8): its cost names the receipt that paid for it.
  if (item.id !== current && item.cost?.acquisition_id) return "funded";
  return null;
}
