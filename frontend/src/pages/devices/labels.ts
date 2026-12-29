import type { DatePrecision, HistoryEvent, ItemForm, ItemRow, StayLink } from "../../api/types";
import i18n from "../../i18n";
import { formLabel } from "../../components/purchases/text";
import { formatDate } from "../../lib/format";
import { dayOf, shortPath } from "../../lib/items";

/** What the Devices screens say in words: an item's stage and condition,
 *  a dated fact, where an item is, and what an event did.
 *
 *  An item's stage and condition as a person reads them. The wire value stays
 *  canonical; one the catalogue does not know is shown as it came, never
 *  guessed (`catalogue.test.ts` drives every member). */

function label(group: "stages" | "conditions", value: string): string {
  const key = `devices.${group}.${value}`;
  return i18n.exists(key) ? i18n.t(key as "devices.stages.planned") : value;
}

/** What an item is called: its name, else its product's name, else its tag,
 *  else what kind of item it is. The lists, the tree, the pickers, the history
 *  and the item's own heading all call it this. */
export function itemName(item: {
  name: string | null;
  form: ItemForm | null;
  product?: string | null;
  asset_tag?: string | null;
}): string {
  return (
    item.name ??
    item.product ??
    item.asset_tag ??
    i18n.t("orders.unnamedItem", { form: item.form ? formLabel(item.form) : i18n.t("devices.one") })
  );
}

/** A list row's name, by the same rule. */
export function rowName(row: Pick<ItemRow, "name" | "form" | "product_name" | "asset_tag">): string {
  return itemName({ name: row.name, form: row.form, product: row.product_name, asset_tag: row.asset_tag });
}

export const stageText = (value: string) => label("stages", value);
export const conditionText = (value: string) => label("conditions", value);

/** A dated fact as it was recorded: a day, some time between two days, or null
 *  for not recorded (rule 5: never an invented day). */
export function dayText(on: string | null | undefined, latest: string | null | undefined, precision: DatePrecision | undefined): string | null {
  const day = dayOf(on ?? null, latest ?? null, precision ?? "unknown");
  if (day.known === "exact") return formatDate(day.on);
  if (day.known === "approximate") return i18n.t("orders.dateRange", { from: formatDate(day.from), to: formatDate(day.to) });
  return null;
}

/** Where an item is, in one line: "M.2 slot 2 of the board, in pve02", inside
 *  a part with no slot, or the place a loose item is at. Nothing when nothing is known. */
export function whereText(row: ItemRow): string | null {
  const t = i18n.t;
  const path = shortPath(row.path);
  if (path) {
    const name = (value: string | null) => value ?? t("devices.unnamedParent");
    // A slot is its parent's own (rule 1): named under the parent, with the
    // root beside it when they differ.
    if (path.slot)
      return path.root
        ? t("devices.where.slotOfIn", { slot: path.slot, item: name(path.parent), root: name(path.root) })
        : t("devices.where.slotOf", { slot: path.slot, item: name(path.parent) });
    return path.root
      ? t("devices.where.inOf", { item: name(path.parent), root: name(path.root) })
      : t("devices.where.in", { item: name(path.parent) });
  }
  if (row.place_name) {
    return row.position
      ? t("devices.where.placeAt", { place: row.place_name, position: row.position })
      : t("devices.where.place", { place: row.place_name });
  }
  return null;
}

/** An item a history row links to: hidden (rule 11), or called by its name,
 *  product or tag. */
function itemLinkName(link: { item_id: string | null; name: string | null; asset_tag: string | null; product: string | null }): string {
  if (link.item_id === null) return i18n.t("history.hidden");
  return link.name ?? link.product ?? link.asset_tag ?? i18n.t("devices.unnamedParent");
}

/** A person a history row links to: hidden, or by name. */
function personName(link: { person_id: string | null; name: string | null }): string {
  return link.person_id === null ? i18n.t("history.hidden") : (link.name ?? "");
}

function stay(link: StayLink): string {
  const name = itemLinkName(link);
  return link.slot ? i18n.t("history.slotOf", { slot: link.slot, item: name }) : name;
}

function placeName(link: HistoryEvent["placed_at"]): string {
  if (!link) return "";
  if (link.place_id === null) return i18n.t("history.hidden");
  return link.position
    ? i18n.t("devices.where.placeAt", { place: link.name ?? "", position: link.position })
    : (link.name ?? "");
}

/** What an event did, in one sentence. */
export function eventText(event: HistoryEvent): string {
  const t = i18n.t;
  switch (event.type) {
    case "installed":
      return event.installed_in ? t("history.installed", { where: stay(event.installed_in) }) : t("history.types.installed");
    case "moved":
      return event.installed_in && event.removed_from
        ? t("history.moved", { from: stay(event.removed_from), to: stay(event.installed_in) })
        : t("history.types.moved");
    case "removed": {
      const from = event.removed_from ? stay(event.removed_from) : null;
      const base = from ? t("history.removed", { from }) : t("history.types.removed");
      return event.placed_at ? t("history.andPlaced", { what: base, place: placeName(event.placed_at) }) : base;
    }
    case "placed":
      if (event.placed_at) return t("history.placed", { place: placeName(event.placed_at) });
      if (event.left_place) return t("history.unplaced", { place: placeName(event.left_place) });
      return t("history.types.placed");
    case "ownership_changed":
      return event.owner ? t("history.owner", { name: personName(event.owner) }) : t("history.types.ownership_changed");
    case "assignment_changed":
      return event.assignee
        ? t("history.assignee", {
            name: event.assignee.person_id === null && event.assignee.place_id === null ? t("history.hidden") : (event.assignee.name ?? ""),
          })
        : t("history.types.assignment_changed");
    case "stage_changed":
      return event.from_stage
        ? t("history.stage", { from: stageText(event.from_stage), to: stageText(event.to_stage ?? "") })
        : t("history.firstStage", { to: stageText(event.to_stage ?? "") });
    case "condition_changed":
      return event.from_condition
        ? t("history.condition", { from: conditionText(event.from_condition), to: conditionText(event.to_condition ?? "") })
        : t("history.firstCondition", { to: conditionText(event.to_condition ?? "") });
    case "verified":
      return t("history.verified");
    default: {
      const key = `history.types.${event.type}`;
      return i18n.exists(key) ? t(key as "history.types.installed") : event.type;
    }
  }
}
