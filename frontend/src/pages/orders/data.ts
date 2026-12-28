import type { useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { ApiError, acquisitionKeys, itemKeys, items } from "../../api/client";
import type { Acquisition, Party, Product } from "../../api/types";
import { useReferenceCurrency } from "../../components/purchases/data";
import i18n from "../../i18n";
import type { DraftErrors, ErrorKey, ShareDraft } from "../../lib/acquisitions";
import { fieldLabel } from "../../lib/labels";
import { refusalMessage, useRecordRows } from "../records/data";

/** After a receipt write: the receipt as the server now holds it, the Orders
 *  list read again, and every item read again, since a share's change moves
 *  an item's own cost. */
export async function receiptSaved(
  queryClient: ReturnType<typeof useQueryClient>,
  saved: Acquisition,
): Promise<void> {
  queryClient.setQueryData(acquisitionKeys.one(saved.id), saved);
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: acquisitionKeys.list() }),
    queryClient.invalidateQueries({ queryKey: itemKeys.all }),
  ]);
}

/** A check's verdict in words. */
export function errorText(key: ErrorKey | undefined): string | undefined {
  return key ? i18n.t(`orders.errors.${key}`) : undefined;
}

/** A path's error, for a control. */
export function at(errors: DraftErrors, path: string): string | undefined {
  return errorText(errors[path]);
}

/** A receipt refusal in the person's terms. The receipt routes answer with the
 *  reference routes' three codes and the field they concern (`docs/m1.md`):
 *  the field is named, never the value. What the person can do about it is
 *  said here; anything else falls back to the records screens' wording. */
export function receiptRefusal(error: unknown): string {
  const t = i18n.t;
  if (!(error instanceof ApiError)) return t("common.requestFailed");
  const field = typeof error.params.field === "string" ? error.params.field : null;
  if (error.code === "record.conflict" && field === "item_id") return t("orders.refusal.funded");
  if (error.code === "record.invalid") {
    if (field === "allocated") return t("orders.refusal.shares");
    if (field === "amount") return t("orders.refusal.amount");
    if (field === "snapshot") return t("orders.refusal.snapshot");
    if (field === "currency") return t("orders.refusal.currency");
    if (field === "item_id") return t("orders.refusal.assembly");
    if (field === "reason") return t("records.refusal.reasonRequired");
    if (field === "reference_currency") return t("orders.refusal.noReference");
    if (field) return t("records.refusal.invalid", { field: fieldLabel(field) });
  }
  if (error.code === "record.missing" && (field === "id" || field === "item_id")) {
    return t("orders.refusal.itemMissing");
  }
  return refusalMessage(error);
}

/** Whether a refusal says an item a share named could not be found: an
 *  unknown item is refused under `id` in a POST or `add_lines` and under
 *  `item_id` when re-pointing a share (`docs/m1.md`; #257). */
export function itemMissing(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.code === "record.missing" &&
    (error.params.field === "id" || error.params.field === "item_id")
  );
}

/** Which of the shares that name an existing item no longer finds it: each is
 *  read again, so the refusal lands on the control that caused it. */
export async function missingShares(
  shares: { path: string; share: Pick<ShareDraft, "mode" | "resolved"> }[],
): Promise<DraftErrors> {
  const errors: DraftErrors = {};
  await Promise.all(
    shares
      .filter(({ share }) => share.mode === "existing" && share.resolved)
      .map(async ({ path, share }) => {
        try {
          await items.get(share.resolved?.id ?? "");
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) errors[path] = "itemUnresolved";
        }
      }),
  );
  return errors;
}

/** A failure's HTTP status, or null when no answer arrived. */
export function statusOf(error: unknown): number | null {
  return error instanceof ApiError ? error.status : null;
}

/** Every supplier, archived ones too: a receipt keeps naming a seller after
 *  the seller is archived (rule 10). */
export function usePartyNames() {
  const query = useRecordRows<Party>("parties", true);
  const byId = useMemo(() => new Map((query.data ?? []).map((party) => [party.id, party])), [query.data]);
  return { ...query, byId };
}

/** The pickers' choices: current records, archived ones left out (rule 10). */
export function usePickers() {
  const parties = useRecordRows<Party>("parties", false);
  const products = useRecordRows<Product>("products", false);
  const reference = useReferenceCurrency();
  return { parties, products, reference };
}
