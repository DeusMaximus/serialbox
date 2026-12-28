import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";

import { acquisitionKeys, acquisitions, itemKeys, items } from "../../api/client";
import type { Acquisition, Item, NewLine, Product, ReferenceCurrency } from "../../api/types";
import { ItemPicker } from "../../components/purchases/ItemPicker";
import { useAcquisition, useItems } from "../../components/purchases/data";
import { MoneyText, SnapshotText, StaleSnapshotNote, UnknownAmount } from "../../components/purchases/Money";
import { ShareItem } from "../../components/purchases/ShareItem";
import { lineKindLabel } from "../../components/purchases/text";
import { Card, Field, Input, Textarea } from "../../components/ui";
import {
  appendOutcome,
  itemsToRead,
  conversion,
  lineBody,
  lineEditDraft,
  snapshotElsewhere,
  snapshotShown,
  snapshotTyped,
  staleSnapshot,
  linesErrors,
  newLine,
  planLineEdit,
  shareState,
  takesFundedItem,
  uncertain,
  type DraftErrors,
  type LineDraft,
  type LineEditDraft,
} from "../../lib/acquisitions";
import { fieldLabel } from "../../lib/labels";
import { stored } from "../../lib/records";
import { serviceStrip } from "../../lib/serviceText";
import { useNavigateWhileShown, useOpenedAs } from "../records/data";
import { ErrorBanner, FormActions, RecordHeading } from "../records/shared";
import { at, errorText, itemMissing, missingShares, receiptRefusal, receiptSaved, statusOf, usePickers } from "./data";
import { LinesEditor } from "./LinesEditor";
import { ConversionNote } from "./new";

/* ----------------------------------------------------------------------------
 * Adding lines that were left off a recorded receipt (#278). */

export function AddLinesPage() {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: receipt, error } = useAcquisition(id);
  const { products, reference } = usePickers();
  const back = { to: `/orders/${id}`, label: t("orders.one") };
  const failed = error ?? products.error ?? reference.error;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={t("orders.addLinesTitle")} />
      {!receipt || !products.data || !reference.data ? (
        failed ? (
          <ErrorBanner message={receiptRefusal(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <AddLinesForm receipt={receipt} products={products.data} reference={reference.data} />
      )}
    </div>
  );
}

/** An append is not idempotent: each submission adds the lines again. So after
 *  a failure with no answer the receipt is read back first, and a retry is
 *  offered only when that shows the lines are not there (`docs/m1.md`). */
/** A write whose answer never came: being read back, read back without the
 *  lines yet, or read back changed by someone else. `sent` is what was sent,
 *  to read back against again. */
type Unsure = { state: "checking" | "absent" | "changed"; sent: NewLine[] };

function AddLinesForm({
  receipt: opened,
  products,
  reference,
}: {
  receipt: Acquisition;
  products: Product[];
  reference: ReferenceCurrency;
}) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const queryClient = useQueryClient();
  const receipt = useOpenedAs(opened);
  const [lines, setLines] = useState<LineDraft[]>(() => [newLine()]);
  const [submitted, setSubmitted] = useState(false);
  const [serverErrors, setServerErrors] = useState<DraftErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [unsure, setUnsure] = useState<Unsure | null>(null);
  const [pending, setPending] = useState(false);
  const to = conversion(reference, receipt.currency);
  const checks = linesErrors(lines, to, "add_lines");
  // At most one untracked line on the whole receipt, counting what it has.
  if (receipt.lines.some((line) => line.kind === "untracked")) {
    lines.forEach((line, index) => {
      if (line.kind === "untracked") checks[`add_lines.${index}.kind`] = "untrackedTwice";
    });
  }
  const errors = submitted ? { ...serverErrors, ...checks } : serverErrors;

  /** Reads the receipt back after a write with no answer. Lines that aren't
   *  there yet may still arrive: a request the gateway gave up on can still
   *  be waiting for the write gate, which a read doesn't take. So "absent" is
   *  never "not added": it is read again on request, and this form never
   *  sends the lines a second time. An append has no key the server could
   *  recognise a copy by, so a second send while the first is still on its
   *  way adds them twice. */
  const readBack = async (sent: NewLine[]) => {
    setUnsure({ state: "checking", sent });
    try {
      const now = await queryClient.fetchQuery({
        queryKey: acquisitionKeys.one(receipt.id),
        queryFn: () => acquisitions.get(receipt.id),
        staleTime: 0,
      });
      // A new item is proved by reading it: its attributes are not on the receipt.
      const read = new Map<string, Item>();
      for (const id of itemsToRead(receipt, now, sent)) {
        try {
          read.set(id, await queryClient.fetchQuery({ queryKey: itemKeys.one(id), queryFn: () => items.get(id), staleTime: 0 }));
        } catch {
          // Unread is unproved: the outcome below can't be `saved`.
        }
      }
      const outcome = appendOutcome(receipt, now, sent, read);
      if (outcome === "saved") {
        await receiptSaved(queryClient, now);
        navigate(`/orders/${now.id}`);
        return;
      }
      setUnsure({ state: outcome, sent });
    } catch {
      // Still no answer: nothing is known, so nothing is offered again.
      setUnsure({ state: "changed", sent });
    }
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    // Once a send has gone unanswered, this form sends nothing more.
    if (pending || unsure) return;
    setSubmitted(true);
    setFailure(null);
    if (Object.keys(checks).length > 0) return;
    const sent = lines.map((line) => lineBody(line, to));
    setPending(true);
    try {
      const saved = await acquisitions.update(receipt.id, { add_lines: sent });
      await receiptSaved(queryClient, saved);
      navigate(`/orders/${saved.id}`);
    } catch (err) {
      if (uncertain(err, statusOf(err))) {
        await readBack(sent);
      } else if (itemMissing(err)) {
        const shares = lines.flatMap((line, index) =>
          line.shares.map((share, at_) => ({ path: `add_lines.${index}.shares.${at_}.reference`, share })),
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

  return (
    <form onSubmit={(event) => void onSubmit(event)} className="space-y-5" noValidate>
      <Card title={t("orders.addLinesTitle")} description={t("orders.addLinesHint", { count: receipt.lines.length })}>
        <div className="space-y-3">
          <ConversionNote to={to} currency={receipt.currency} />
          <LinesEditor
            lines={lines}
            onChange={(next) => {
              setLines(next);
              setServerErrors({});
            }}
            errors={errors}
            prefix="add_lines"
            currency={receipt.currency}
            to={to}
            products={products}
          />
        </div>
      </Card>
      {unsure && (
        <div role="alert" className="rounded-sm border border-warning px-3 py-2 text-sm text-text">
          {t(`orders.uncertainAppend.${unsure.state}`)}{" "}
          {unsure.state !== "checking" && (
            <span className="inline-flex flex-wrap gap-3">
              {unsure.state === "absent" && (
                <button
                  type="button"
                  className="text-accent hover:underline"
                  onClick={() => void readBack(unsure.sent)}
                >
                  {t("orders.checkAgain")}
                </button>
              )}
              <Link to={`/orders/${receipt.id}`} className="text-accent hover:underline">
                {t("orders.openReceipt")}
              </Link>
            </span>
          )}
        </div>
      )}
      <ErrorBanner message={failure} />
      {submitted && Object.keys(checks).length > 0 && <ErrorBanner message={t("orders.fixBelow")} />}
      {unsure === null && (
        <FormActions pending={pending} cancelTo={`/orders/${receipt.id}`} saveLabel={t("orders.addLines")} />
      )}
    </form>
  );
}

/* ----------------------------------------------------------------------------
 * Correcting one line: its description, amount and conversion, and each
 * share's figure and item (#261, #278). */

export function LineEditPage() {
  const { t } = useTranslation();
  const { id = "", lineId = "" } = useParams();
  const { data: receipt, error } = useAcquisition(id);
  const { reference } = usePickers();
  const back = { to: `/orders/${id}`, label: t("orders.one") };
  const line = receipt?.lines.find((row) => row.id === lineId);
  const failed = error ?? reference.error;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={line ? t("orders.correctLineTitle", { number: line.position }) : t("orders.one")} />
      {!receipt || !reference.data ? (
        failed ? (
          <ErrorBanner message={receiptRefusal(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : !line ? (
        <ErrorBanner message={t("orders.lineMissing")} />
      ) : (
        <LineForm receipt={receipt} lineId={line.id} reference={reference.data} />
      )}
    </div>
  );
}

function LineForm({
  receipt: opened,
  lineId,
  reference,
}: {
  receipt: Acquisition;
  lineId: string;
  reference: ReferenceCurrency;
}) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const queryClient = useQueryClient();
  const receipt = useOpenedAs(opened);
  const line = receipt.lines.find((row) => row.id === lineId) as Acquisition["lines"][number];
  const itemQueries = useItems(line.shares.map((share) => share.item_id));
  const [draft, setDraft] = useState<LineEditDraft>(() => lineEditDraft(line));
  const [changed, setChanged] = useState<ReadonlySet<string>>(new Set());
  const [reason, setReason] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [serverErrors, setServerErrors] = useState<DraftErrors>({});
  const [pending, setPending] = useState(false);
  const to = conversion(reference, receipt.currency);
  const plan = planLineEdit(line, draft, changed, to);
  const elsewhere = snapshotElsewhere(line, to);
  const swaps: DraftErrors = {};
  draft.shares.forEach((entry, index) => {
    if (entry.resolved && entry.resolved.id !== line.shares[index].item_id) {
      if (takesFundedItem(receipt, entry.id, entry.resolved.id)) swaps[`shares.${index}.reference`] = "itemTwice";
    }
  });
  const errors = { ...serverErrors, ...(submitted ? { ...plan.errors, ...swaps } : swaps) };
  const reasonMissing = plan.corrections.length > 0 && serviceStrip(reason) === "";
  const mark = (field: string) => setChanged((fields) => (fields.has(field) ? fields : new Set(fields).add(field)));
  const setShare = (index: number, next: Partial<LineEditDraft["shares"][number]>) => {
    setDraft((current) => ({
      ...current,
      shares: current.shares.map((share, i) => (i === index ? { ...share, ...next } : share)),
    }));
    setServerErrors({});
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    setSubmitted(true);
    setFailure(null);
    if (Object.keys(plan.errors).length > 0 || Object.keys(swaps).length > 0 || reasonMissing) return;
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
      if (itemMissing(err)) {
        setServerErrors(
          await missingShares(
            draft.shares.map((share, index) => ({
              path: `shares.${index}.reference`,
              share: { mode: "existing", resolved: share.resolved },
            })),
          ),
        );
      }
      setFailure(receiptRefusal(err));
    } finally {
      setPending(false);
    }
  };

  const sole = line.shares.length === 1;
  const fields = plan.corrections.map(fieldLabel).join(t("common.listSeparator"));
  return (
    <Card title={lineKindLabel(line.kind)} description={t("orders.correctLineHint")}>
      <form onSubmit={(event) => void onSubmit(event)} className="space-y-4" noValidate>
        <Field label={t("fieldName.description")}>
          <Input
            value={draft.description}
            autoComplete="off"
            onChange={(event) => {
              mark("description");
              setDraft({ ...draft, description: event.target.value });
            }}
          />
        </Field>
        <div className="flex flex-wrap items-start gap-3">
          <Field
            label={t("orders.amountIn", { currency: receipt.currency })}
            hint={line.kind === "item" || line.kind === "coverage" ? t("orders.amountUnknownHint") : undefined}
            error={errorText(errors.amount)}
            className="flex-[1_1_12rem] sm:max-w-64"
          >
            <Input
              value={draft.amount}
              inputMode="decimal"
              autoComplete="off"
              className="font-mono"
              onChange={(event) => {
                mark("amount");
                // A changed amount clears the old conversion, which was of the old
                // amount: the field empties until one is entered again.
                setDraft({ ...draft, amount: event.target.value });
              }}
            />
          </Field>
          {to.offered && (
            <Field
              label={t("orders.snapshotIn", { currency: to.currency })}
              hint={plan.snapshotCleared ? t("orders.snapshotCleared") : t("orders.snapshotHint")}
              error={errorText(errors.snapshot)}
              className="flex-[1_1_12rem] sm:max-w-64"
            >
              <Input
                value={
                  snapshotTyped(draft, changed, to) ? draft.snapshot : plan.snapshotCleared ? "" : snapshotShown(line, to)
                }
                inputMode="decimal"
                autoComplete="off"
                className="font-mono"
                onChange={(event) => {
                  mark("snapshot");
                  setDraft({ ...draft, snapshot: event.target.value, snapshotIn: to.currency });
                }}
              />
            </Field>
          )}
        </div>
        <StaleSnapshotNote
          stale={changed.has("snapshot") && !snapshotTyped(draft, changed, to) ? staleSnapshot(draft, to) : null}
          to={to}
        />
        {elsewhere && (
          <p className="text-xs text-muted">
            <SnapshotText snapshot={elsewhere} />{" "}
            {to.offered
              ? t("orders.snapshotElsewhere", { currency: elsewhere.currency, reference: to.currency })
              : t("orders.snapshotKept", { currency: elsewhere.currency })}
          </p>
        )}
        <ConversionNote to={to} currency={receipt.currency} />
        {line.shares.length > 0 && (
          <fieldset className="space-y-3">
            <legend className="mb-1 text-xs font-medium text-muted">{t("orders.itemsOnLine")}</legend>
            {line.shares.map((share, index) => {
              const state = shareState(line, share);
              const entry = draft.shares[index];
              return (
                <div key={share.id} className="space-y-3 rounded-sm border border-rule bg-surface-alt px-3 py-2.5" data-testid="share">
                  <div className="flex flex-wrap items-start justify-between gap-2 text-sm">
                    <ShareItem query={itemQueries[index]} />
                    {state.known ? (
                      <MoneyText currency={receipt.currency} amount={state.amount} />
                    ) : (
                      <UnknownAmount why={t(`orders.shareWhy.${state.why}`)} />
                    )}
                  </div>
                  {sole ? (
                    <p className="text-xs text-muted">{t("orders.soleShare")}</p>
                  ) : (
                    <Field
                      label={t("orders.shareIn", { currency: receipt.currency })}
                      hint={t("orders.shareHint")}
                      error={at(errors, `shares.${index}.allocated`)}
                      className="sm:max-w-64"
                    >
                      <Input
                        value={entry.allocated}
                        inputMode="decimal"
                        autoComplete="off"
                        className="font-mono"
                        onChange={(event) => {
                          mark(`shares.${index}.allocated`);
                          setShare(index, { allocated: event.target.value });
                        }}
                      />
                    </Field>
                  )}
                  <ItemPicker
                    label={t("orders.otherItem")}
                    value={entry.reference}
                    current={share.item_id}
                    resolved={entry.resolved}
                    onChange={(change) => setShare(index, change)}
                    error={at(errors, `shares.${index}.reference`)}
                  />
                </div>
              );
            })}
            <p className="text-xs text-muted">{t("orders.noSwap")}</p>
          </fieldset>
        )}
        {line.shares.length === 0 && line.amount === null && <UnknownAmount why={t("orders.lineAmountUnknown")} />}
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
