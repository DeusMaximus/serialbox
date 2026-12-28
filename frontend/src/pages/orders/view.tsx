import { Pencil, Plus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";

import type { Acquisition, Item, Line } from "../../api/types";
import { RecordList } from "../../components/RecordList";
import { useAcquisition, useAcquisitionRows, useItems } from "../../components/purchases/data";
import { MoneyText, SnapshotText, UnknownAmount } from "../../components/purchases/Money";
import {
  acquiredText,
  conditionLabel,
  itemText,
  kindLabel,
  lineKindLabel,
  sellerTypeLabel,
} from "../../components/purchases/text";
import { ButtonLink, Chip } from "../../components/ui";
import { shareState } from "../../lib/acquisitions";
import { usePresentationVersion } from "../../lib/presentation";
import { ErrorBanner, Facts, RecordHeading } from "../records/shared";
import { receiptRefusal, usePartyNames } from "./data";

/** Orders: the menu's name for acquisitions (`docs/design.md` → *Shell and
 *  navigation*). The model, the API and MCP keep "acquisition". A gift or a
 *  trade is here too: "Orders" holds things that are not orders (design →
 *  *Where the design and the model differ*, 4), and its row says which. */

export function OrdersList() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { data, error } = useAcquisitionRows();
  const { byId, error: partiesError } = usePartyNames();
  const seller = (id: string | null) => (id ? (byId.get(id)?.name ?? null) : null);
  return (
    <RecordList
      title={t("orders.title")}
      description={t("orders.description")}
      add={{ label: t("orders.add"), to: "/orders/new" }}
      rows={data}
      error={error ?? partiesError}
      href={(row) => `/orders/${row.id}`}
      name={(row) => seller(row.seller_party_id) ?? t("orders.noSeller")}
      filterText={(row) =>
        [
          seller(row.seller_party_id),
          row.order_reference,
          row.notes,
          row.currency,
          kindLabel(row.kind),
          acquiredText(row),
        ]
          .filter(Boolean)
          .join(" ")
      }
      details={(row) => (
        <>
          {acquiredText(row) ?? t("orders.dateNotRecorded")}
          {row.order_reference && (
            <>
              {t("common.dotSeparator")}
              <span className="font-mono">{row.order_reference}</span>
            </>
          )}
          {t("common.dotSeparator")}
          <span className="font-mono">{row.currency}</span>
        </>
      )}
      chips={(row) => <Chip>{kindLabel(row.kind)}</Chip>}
      empty={t("orders.empty")}
    />
  );
}

export function OrderPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: receipt, error } = useAcquisition(id);
  const { byId } = usePartyNames();
  const back = { to: "/orders", label: t("orders.title") };
  if (!receipt) {
    return (
      <div className="space-y-4">
        <RecordHeading back={back} title={t("orders.one")} />
        {error ? (
          <ErrorBanner message={receiptRefusal(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )}
      </div>
    );
  }
  const seller = receipt.seller_party_id ? (byId.get(receipt.seller_party_id)?.name ?? null) : null;
  const market = receipt.marketplace_party_id ? (byId.get(receipt.marketplace_party_id)?.name ?? null) : null;
  // A warranty replacement and a harvest are written by M1c's flows, and the
  // service corrects neither here.
  const editable = receipt.kind === "purchase" || receipt.kind === "gift" || receipt.kind === "trade";
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={seller ?? t("orders.noSeller")}
        chips={<Chip>{kindLabel(receipt.kind)}</Chip>}
        actions={
          editable && (
            <>
              <ButtonLink to={`/orders/${receipt.id}/edit`} variant="secondary">
                <Pencil aria-hidden className="size-4" />
                {t("orders.editDetails")}
              </ButtonLink>
              <ButtonLink to={`/orders/${receipt.id}/add-lines`} variant="secondary">
                <Plus aria-hidden className="size-4" />
                {t("orders.addLines")}
              </ButtonLink>
            </>
          )
        }
      />
      <Facts
        rows={[
          { label: t("fieldName.acquired_on"), value: acquiredText(receipt) },
          { label: t("fieldName.seller_party_id"), value: seller },
          { label: t("fieldName.marketplace_party_id"), value: market },
          {
            label: t("fieldName.seller_type"),
            value: receipt.seller_type === "unknown" ? null : sellerTypeLabel(receipt.seller_type),
          },
          {
            label: t("fieldName.condition"),
            value: receipt.condition === "unknown" ? null : conditionLabel(receipt.condition),
          },
          {
            label: t("fieldName.order_reference"),
            value: receipt.order_reference && <span className="font-mono">{receipt.order_reference}</span>,
          },
          { label: t("fieldName.currency"), value: <span className="font-mono">{receipt.currency}</span> },
          { label: t("fieldName.notes"), value: receipt.notes },
        ]}
      />
      <ReceiptLines receipt={receipt} editable={editable} />
    </div>
  );
}

/** The receipt's lines in receipt order, each with its amount in the receipt's
 *  currency, and an item line's items with their shares. Nothing is added up:
 *  what was paid is a total, and totals are M1d's. */
export function ReceiptLines({ receipt, editable }: { receipt: Acquisition; editable: boolean }) {
  const { t } = useTranslation();
  const ids = receipt.lines.flatMap((line) => line.shares.map((share) => share.item_id));
  const itemQueries = useItems(ids);
  const byId = new Map(
    itemQueries.map((query) => query.data).filter((item): item is Item => item !== undefined).map((item) => [item.id, item]),
  );
  return (
    <section className="space-y-2" aria-labelledby="receipt-lines">
      <h2 id="receipt-lines" className="text-sm font-semibold text-text">
        {t("orders.lines", { count: receipt.lines.length })}
      </h2>
      <ol className="divide-y divide-rule rounded-md border border-border bg-surface" data-testid="receipt-lines">
        {receipt.lines.map((line) => (
          <li key={line.id} className="space-y-2 px-3.5 py-3" data-testid="receipt-line">
            <LineRow line={line} currency={receipt.currency} receiptId={receipt.id} editable={editable} />
            {line.shares.length > 0 && (
              <ul className="space-y-1.5 border-s-2 border-rule ps-3">
                {line.shares.map((share) => {
                  const item = byId.get(share.item_id);
                  const state = shareState(line, share);
                  return (
                    <li
                      key={share.id}
                      className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 text-sm"
                      data-testid="receipt-share"
                    >
                      <span className="min-w-0">
                        <span className="block text-text">{item ? itemText(item) : t("orders.itemLoading")}</span>
                        {item?.serial && <span className="block font-mono text-xs text-muted">{item.serial}</span>}
                      </span>
                      {state.known ? (
                        <MoneyText currency={receipt.currency} amount={state.amount} />
                      ) : (
                        <UnknownAmount why={t(`orders.shareWhy.${state.why}`)} />
                      )}
                    </li>
                  );
                })}
                {line.unallocated !== null && line.unallocated_minor !== 0 && (
                  <li className="flex flex-wrap justify-between gap-x-3 text-sm text-muted">
                    <span>{t("orders.unallocated")}</span>
                    <MoneyText currency={receipt.currency} amount={line.unallocated} />
                  </li>
                )}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

function LineRow({
  line,
  currency,
  receiptId,
  editable,
}: {
  line: Line;
  currency: string;
  receiptId: string;
  editable: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
      <div className="min-w-0 flex-[1_1_14rem]">
        <p className="text-sm font-medium text-text">
          <span className="font-mono text-muted">{line.position}</span> {lineKindLabel(line.kind)}
        </p>
        {line.description && <p className="text-sm text-muted wrap-anywhere">{line.description}</p>}
      </div>
      <div className="flex flex-col items-end gap-0.5 text-end">
        {line.amount !== null ? (
          <MoneyText currency={currency} amount={line.amount} />
        ) : (
          <UnknownAmount why={t("orders.lineAmountUnknown")} />
        )}
        {line.snapshot && <SnapshotText snapshot={line.snapshot} />}
        {editable && (
          <ButtonLink
            to={`/orders/${receiptId}/lines/${line.id}`}
            variant="secondary"
            className="mt-1"
            aria-label={t("orders.correctLineLabel", { number: line.position })}
          >
            {t("orders.correctLine")}
          </ButtonLink>
        )}
      </div>
    </div>
  );
}
