import { useQueries, useQuery } from "@tanstack/react-query";

import { acquisitionKeys, acquisitions, itemKeys, items, listAllAcquisitions } from "../../api/client";
import type { Acquisition, ItemDetail } from "../../api/types";
import { receiptsOf } from "../../lib/acquisitions";

/** The reads the receipt screens and the Purchases tab share. Each key is
 *  under `acquisitionKeys.all` or `itemKeys.all`, so a receipt write that
 *  invalidates both roots refreshes every cost it moved. */

/** What a new snapshot converts into (`GET /tenant-settings`). */
export function useReferenceCurrency() {
  return useQuery({
    queryKey: acquisitionKeys.reference(),
    queryFn: acquisitions.reference,
    staleTime: 60_000,
  });
}

export function useAcquisition(id: string) {
  return useQuery({
    queryKey: acquisitionKeys.one(id),
    queryFn: () => acquisitions.get(id),
    enabled: id !== "",
  });
}

export function useAcquisitionRows() {
  return useQuery({ queryKey: acquisitionKeys.list(), queryFn: listAllAcquisitions });
}

/** Several items by id, each its own query, in the order given. */
export function useItems(ids: readonly string[]) {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: itemKeys.one(id),
      queryFn: () => items.get(id),
    })),
  });
}

/** The Purchases tab's reads: each item, then each receipt their costs name,
 *  once. `hidden` is the service's answer that this principal sees no costs: an
 *  item read came back without `cost` (rule 11), and the tab is not drawn. */
export function usePurchases(itemIds: readonly string[]) {
  const itemQueries = useItems(itemIds);
  const loaded = itemQueries.every((query) => query.data !== undefined);
  const rows = itemQueries.map((query) => query.data).filter((item): item is ItemDetail => item !== undefined);
  const hidden = rows.some((item) => item.cost === undefined);
  const receiptIds = hidden ? [] : receiptsOf(rows.map((item) => item.cost));
  const receiptQueries = useQueries({
    queries: receiptIds.map((id) => ({
      queryKey: acquisitionKeys.one(id),
      queryFn: () => acquisitions.get(id),
    })),
  });
  const receipts = receiptQueries
    .map((query) => query.data)
    .filter((receipt): receipt is Acquisition => receipt !== undefined);
  const error =
    itemQueries.find((query) => query.error)?.error ?? receiptQueries.find((query) => query.error)?.error ?? null;
  return {
    items: rows,
    receipts,
    hidden,
    loading: !loaded || receipts.length < receiptIds.length,
    error,
    /** The tab's count: the receipts behind these items. */
    count: receiptIds.length,
  };
}
