import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";

import { acquisitions } from "../../api/client";
import {
  ACQUISITION_CONDITIONS,
  RECORDABLE_KINDS,
  SELLER_TYPES,
  type Acquisition,
  type Party,
} from "../../api/types";
import { useAcquisition } from "../../components/purchases/data";
import { conditionLabel, kindLabel, sellerTypeLabel } from "../../components/purchases/text";
import { Card, Field, Input, Select, Textarea } from "../../components/ui";
import {
  acquiredOn,
  dayChoice,
  dayDraft,
  dayErrors,
  planHeaderEdit,
  type DayDraft,
} from "../../lib/acquisitions";
import { fieldLabel } from "../../lib/labels";
import { stored } from "../../lib/records";
import { serviceStrip } from "../../lib/serviceText";
import { useNavigateWhileShown, useOpenedAs } from "../records/data";
import { ErrorBanner, FormActions, RecordHeading } from "../records/shared";
import { errorText, receiptRefusal, receiptSaved, usePartyNames } from "./data";
import { DayFields } from "./LinesEditor";
import { PartyField } from "./new";

/** Editing a receipt's details: its kind, seller, marketplace, seller type,
 *  condition, order reference, notes and date. Only what the person changed is
 *  sent. Filling in what was not recorded asks for nothing; changing or
 *  clearing what was recorded is a correction, which names the facts it
 *  corrects and asks why (rule 4). The currency is not here: correcting it
 *  re-enters every amount on the receipt, which this screen does not do. */
export function OrderEditPage() {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: receipt, error } = useAcquisition(id);
  const parties = usePartyNames();
  const back = { to: `/orders/${id}`, label: t("orders.one") };
  const failed = error ?? parties.error;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={t("orders.editTitle")} />
      {!receipt || !parties.data ? (
        failed ? (
          <ErrorBanner message={receiptRefusal(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <HeaderForm receipt={receipt} parties={parties.data} />
      )}
    </div>
  );
}

interface Values {
  kind: string;
  seller_party_id: string;
  marketplace_party_id: string;
  seller_type: string;
  condition: string;
  order_reference: string;
  notes: string;
}

function HeaderForm({ receipt: opened, parties }: { receipt: Acquisition; parties: Party[] }) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const queryClient = useQueryClient();
  // The receipt as the form opened it: a refetch while it is open must not
  // make an untouched field look changed.
  const receipt = useOpenedAs(opened);
  const [values, setValues] = useState<Values>({
    kind: receipt.kind,
    seller_party_id: receipt.seller_party_id ?? "",
    marketplace_party_id: receipt.marketplace_party_id ?? "",
    seller_type: receipt.seller_type,
    condition: receipt.condition,
    order_reference: receipt.order_reference ?? "",
    notes: receipt.notes ?? "",
  });
  const [date, setDate] = useState<DayDraft>(() => dayDraft(acquiredOn(receipt)));
  const [changed, setChanged] = useState<ReadonlySet<string>>(new Set());
  const [reason, setReason] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const set = (field: keyof Values | "date", value?: string) => {
    setChanged((fields) => (fields.has(field) ? fields : new Set(fields).add(field)));
    if (field !== "date") setValues((current) => ({ ...current, [field]: value ?? "" }));
  };
  const plan = planHeaderEdit(
    receipt,
    {
      kind: values.kind,
      seller_party_id: values.seller_party_id || null,
      marketplace_party_id: values.marketplace_party_id || null,
      seller_type: values.seller_type,
      condition: values.condition,
      order_reference: stored(values.order_reference),
      notes: stored(values.notes),
    },
    changed,
    { changed: changed.has("date"), choice: dayChoice(date) },
  );
  const dates = submitted ? dayErrors(date) : {};
  const reasonMissing = plan.corrections.length > 0 && serviceStrip(reason) === "";
  const keep = (id: string | null) => parties.find((party) => party.id === id);
  const current = parties.filter((party) => !party.archived_at);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    setSubmitted(true);
    setFailure(null);
    if (Object.keys(dayErrors(date)).length > 0 || reasonMissing) return;
    if (Object.keys(plan.body).length === 0) {
      navigate(`/orders/${receipt.id}`);
      return;
    }
    setPending(true);
    try {
      const body = plan.corrections.length ? { ...plan.body, reason: stored(reason) ?? "" } : plan.body;
      const saved = await acquisitions.update(receipt.id, body);
      await receiptSaved(queryClient, saved);
      navigate(`/orders/${saved.id}`);
    } catch (err) {
      setFailure(receiptRefusal(err));
    } finally {
      setPending(false);
    }
  };

  const fields = plan.corrections.map(fieldLabel).join(t("common.listSeparator"));
  return (
    <Card title={t("records.details")}>
      <form onSubmit={(event) => void onSubmit(event)} className="space-y-4" noValidate>
        <div className="flex flex-wrap gap-3">
          <Field label={t("fieldName.kind")} className="flex-[1_1_10rem] sm:max-w-56">
            <Select value={values.kind} onChange={(event) => set("kind", event.target.value)}>
              {RECORDABLE_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {kindLabel(kind)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fieldName.currency")} hint={t("orders.currencyFixed")} className="flex-[1_1_10rem] sm:max-w-56">
            <Input value={receipt.currency} readOnly className="font-mono" />
          </Field>
        </div>
        <DayFields
          legend={t("fieldName.acquired_on")}
          hint={t("orders.dateHint")}
          value={date}
          onChange={(next) => {
            set("date");
            setDate(next);
          }}
          errors={{ on: errorText(dates.on), from: errorText(dates.from), to: errorText(dates.to) }}
        />
        <div className="flex flex-wrap gap-3">
          <PartyField
            label={t("fieldName.seller_party_id")}
            value={values.seller_party_id}
            parties={current}
            keep={keep(receipt.seller_party_id)}
            onChange={(value) => set("seller_party_id", value)}
          />
          <PartyField
            label={t("fieldName.marketplace_party_id")}
            value={values.marketplace_party_id}
            parties={current}
            keep={keep(receipt.marketplace_party_id)}
            onChange={(value) => set("marketplace_party_id", value)}
          />
        </div>
        <div className="flex flex-wrap gap-3">
          <Field label={t("fieldName.seller_type")} className="flex-[1_1_10rem] sm:max-w-56">
            <Select value={values.seller_type} onChange={(event) => set("seller_type", event.target.value)}>
              {SELLER_TYPES.map((value) => (
                <option key={value} value={value}>
                  {sellerTypeLabel(value)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fieldName.condition")} className="flex-[1_1_10rem] sm:max-w-56">
            <Select value={values.condition} onChange={(event) => set("condition", event.target.value)}>
              {ACQUISITION_CONDITIONS.map((value) => (
                <option key={value} value={value}>
                  {conditionLabel(value)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fieldName.order_reference")} className="flex-[1_1_12rem]">
            <Input
              value={values.order_reference}
              autoComplete="off"
              spellCheck={false}
              className="font-mono"
              onChange={(event) => set("order_reference", event.target.value)}
            />
          </Field>
        </div>
        <Field label={t("fieldName.notes")}>
          <Textarea value={values.notes} onChange={(event) => set("notes", event.target.value)} />
        </Field>
        {plan.corrections.length > 0 && (
          <Field
            label={t("records.reasonLabel")}
            required
            hint={t("records.reasonHint", { fields })}
            error={submitted && reasonMissing ? t("records.refusal.reasonRequired") : undefined}
          >
            <Textarea rows={2} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
        )}
        <ErrorBanner message={failure} />
        <FormActions pending={pending} cancelTo={`/orders/${receipt.id}`} saveLabel={t("records.saveChanges")} />
      </form>
    </Card>
  );
}
