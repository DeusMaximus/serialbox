import { useInfiniteQuery, useQueries, useQuery, type useQueryClient } from "@tanstack/react-query";

import { acquisitionKeys, ApiError, itemKeys, items, tagSettings } from "../../api/client";
import type { ItemDetail, ItemListQuery, Product, TreeNode } from "../../api/types";
import { useItems } from "../../components/purchases/data";
import i18n from "../../i18n";
import { uncertain } from "../../lib/acquisitions";
import { containmentRule } from "../../lib/items";
import { refusalMessage, useRecordRows } from "../records/data";
import { itemName } from "./labels";

/** The reads and write outcomes the Devices screens share (#264). */

const PAGE = 50;

export function useItem(reference: string) {
  return useQuery({
    queryKey: itemKeys.one(reference),
    queryFn: () => items.get(reference),
    enabled: reference !== "",
  });
}

/** A list or a search, read from the server a page at a time: the Devices lists
 *  can hold thousands of items (`docs/design.md` → *Lists*). */
export function useItemPages(query: ItemListQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: itemKeys.list(query),
    queryFn: ({ pageParam }) => items.list({ ...query, offset: pageParam, limit: PAGE }),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.offset + last.limit : undefined),
    enabled,
  });
}

export function useTree(reference: string) {
  return useQuery({ queryKey: itemKeys.tree(reference), queryFn: () => items.tree(reference), enabled: reference !== "" });
}

/** Each node's own slots, read once per node. */
/** What each node of a tree is called and its serial, from each item's own
 *  read: the tree names an item only by its name, and an unnamed one is called
 *  by its product or tag, as the lists call it. */
export function useNodeDetails(nodes: readonly TreeNode[]) {
  const reads = useItems(nodes.map((node) => node.item_id));
  const products = useRecordRows<Product>("products", true);
  const productName = new Map((products.data ?? []).map((row) => [row.id, row.name]));
  return new Map(
    nodes.map((node, index) => {
      const detail = reads[index]?.data;
      const name = itemName({
        name: node.name,
        form: node.form,
        product: detail?.product_id ? (productName.get(detail.product_id) ?? null) : null,
        asset_tag: detail?.asset_tag ?? null,
      });
      return [node.item_id, { name, serial: detail?.serial ?? null }];
    }),
  );
}

export function useSlotsOf(ids: readonly string[]) {
  return useQueries({
    queries: ids.map((id) => ({ queryKey: itemKeys.slots(id), queryFn: () => items.slots(id) })),
  });
}

export function useEvents(reference: string) {
  return useInfiniteQuery({
    queryKey: itemKeys.events(reference),
    queryFn: ({ pageParam }) => items.events(reference, { offset: pageParam, limit: PAGE }),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.offset + last.limit : undefined),
    enabled: reference !== "",
  });
}

export function useTagSettings() {
  return useQuery({ queryKey: itemKeys.tagSettings(), queryFn: tagSettings.get });
}

/** After an item write: the item as the server holds it now, and every item
 *  read (lists, counts, trees, slots, histories) and every receipt read again,
 *  since a write can move a part, a tag or a cost any of them shows. */
export async function itemsChanged(
  queryClient: ReturnType<typeof useQueryClient>,
  saved?: ItemDetail,
): Promise<void> {
  if (saved) queryClient.setQueryData(itemKeys.one(saved.id), saved);
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: itemKeys.all }),
    queryClient.invalidateQueries({ queryKey: acquisitionKeys.all }),
  ]);
}

/** Whether a write's answer was lost: the outcome is then unknown, and the form
 *  that sent it never sends again by itself (the owner's decision on #265). */
export function answerLost(error: unknown): boolean {
  return uncertain(error, error instanceof ApiError ? error.status : null);
}

/** A refusal in the person's terms, beside the action that caused it. A
 *  containment refusal is one of the server's registered sentences and is said
 *  in the catalogue's words for that rule; anything else is said as the
 *  reference-record screens say it. */
export function itemRefusal(error: unknown): string {
  const t = i18n.t;
  if (error instanceof ApiError) {
    const rule = containmentRule(error.detail);
    if (rule) return t(`devices.refusal.${rule}`);
    const field = typeof error.params.field === "string" ? error.params.field : null;
    if (error.code === "record.conflict" && field === "asset_tag") return t("devices.refusal.tagTaken");
    if (error.code === "record.invalid" && field === "asset_tag") return t("devices.refusal.tagInvalid");
    if (error.code === "record.invalid" && field === "last_verified_on") return t("devices.refusal.verified");
    if (error.code === "record.invalid" && (field === "assignee_place_id" || field === "assignee_person_id")) {
      return t("devices.refusal.assignee");
    }
    if (error.code === "record.invalid" && field === "owner_id") return t("devices.refusal.owner");
  }
  return refusalMessage(error);
}
