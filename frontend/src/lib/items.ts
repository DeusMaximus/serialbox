import type {
  Category,
  DatePrecision,
  DeviceEntry,
  ItemCounts,
  ItemForm,
  ItemSlot,
  PathStep,
  TagSettings,
  TagSettingsEdit,
  TreeNode,
} from "../api/types";
import containmentRules from "./__fixtures__/containment-rules.json";
import { endOfLife, endOfLifeBody, type EndOfLife } from "./records";

/** What the Devices screens decide before they draw or send anything (#264).
 *  Pure, so `items.test.ts` drives every rule without a browser. The server
 *  judges every write: these say what the screen shows and what a form sends. */

/* ----------------------------------------------------------------------------
 * The menu. */

/** Where each Devices entry lives, and whether it always shows. The four that
 *  always show are the ones every inventory is expected to use (`docs/design.md`
 *  → *Empty entries*); Network is Infrastructure's, which is M2's. */
export const DEVICE_MENU: readonly { entry: DeviceEntry; to: string; always: boolean }[] = [
  { entry: "systems", to: "/systems", always: true },
  { entry: "phones_tablets", to: "/phones-tablets", always: false },
  { entry: "parts", to: "/parts", always: true },
  { entry: "accessories", to: "/accessories", always: true },
  { entry: "expansions", to: "/expansions", always: false },
];

/** Which entries the menu shows and which it hides as empty. Counts that are
 *  not known (still loading, or unreadable) hide nothing: unknown is not zero
 *  (rule 6). An entry the person is on stays shown, so following a link to an
 *  empty list never leaves the menu without the entry they are in. */
export function menuEntries(
  counts: ItemCounts | undefined,
  current: string,
): { shown: typeof DEVICE_MENU; hidden: typeof DEVICE_MENU } {
  const empty = (entry: (typeof DEVICE_MENU)[number]) =>
    counts !== undefined && !entry.always && counts[entry.entry] === 0 && !current.startsWith(entry.to);
  return { shown: DEVICE_MENU.filter((entry) => !empty(entry)), hidden: DEVICE_MENU.filter(empty) };
}

/** The list an item's kind belongs to, for its page's way back. A device or
 *  assembly with the smartphone or tablet role is listed under Phones & tablets,
 *  but nothing in M1a records a role, so every system goes back to Systems. */
export function entryOf(form: ItemForm): DeviceEntry {
  if (form === "part") return "parts";
  if (form === "accessory") return "accessories";
  if (form === "expansion") return "expansions";
  return "systems";
}

export function entryPath(entry: DeviceEntry): string {
  return DEVICE_MENU.find((row) => row.entry === entry)?.to ?? "/systems";
}

/** A system is a complete device or an assembly: a root, with a role and things
 *  installed in it. */
export function isSystem(form: ItemForm): boolean {
  return form === "device" || form === "assembly";
}

/** What may take parts: everything but an accessory (`docs/schema.md` → *What
 *  may go in what*). */
export function takesParts(form: ItemForm | null): boolean {
  return form !== null && form !== "accessory";
}

/* ----------------------------------------------------------------------------
 * Rows and paths. */

/** The occupied slot and the first parent, which owns the slot (rule 1), and
 *  the root when it is another item. Null for a loose item, and
 *  for a masked path (a hidden parent masks all of it). */
export function shortPath(path: readonly PathStep[] | null): { slot: string | null; parent: string | null; root: string | null } | null {
  if (!path || path.length === 0) return null;
  const first = path[0];
  const root = path[path.length - 1];
  return { slot: first.slot, parent: first.name, root: path.length > 1 ? root.name : null };
}

/** A kit's unit count as typed: a whole number from 1 to the column's
 *  largest, digits only, or null. Nothing is rounded, truncated or defaulted:
 *  "2.5", "1e2", "0" and a cleared field are refused, not sent as something
 *  else. */
export const MAX_UNIT_COUNT = 2_147_483_647;
export function unitCount(text: string): number | null {
  const trimmed = text.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return value >= 1 && value <= MAX_UNIT_COUNT ? value : null;
}

/** The tag field's rule (`asset_tags.enabled`): a category's own setting, else
 *  the section's, else the kind's. A category or section that says nothing
 *  (null) defers. */
export function tagsInUse(
  form: ItemForm,
  category: Pick<Category, "asset_tags_in_use"> | null,
  section: { asset_tags_in_use: boolean | null } | null,
  settings: TagSettings,
): boolean {
  if (category && category.asset_tags_in_use !== null) return category.asset_tags_in_use;
  if (section && section.asset_tags_in_use !== null) return section.asset_tags_in_use;
  if (form === "part") return settings.asset_tags_parts;
  if (form === "accessory") return settings.asset_tags_accessories;
  if (form === "expansion") return settings.asset_tags_expansions;
  return settings.asset_tags_systems;
}

/** The tag the next record would get: prefix and zero-filled number. */
export function nextTag(settings: Pick<TagSettings, "asset_tag_prefix" | "asset_tag_digits" | "asset_tag_next">): string {
  return settings.asset_tag_prefix + String(settings.asset_tag_next).padStart(settings.asset_tag_digits, "0");
}

/* ----------------------------------------------------------------------------
 * Dates. An item's dated facts are each a day, a range, or not recorded. */

export function dayOf(on: string | null, latest: string | null, precision: DatePrecision): EndOfLife {
  return endOfLife({ end_of_life_on: on, end_of_life_on_latest: latest, end_of_life_precision: precision });
}

/** A dated fact's two fields under its own names: `{key}` and `{key}_latest`. */
export function dayBody<K extends string>(key: K, choice: EndOfLife): Record<K | `${K}_latest`, string | null> {
  const body = endOfLifeBody(choice);
  return { [key]: body.end_of_life_on, [`${key}_latest`]: body.end_of_life_on_latest } as Record<
    K | `${K}_latest`,
    string | null
  >;
}

/** An occurrence date as the containment actions take it. Unknown is sent as
 *  nothing at all: an omitted date is unknown, as the server reads it. */
export function occurrence(choice: EndOfLife): { occurred_at?: string; occurred_at_latest?: string } {
  if (choice.known === "exact") return { occurred_at: choice.on };
  if (choice.known === "approximate") return { occurred_at: choice.from, occurred_at_latest: choice.to };
  return {};
}

/* ----------------------------------------------------------------------------
 * The tree. */

export interface TreeRow extends TreeNode {
  /** The node's own free slots: present and with no open installation. Null
   *  while they are not read. */
  free: ItemSlot[] | null;
  /** The node's slots, read, and there are none. */
  noSlots: boolean;
}

/** The tree as drawn: each node followed by its children, depth first, with
 *  its free slots beside it. The server's flat list is ordered by depth
 *  (`services/tree.composition`), so the rows are put in drawing order here.
 *  Children follow their parent's slot order, then those in no slot, by name.
 *  A slot is free when no child of that node occupies it. A node whose parent
 *  is not in the list (it cannot be, but nothing is dropped) is drawn last. */
export function treeRows(nodes: readonly TreeNode[], slots: ReadonlyMap<string, ItemSlot[] | undefined>): TreeRow[] {
  const taken = new Set(nodes.map((node) => node.slot_id).filter((id): id is string => id !== null));
  const row = (node: TreeNode): TreeRow => {
    const own = slots.get(node.item_id);
    return {
      ...node,
      free: own ? own.filter((slot) => !taken.has(slot.id)) : null,
      noSlots: own !== undefined && own.length === 0,
    };
  };
  const children = new Map<string, TreeNode[]>();
  for (const node of nodes) {
    if (node.parent_item_id === null) continue;
    children.set(node.parent_item_id, [...(children.get(node.parent_item_id) ?? []), node]);
  }
  const position = (parent: string, node: TreeNode) => {
    const at = slots.get(parent)?.findIndex((slot) => slot.id === node.slot_id) ?? -1;
    return at === -1 ? Number.MAX_SAFE_INTEGER : at;
  };
  const ordered: TreeRow[] = [];
  const seen = new Set<string>();
  const visit = (node: TreeNode) => {
    if (seen.has(node.item_id)) return;
    seen.add(node.item_id);
    ordered.push(row(node));
    const below = [...(children.get(node.item_id) ?? [])].sort(
      (a, b) =>
        position(node.item_id, a) - position(node.item_id, b) ||
        (a.slot ?? "").localeCompare(b.slot ?? "") ||
        (a.name ?? "").localeCompare(b.name ?? "") ||
        a.item_id.localeCompare(b.item_id),
    );
    below.forEach(visit);
  };
  if (nodes.length > 0) visit(nodes[0]);
  for (const node of nodes) if (!seen.has(node.item_id)) visit(node);
  return ordered;
}

/** A node and everything under it: where a part being moved cannot go, since
 *  that would be a loop. The service is still the one that refuses a loop. */
export function nodeAndBelow(nodes: readonly TreeNode[], id: string): Set<string> {
  const found = new Set<string>([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const node of nodes) {
      if (node.parent_item_id && found.has(node.parent_item_id) && !found.has(node.item_id)) {
        found.add(node.item_id);
        grew = true;
      }
    }
  }
  return found;
}

/* ----------------------------------------------------------------------------
 * Refusals. */

export type ContainmentRule = keyof typeof containmentRules.rules;

const BY_SENTENCE = new Map(
  Object.entries(containmentRules.rules).map(([rule, sentence]) => [sentence, rule as ContainmentRule]),
);

/** Which registered containment rule a refusal's sentence is, if any. The
 *  sentences are the server's own fixed text (`containment-rules.json`, held to
 *  `CONTAINMENT_RULES` by the backend suite), so the match is exact. */
export function containmentRule(detail: string | null | undefined): ContainmentRule | null {
  return detail ? (BY_SENTENCE.get(detail) ?? null) : null;
}

/** The tag settings' switches by kind, in the order Settings shows them. */
export const TAG_KINDS = ["asset_tags_systems", "asset_tags_parts", "asset_tags_accessories", "asset_tags_expansions"] as const;

/** The form's controls: the numbers as typed text, the switches as is. */
export type TagSettingsDraft = {
  asset_tag_auto: boolean;
  asset_tag_prefix: string;
  asset_tag_digits: string;
  asset_tag_next: string;
} & Record<(typeof TAG_KINDS)[number], boolean>;

export function tagSettingsShown(saved: TagSettings): TagSettingsDraft {
  return {
    asset_tag_auto: saved.asset_tag_auto,
    asset_tag_prefix: saved.asset_tag_prefix,
    asset_tag_digits: String(saved.asset_tag_digits),
    asset_tag_next: String(saved.asset_tag_next),
    asset_tags_systems: saved.asset_tags_systems,
    asset_tags_parts: saved.asset_tags_parts,
    asset_tags_accessories: saved.asset_tags_accessories,
    asset_tags_expansions: saved.asset_tags_expansions,
  };
}

/** What a save sends: each edited control whose value differs from the
 *  settings as last read, and nothing the person did not touch. */
export function tagSettingsEdit(saved: TagSettings, edits: Partial<TagSettingsDraft>): TagSettingsEdit {
  const out: TagSettingsEdit = {};
  if (edits.asset_tag_auto !== undefined && edits.asset_tag_auto !== saved.asset_tag_auto) out.asset_tag_auto = edits.asset_tag_auto;
  if (edits.asset_tag_prefix !== undefined && edits.asset_tag_prefix !== saved.asset_tag_prefix)
    out.asset_tag_prefix = edits.asset_tag_prefix;
  if (edits.asset_tag_digits !== undefined && Number(edits.asset_tag_digits) !== saved.asset_tag_digits)
    out.asset_tag_digits = Number(edits.asset_tag_digits);
  if (edits.asset_tag_next !== undefined && Number(edits.asset_tag_next) !== saved.asset_tag_next)
    out.asset_tag_next = Number(edits.asset_tag_next);
  for (const kind of TAG_KINDS) {
    const value = edits[kind];
    if (value !== undefined && value !== saved[kind]) out[kind] = value;
  }
  return out;
}

/* ----------------------------------------------------------------------------
 * The tag settings form's draft (#264).
 *
 * The draft is each control whose entered value differs from what is saved,
 * compared as a save would send it. While a save is on its way, a control it
 * sent stays in the draft whatever is entered: entering the saved value then
 * undoes what that save stores, and is a decision of its own. Each step keeps
 * that true:
 *
 * - an edit: kept if it differs from what is saved, or if its control is in the
 *   save on its way; otherwise (an edit back to the saved value) dropped;
 * - a refetch: each edit now equal to what is saved is dropped, except a
 *   control in the save on its way;
 * - a save sent: the draft is unchanged, and what was sent is remembered;
 * - a save answered: the answer is what is saved; each control still as it was
 *   sent is settled, and the refetch rule is applied to the rest;
 * - a save refused: nothing was stored; what was sent is forgotten, and the
 *   refetch rule is applied, so a control whose only difference was undoing
 *   that save is dropped;
 * - a save lost: the draft is kept as shown, with what was sent, and nothing
 *   more is sent from the form.
 *
 * So a control edited and then put back is no longer in the draft, and a
 * later refetch can't turn it into a change nobody asked for. */

export interface TagDraft {
  edits: Partial<TagSettingsDraft>;
  /** What the save on its way sent, or null. */
  sending: Partial<TagSettingsDraft> | null;
}

export const NO_TAG_DRAFT: TagDraft = { edits: {}, sending: null };

type TagControl = keyof TagSettingsDraft;

/** Whether a control's entered value is what is saved, as a save would send it:
 *  a number by its value, everything else as it is. */
function sameAsSaved(key: TagControl, value: TagSettingsDraft[TagControl], saved: TagSettings): boolean {
  if (key === "asset_tag_digits" || key === "asset_tag_next") {
    return typeof value === "string" && /^\d+$/.test(value) && Number(value) === saved[key];
  }
  return value === saved[key];
}

function pruned(edits: Partial<TagSettingsDraft>, saved: TagSettings, sending: Partial<TagSettingsDraft> | null): Partial<TagSettingsDraft> {
  const out: Partial<TagSettingsDraft> = {};
  for (const [key, value] of Object.entries(edits) as [TagControl, TagSettingsDraft[TagControl]][]) {
    if ((sending && key in sending) || !sameAsSaved(key, value, saved)) (out as Record<string, unknown>)[key] = value;
  }
  return out;
}

export function tagDraftEdited(draft: TagDraft, saved: TagSettings, patch: Partial<TagSettingsDraft>): TagDraft {
  return { ...draft, edits: pruned({ ...draft.edits, ...patch }, saved, draft.sending) };
}

export function tagDraftRead(draft: TagDraft, saved: TagSettings): TagDraft {
  return { ...draft, edits: pruned(draft.edits, saved, draft.sending) };
}

/** The draft once its save is sent, and the body sent. */
export function tagDraftSent(draft: TagDraft, saved: TagSettings): { draft: TagDraft; body: TagSettingsEdit } {
  const body = tagSettingsEdit(saved, draft.edits);
  const sending: Partial<TagSettingsDraft> = {};
  for (const key of Object.keys(body) as TagControl[]) (sending as Record<string, unknown>)[key] = draft.edits[key];
  return { draft: { ...draft, sending }, body };
}

export function tagDraftAnswered(draft: TagDraft, answer: TagSettings): TagDraft {
  const edits = draft.sending ? settledEdits(draft.edits, draft.sending) : draft.edits;
  return { edits: pruned(edits, answer, null), sending: null };
}

export function tagDraftRefused(draft: TagDraft, saved: TagSettings): TagDraft {
  return { edits: pruned(draft.edits, saved, null), sending: null };
}

/** The edits left once a save of `sent` has been answered: each control edited
 *  again since it was sent stays edited; the rest now read as saved. */
export function settledEdits(current: Partial<TagSettingsDraft>, sent: Partial<TagSettingsDraft>): Partial<TagSettingsDraft> {
  const out: Partial<TagSettingsDraft> = {};
  for (const [key, value] of Object.entries(current) as [keyof TagSettingsDraft, TagSettingsDraft[keyof TagSettingsDraft]][]) {
    if (!(key in sent) || sent[key] !== value) (out as Record<string, unknown>)[key] = value;
  }
  return out;
}
