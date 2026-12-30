import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { acquisitions } from "../../api/client";
import {
  ACQUISITION_CONDITIONS,
  RECORDABLE_KINDS,
  SELLER_TYPES,
  type Party,
  type Product,
  type ReferenceCurrency,
} from "../../api/types";
import { conditionLabel, kindLabel, sellerTypeLabel } from "../../components/purchases/text";
import { Button, Card, Field, Input, Select, Textarea } from "../../components/ui";
import {
  conversion,
  newReceipt,
  receiptBody,
  receiptErrors,
  uncertain,
  type Conversion,
  type DraftErrors,
  type ReceiptDraft,
  startingCurrency,
} from "../../lib/acquisitions";
import { useNavigateWhileShown } from "../records/data";
import { ErrorBanner, RecordHeading } from "../records/shared";
import { at, itemMissing, missingShares, receiptRefusal, receiptSaved, statusOf, usePickers } from "./data";
import { DayFields, LinesEditor } from "./LinesEditor";

/** Why a line offers no conversion: said once, above the lines. A conversion
 *  is never guessed into a currency nobody chose. */
export function ConversionNote({ to, currency }: { to: Conversion; currency: string }) {
  const { t } = useTranslation();
  if (to.offered) return <p className="text-xs text-muted">{t("orders.conversion.offered", { currency: to.currency })}</p>;
  if (to.why === "same") return <p className="text-xs text-muted">{t("orders.conversion.same", { currency: currency.trim().toUpperCase() })}</p>;
  if (to.why === "noCurrency") return null;
  return <p className="text-xs text-muted">{t(`orders.conversion.${to.why}`)}</p>;
}

export function NewOrderPage() {
  const { t } = useTranslation();
  const { parties, products, reference } = usePickers();
  const back = { to: "/orders", label: t("orders.title") };
  const failed = parties.error ?? products.error ?? reference.error;
  const ready = parties.data && products.data && reference.data;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={t("orders.add")} />
      {!ready ? (
        failed ? (
          <ErrorBanner message={receiptRefusal(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <ReceiptForm parties={parties.data} products={products.data} reference={reference.data} />
      )}
    </div>
  );
}

function ReceiptForm({
  parties,
  products,
  reference,
}: {
  parties: Party[];
  products: Product[];
  reference: ReferenceCurrency;
}) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const queryClient = useQueryClient();
  // Taken once, as the form opens: a reference currency that changes while the
  // form is open never overwrites what the field holds.
  const [draft, setDraft] = useState<ReceiptDraft>(() => newReceipt(startingCurrency(reference)));
  const [submitted, setSubmitted] = useState(false);
  const [serverErrors, setServerErrors] = useState<DraftErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [unsure, setUnsure] = useState(false);
  const [pending, setPending] = useState(false);
  const to = conversion(reference, draft.currency);
  const checks = receiptErrors(draft, reference);
  const errors = submitted ? { ...serverErrors, ...checks } : serverErrors;
  const update = (next: Partial<ReceiptDraft>) => {
    setDraft((current) => ({ ...current, ...next }));
    setServerErrors({});
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    // After a POST whose answer never came, nothing on this page sends another:
    // a receipt has no key the server could recognise a second copy by.
    if (pending || unsure) return;
    setSubmitted(true);
    setFailure(null);
    if (Object.keys(checks).length > 0) return;
    setPending(true);
    try {
      const saved = await acquisitions.create(receiptBody(draft, reference));
      await receiptSaved(queryClient, saved);
      navigate(`/orders/${saved.id}`);
    } catch (err) {
      if (uncertain(err, statusOf(err))) {
        // A receipt has no key to recognise it by: say so, and leave the
        // person to look before they record it a second time.
        setUnsure(true);
      } else if (itemMissing(err)) {
        const shares = draft.lines.flatMap((line, index) =>
          line.shares.map((share, at_) => ({ path: `lines.${index}.shares.${at_}.reference`, share })),
        );
        setServerErrors(await missingShares(shares));
        setFailure(receiptRefusal(err));
      } else {
        setFailure(receiptRefusal(err));
      }
    } finally {
      setPending(false);
    }
  };

  const sellers = parties;
  return (
    <form onSubmit={(event) => void onSubmit(event)} className="space-y-5" noValidate>
      <Card title={t("records.details")}>
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <Field label={t("fieldName.kind")} className="flex-[1_1_10rem] sm:max-w-56">
              <Select value={draft.kind} onChange={(event) => update({ kind: event.target.value })}>
                {RECORDABLE_KINDS.map((kind) => (
                  <option key={kind} value={kind}>
                    {kindLabel(kind)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              label={t("fieldName.currency")}
              required
              hint={t("orders.currencyHint")}
              error={at(errors, "currency")}
              className="flex-[1_1_10rem] sm:max-w-56"
            >
              <Input
                value={draft.currency}
                autoComplete="off"
                spellCheck={false}
                maxLength={3}
                className="font-mono uppercase"
                onChange={(event) => update({ currency: event.target.value })}
              />
            </Field>
          </div>
          <DayFields
            legend={t("fieldName.acquired_on")}
            hint={t("orders.dateHint")}
            value={draft.date}
            onChange={(date) => update({ date })}
            errors={{ on: at(errors, "date.on"), from: at(errors, "date.from"), to: at(errors, "date.to") }}
          />
          <div className="flex flex-wrap gap-3">
            <PartyField
              label={t("fieldName.seller_party_id")}
              value={draft.sellerId}
              parties={sellers}
              onChange={(sellerId) => update({ sellerId })}
            />
            <PartyField
              label={t("fieldName.marketplace_party_id")}
              value={draft.marketplaceId}
              parties={sellers}
              onChange={(marketplaceId) => update({ marketplaceId })}
            />
          </div>
          <p className="text-xs text-muted">
            {t("orders.sellersAreSuppliers")}{" "}
            <Link to="/suppliers" className="text-accent hover:underline">
              {t("nav.suppliers")}
            </Link>
          </p>
          <div className="flex flex-wrap gap-3">
            <Field label={t("fieldName.seller_type")} className="flex-[1_1_10rem] sm:max-w-56">
              <Select value={draft.sellerType} onChange={(event) => update({ sellerType: event.target.value })}>
                {SELLER_TYPES.map((value) => (
                  <option key={value} value={value}>
                    {sellerTypeLabel(value)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("fieldName.condition")} className="flex-[1_1_10rem] sm:max-w-56">
              <Select value={draft.condition} onChange={(event) => update({ condition: event.target.value })}>
                {ACQUISITION_CONDITIONS.map((value) => (
                  <option key={value} value={value}>
                    {conditionLabel(value)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("fieldName.order_reference")} className="flex-[1_1_12rem]">
              <Input
                value={draft.orderReference}
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
                onChange={(event) => update({ orderReference: event.target.value })}
              />
            </Field>
          </div>
          <Field label={t("fieldName.notes")}>
            <Textarea value={draft.notes} onChange={(event) => update({ notes: event.target.value })} />
          </Field>
        </div>
      </Card>
      <Card title={t("orders.linesTitle")} description={t("orders.linesHint")}>
        <div className="space-y-3">
          <ConversionNote to={to} currency={draft.currency} />
          <LinesEditor
            lines={draft.lines}
            onChange={(lines) => update({ lines })}
            errors={errors}
            prefix="lines"
            currency={draft.currency}
            to={to}
            products={products}
          />
        </div>
      </Card>
      {unsure && (
        <div role="alert" className="rounded-sm border border-warning px-3 py-2 text-sm text-text">
          {t("orders.uncertainCreate")}{" "}
          {/* In a new tab, so this form and its draft stay where they are. */}
          <Link to="/orders" target="_blank" rel="noopener" className="text-accent hover:underline">
            {t("orders.openOrdersNewTab")}
          </Link>
        </div>
      )}
      <ErrorBanner message={failure} />
      {submitted && Object.keys(checks).length > 0 && <ErrorBanner message={t("orders.fixBelow")} />}
      <div className="flex flex-wrap gap-2">
        {!unsure && (
          <Button type="submit" pending={pending}>
            {pending ? t("records.saving") : t("orders.record")}
          </Button>
        )}
        <Link
          to="/orders"
          className="inline-flex items-center rounded-sm px-3 py-1.5 text-sm font-medium text-muted hover:bg-chip hover:text-text"
        >
          {t("records.cancel")}
        </Link>
      </div>
    </form>
  );
}

export function PartyField({
  label,
  value,
  parties,
  onChange,
  keep,
}: {
  label: string;
  value: string;
  parties: Party[];
  onChange: (value: string) => void;
  /** A party already recorded, shown even if it is now archived. */
  keep?: Party;
}) {
  const { t } = useTranslation();
  const choices = keep && !parties.some((party) => party.id === keep.id) ? [keep, ...parties] : parties;
  return (
    <Field label={label} className="flex-[1_1_14rem]">
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{t("records.notRecorded")}</option>
        {choices.map((party) => (
          <option key={party.id} value={party.id}>
            {party.name}
          </option>
        ))}
      </Select>
    </Field>
  );
}
