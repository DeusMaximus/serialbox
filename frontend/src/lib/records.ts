import type { Place, Product } from "../api/types";
import { recordStrip } from "./serviceText";

/** What the reference-record screens decide before they send anything (#258's
 *  conventions, `docs/m1.md` → *Shared service and REST conventions*). Pure, so
 *  `records.test.ts` drives every rule without a browser. */

/** A name's limit, in characters, as the server counts them (`Name` in
 *  `backend/app/schemas/records.py`: `max_length=200` on the stripped text). */
export const MAX_NAME_LENGTH = 200;

/** A text field as the server will store it: stripped as the request model
 *  strips (`recordStrip`, not `trim()`, whose set is not the server's), and
 *  blank meaning not recorded, as the service turns "" into null. It shapes
 *  what a form sends; whether a field is sent at all is the person's input
 *  (`planEdit`, `FormInput`). */
export function stored(value: string | null | undefined): string | null {
  const text = recordStrip(value ?? "");
  return text === "" ? null : text;
}

/** Characters, not UTF-16 units: an emoji is one character to Python. */
export function characters(value: string): number {
  return [...value].length;
}

/** The identity facts (`_IDENTITY` in `backend/app/services/records.py`).
 *  Changing or clearing one that was recorded is a correction, and the server
 *  refuses it without a reason. Filling one in that was not recorded is an
 *  ordinary update. */
export const IDENTITY_FIELDS: ReadonlySet<string> = new Set([
  "name",
  "kind",
  "model_number",
  "manufacturer_party_id",
  "slot_type",
]);

/** An item's identity facts (#259): changing or clearing a recorded serial,
 *  product or name is a correction and needs a reason. */
export const ITEM_IDENTITY_FIELDS: ReadonlySet<string> = new Set(["name", "serial", "product_id"]);

/** How a changed name is sent. `rename`: the record has a new name, which needs
 *  no reason. `correct`: the name was recorded wrongly, which is a correction
 *  and needs one. The person chooses; the form never guesses. */
export type NameChange = "rename" | "correct";

export interface EditPlan {
  /** The PATCH body: the fields the person changed and nothing else. */
  body: Record<string, unknown>;
  /** The identity facts this edit corrects, in the order the form gave them.
   *  Non-empty means the edit needs a reason. */
  corrections: string[];
  /** Whether the person changed the name: the form then asks whether it is a
   *  new name or a correction. */
  nameChanged: boolean;
}

/** What the person did to an edit form, as `useFormInput` records it. */
export interface FormInput {
  /** The fields the person changed through input: typing, pasting, clearing,
   *  picking an option. Focus and blur are not input, and nor is a control
   *  rewriting its own value (a textarea reading CRLF as LF, a one-line input
   *  dropping a line break): a field not here is never sent. */
  changed: ReadonlySet<string>;
  /** Each text control's value as the browser rendered it when the form
   *  opened, which can differ from the stored text it was given. */
  rendered: ReadonlyMap<string, string>;
  /** Each control's value now, as the form holds it. */
  now: object;
}

/** The PATCH an edit form sends, and what it corrects.
 *
 *  `before` is the record the form opened with, raw: it decides what was
 *  recorded and whether a change is a correction. `after` is the form's values
 *  as the server would store them (`stored` for text). Only a field in
 *  `input.changed` is considered at all; it is left out when the person's
 *  input came back to what is stored, either as the server would store it
 *  (`after` equals the raw stored value) or as the control first showed it
 *  (typed into and put back). Normalisation shapes what is sent; it never
 *  decides what the person meant to change. */
export function planEdit(
  before: object,
  after: Record<string, string | number | boolean | null>,
  nameChange: NameChange,
  input: FormInput,
  identity: ReadonlySet<string> = IDENTITY_FIELDS,
): EditPlan {
  const body: Record<string, unknown> = {};
  const corrections: string[] = [];
  let nameChanged = false;
  for (const [field, value] of Object.entries(after)) {
    if (!input.changed.has(field)) continue;
    const recorded = (before as Record<string, unknown>)[field] ?? null;
    if (value === recorded) continue;
    const now = (input.now as Record<string, unknown>)[field];
    if (input.rendered.has(field) && now === input.rendered.get(field)) continue;
    if (field === "name") {
      nameChanged = true;
      if (nameChange === "rename") {
        body.rename = value;
      } else {
        body.name = value;
        corrections.push("name");
      }
      continue;
    }
    body[field] = value;
    if (identity.has(field) && recorded !== null) corrections.push(field);
  }
  return { body, corrections, nameChanged };
}

/** Every place's path, from the top place down to itself: "Home › Garage ›
 *  Spares box". An archived ancestor still belongs to the path (the tree keeps
 *  it). A parent the reader cannot see ends the path there. A loop, which the
 *  server refuses (S13), would end it too rather than hang the page. */
export function placePaths(places: readonly Place[]): Map<string, string[]> {
  const byId = new Map(places.map((place) => [place.id, place]));
  const paths = new Map<string, string[]>();
  for (const place of places) {
    const names: string[] = [];
    const seen = new Set<string>();
    let current: Place | undefined = place;
    while (current && !seen.has(current.id)) {
      seen.add(current.id);
      names.unshift(current.name);
      current = current.parent_id ? byId.get(current.parent_id) : undefined;
    }
    paths.set(place.id, names);
  }
  return paths;
}

/** The place itself and every place inside it, at any depth: what a parent
 *  picker leaves out, since putting a place inside one of these is a loop. */
export function placeAndDescendants(places: readonly Place[], id: string): Set<string> {
  const children = new Map<string, string[]>();
  for (const place of places) {
    if (!place.parent_id) continue;
    children.set(place.parent_id, [...(children.get(place.parent_id) ?? []), place.id]);
  }
  const found = new Set<string>([id]);
  const queue = [id];
  while (queue.length > 0) {
    for (const child of children.get(queue.shift() as string) ?? []) {
      if (found.has(child)) continue;
      found.add(child);
      queue.push(child);
    }
  }
  return found;
}

/** A product's end of life as the screen draws it: a day, a range, or not
 *  recorded (rule 6: unknown is never a day). The server's precision decides,
 *  never the presence of one date alone. */
export type EndOfLife =
  | { known: "unknown" }
  | { known: "exact"; on: string }
  | { known: "approximate"; from: string; to: string };

export function endOfLife(
  product: Pick<Product, "end_of_life_on" | "end_of_life_on_latest" | "end_of_life_precision">,
): EndOfLife {
  const { end_of_life_on: from, end_of_life_on_latest: to } = product;
  if (product.end_of_life_precision === "exact" && from) return { known: "exact", on: from };
  if (product.end_of_life_precision === "approximate" && from && to) {
    return { known: "approximate", from, to };
  }
  return { known: "unknown" };
}

/** The two dates an end-of-life choice sends. A range whose ends are the same
 *  day is that day. */
export function endOfLifeBody(choice: EndOfLife): {
  end_of_life_on: string | null;
  end_of_life_on_latest: string | null;
} {
  if (choice.known === "exact") return { end_of_life_on: choice.on, end_of_life_on_latest: choice.on };
  if (choice.known === "approximate") {
    return { end_of_life_on: choice.from, end_of_life_on_latest: choice.to };
  }
  return { end_of_life_on: null, end_of_life_on_latest: null };
}

/** A list's filter: every word of the query appears somewhere in the row's
 *  text, compared without case. An empty query keeps every row. */
export function matchesFilter(text: string, query: string): boolean {
  const haystack = text.toLocaleLowerCase();
  return query
    .toLocaleLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}
