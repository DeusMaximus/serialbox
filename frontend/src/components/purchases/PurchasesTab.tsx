import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { Acquisition, Item, Party } from "../../api/types";
import { shareState } from "../../lib/acquisitions";
import { usePresentationVersion } from "../../lib/presentation";
import { useRecordRows } from "../../pages/records/data";
import { EmptyState, ErrorBanner } from "../ui";
import { usePurchases } from "./data";
import { MoneyText, UnknownAmount } from "./Money";
import { acquiredText, itemText, kindLabel, lineKindLabel } from "./text";

/** The Purchases tab of an item page and a system page (`docs/design.md` →
 *  *System page*: Overview, Parts, Used with, Coverage, Purchases, …). Built by
 *  #265 to be mounted by the item and system pages (#264): whichever merges
 *  second mounts it, and gives it the items it covers. An item page passes the
 *  item; a system page passes the system and what is installed in it, which
 *  the containment tree (#260) gives.
 *
 *  It lists each order that paid for one of those items, once, with the line
 *  and the share each item has on it. It adds nothing up: totals are M1d's
 *  (rule 8), and a share is only ever a part of its own line.
 *
 *  For a principal who may not see costs the item reads carry no `cost`, and
 *  the tab is not drawn at all (rule 11). `usePurchases(itemIds).hidden` tells
 *  the page so it can leave the tab out of its tab list too, and `.count` is
 *  the tab's count. */
export function PurchasesTab({ itemIds }: { itemIds: readonly string[] }) {
  usePresentationVersion();
  const { t } = useTranslation();
  const purchases = usePurchases(itemIds);
  const { data: parties } = useRecordRows<Party>("parties", true);
  if (purchases.hidden) return null;
  if (purchases.error) return <ErrorBanner message={t("purchases.unreadable")} />;
  if (purchases.loading) return <p className="text-sm text-muted">{t("common.loading")}</p>;
  const unpaid = purchases.items.filter((item) => item.cost && !item.cost.acquisition_id);
  return (
    <div className="space-y-4" data-testid="purchases-tab">
      {purchases.receipts.length === 0 ? (
        <EmptyState>{t("purchases.none")}</EmptyState>
      ) : (
        <ul className="space-y-3">
          {purchases.receipts.map((receipt) => (
            <li key={receipt.id}>
              <ReceiptCard
                receipt={receipt}
                items={purchases.items}
                seller={parties?.find((party) => party.id === receipt.seller_party_id)?.name ?? null}
              />
            </li>
          ))}
        </ul>
      )}
      {unpaid.length > 0 && purchases.receipts.length > 0 && (
        <p className="text-sm text-muted">
          {t("purchases.notOnAnyOrder", { items: unpaid.map(itemText).join(t("common.listSeparator")) })}
        </p>
      )}
    </div>
  );
}

function ReceiptCard({ receipt, items, seller }: { receipt: Acquisition; items: Item[]; seller: string | null }) {
  const { t } = useTranslation();
  const date = acquiredText(receipt);
  const ours = new Set(items.map((item) => item.id));
  return (
    <article className="rounded-md border border-border bg-surface">
      <Link to={`/orders/${receipt.id}`} className="block px-3.5 py-3 hover:bg-chip focus-visible:bg-chip">
        <span className="block text-sm font-medium text-text">{seller ?? t("orders.noSeller")}</span>
        <span className="mt-0.5 block text-xs text-muted">
          {[kindLabel(receipt.kind), date ?? t("orders.dateNotRecorded"), receipt.order_reference]
            .filter(Boolean)
            .join(t("common.dotSeparator"))}
        </span>
      </Link>
      <ul className="divide-y divide-rule border-t border-rule">
        {receipt.lines.flatMap((line) =>
          line.shares
            .filter((share) => ours.has(share.item_id))
            .map((share) => {
              const item = items.find((row) => row.id === share.item_id);
              const state = shareState(line, share);
              return (
                <li key={share.id} className="flex flex-wrap items-start justify-between gap-2 px-3.5 py-2.5 text-sm">
                  <span className="min-w-0">
                    <span className="block text-text">{item ? itemText(item) : t("orders.itemUnreadable")}</span>
                    <span className="block text-xs text-muted">
                      {t("purchases.onLine", { position: line.position, kind: lineKindLabel(line.kind) })}
                    </span>
                  </span>
                  {state.known ? (
                    <MoneyText currency={receipt.currency} amount={state.amount} />
                  ) : (
                    <UnknownAmount why={t(`orders.shareWhy.${state.why}`)} />
                  )}
                </li>
              );
            }),
        )}
      </ul>
    </article>
  );
}
