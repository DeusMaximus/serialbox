import type { AcquisitionHeader, Item } from "../../api/types";
import i18n from "../../i18n";
import { acquiredOn, itemLabel } from "../../lib/acquisitions";
import { formatDate } from "../../lib/format";

/** Wire vocabularies as a person reads them, and the receipt's date. The wire
 *  value stays canonical; an unknown one is shown as it came, never guessed
 *  (`catalogue.test.ts` drives every member). */

function label(group: string, value: string): string {
  const key = `orders.${group}.${value}`;
  return i18n.exists(key) ? i18n.t(key as "orders.kinds.purchase") : value;
}

export const kindLabel = (value: string) => label("kinds", value);
export const lineKindLabel = (value: string) => label("lineKinds", value);
export const sellerTypeLabel = (value: string) => label("sellerTypes", value);
export const conditionLabel = (value: string) => label("conditions", value);
export const formLabel = (value: string) => label("forms", value);
export const stageLabel = (value: string) => label("stages", value);

/** When the receipt says it happened: a day, some time between two days, or
 *  null for not recorded (rule 5: never an invented day). */
export function acquiredText(header: Pick<AcquisitionHeader, "acquired_on" | "acquired_on_latest" | "acquired_precision">): string | null {
  const known = acquiredOn(header);
  if (known.known === "exact") return formatDate(known.on);
  if (known.known === "approximate") {
    return i18n.t("orders.dateRange", { from: formatDate(known.from), to: formatDate(known.to) });
  }
  return null;
}

/** An item as a row names it: its name or tag, else what kind of item it is. */
export function itemText(item: Pick<Item, "name" | "asset_tag" | "form">): string {
  return itemLabel(item) ?? i18n.t("orders.unnamedItem", { form: formLabel(item.form) });
}
