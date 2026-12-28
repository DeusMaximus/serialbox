import { Plus, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import { ARRIVAL_STAGES, ITEM_FORMS, LINE_KINDS, type LineKind, type Product } from "../../api/types";
import { ItemPicker } from "../../components/purchases/ItemPicker";
import { StaleSnapshotNote } from "../../components/purchases/Money";
import { formLabel, lineKindLabel, stageLabel } from "../../components/purchases/text";
import { Button, Field, Input, Select } from "../../components/ui";
import {
  liveSnapshot,
  newLine,
  newShare,
  soleShare,
  staleSnapshot,
  type Conversion,
  type DayDraft,
  type DraftErrors,
  type LineDraft,
  type ShareDraft,
} from "../../lib/acquisitions";
import { at } from "./data";

/** A receipt's lines as they are entered, for a new order and for lines added
 *  to a recorded one. Everything is held in the draft until the one request
 *  that records it: removing a row here removes it from the draft, never a
 *  line or a share that was recorded (that is not in M1a). */
export function LinesEditor({
  lines,
  onChange,
  errors,
  prefix,
  currency,
  to,
  products,
}: {
  lines: LineDraft[];
  onChange: (lines: LineDraft[]) => void;
  errors: DraftErrors;
  /** The path errors are keyed under (`lines`). */
  prefix: string;
  /** The receipt's currency, as typed: every amount here is in it. */
  currency: string;
  to: Conversion;
  products: Product[];
}) {
  const { t } = useTranslation();
  const set = (index: number, line: LineDraft) => onChange(lines.map((row, i) => (i === index ? line : row)));
  return (
    <div className="space-y-3">
      {errors[prefix] && <p className="text-xs text-danger">{at(errors, prefix)}</p>}
      <ol className="space-y-3">
        {lines.map((line, index) => (
          <li key={line.key}>
            <LineFields
              line={line}
              number={index + 1}
              path={`${prefix}.${index}`}
              errors={errors}
              currency={currency}
              to={to}
              products={products}
              onChange={(next) => set(index, next)}
              onRemove={lines.length > 1 ? () => onChange(lines.filter((_, i) => i !== index)) : undefined}
            />
          </li>
        ))}
      </ol>
      <Button type="button" variant="secondary" onClick={() => onChange([...lines, newLine()])}>
        <Plus aria-hidden className="size-4" />
        {t("orders.addLine")}
      </Button>
    </div>
  );
}

function LineFields({
  line,
  number,
  path,
  errors,
  currency,
  to,
  products,
  onChange,
  onRemove,
}: {
  line: LineDraft;
  number: number;
  path: string;
  errors: DraftErrors;
  currency: string;
  to: Conversion;
  products: Product[];
  onChange: (line: LineDraft) => void;
  onRemove?: () => void;
}) {
  const { t } = useTranslation();
  const code = currency.trim().toUpperCase() || t("orders.theReceiptsCurrency");
  const setShare = (index: number, share: ShareDraft) =>
    onChange({ ...line, shares: line.shares.map((row, i) => (i === index ? share : row)) });
  const optionalAmount = line.kind === "item" || line.kind === "coverage";
  return (
    <fieldset className="space-y-3 rounded-md border border-border px-3.5 py-3" data-testid="line">
      <legend className="px-1 text-sm font-semibold text-text">{t("orders.lineNumber", { number })}</legend>
      <div className="flex flex-wrap items-start gap-3">
        <Field label={t("orders.lineKind")} error={at(errors, `${path}.kind`)} className="flex-[1_1_10rem] sm:max-w-48">
          <Select
            value={line.kind}
            onChange={(event) => {
              const kind = event.target.value as LineKind;
              onChange({ ...line, kind, shares: kind === "item" ? (line.shares.length ? line.shares : [newShare()]) : [] });
            }}
          >
            {LINE_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {lineKindLabel(kind)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("fieldName.description")} className="flex-[2_1_14rem]">
          <Input
            value={line.description}
            autoComplete="off"
            onChange={(event) => onChange({ ...line, description: event.target.value })}
          />
        </Field>
        {onRemove && (
          <Button type="button" variant="secondary" onClick={onRemove} className="self-end">
            <X aria-hidden className="size-4" />
            {t("orders.removeLine")}
          </Button>
        )}
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <Field
          label={t("orders.amountIn", { currency: code })}
          required={!optionalAmount}
          hint={optionalAmount ? t("orders.amountUnknownHint") : t(`orders.amountHint.${line.kind as "shipping" | "discount" | "untracked"}`)}
          error={at(errors, `${path}.amount`)}
          className="flex-[1_1_12rem] sm:max-w-64"
        >
          <Input
            value={line.amount}
            inputMode="decimal"
            autoComplete="off"
            className="font-mono"
            onChange={(event) => onChange({ ...line, amount: event.target.value })}
          />
        </Field>
        {to.offered && (
          <Field
            label={t("orders.snapshotIn", { currency: to.currency })}
            hint={t("orders.snapshotHint")}
            error={at(errors, `${path}.snapshot`)}
            className="flex-[1_1_12rem] sm:max-w-64"
          >
            <Input
              value={liveSnapshot(line, to)}
              inputMode="decimal"
              autoComplete="off"
              className="font-mono"
              onChange={(event) => onChange({ ...line, snapshot: event.target.value, snapshotIn: to.currency })}
            />
          </Field>
        )}
      </div>
      <StaleSnapshotNote stale={staleSnapshot(line, to)} to={to} />
      {line.kind === "item" && (
        <div className="space-y-2">
          <p className="text-xs font-medium text-muted">{t("orders.itemsOnLine")}</p>
          {at(errors, `${path}.shares`) && <p className="text-xs text-danger">{at(errors, `${path}.shares`)}</p>}
          <ul className="space-y-2">
            {line.shares.map((share, index) => (
              <li key={share.key}>
                <ShareFields
                  share={share}
                  path={`${path}.shares.${index}`}
                  errors={errors}
                  code={code}
                  sole={soleShare(line)}
                  products={products}
                  onChange={(next) => setShare(index, next)}
                  onRemove={
                    line.shares.length > 1
                      ? () => onChange({ ...line, shares: line.shares.filter((_, i) => i !== index) })
                      : undefined
                  }
                />
              </li>
            ))}
          </ul>
          <Button
            type="button"
            variant="secondary"
            onClick={() => onChange({ ...line, shares: [...line.shares, newShare()] })}
          >
            <Plus aria-hidden className="size-4" />
            {t("orders.addItem")}
          </Button>
        </div>
      )}
    </fieldset>
  );
}

function ShareFields({
  share,
  path,
  errors,
  code,
  sole,
  products,
  onChange,
  onRemove,
}: {
  share: ShareDraft;
  path: string;
  errors: DraftErrors;
  code: string;
  sole: boolean;
  products: Product[];
  onChange: (share: ShareDraft) => void;
  onRemove?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3 rounded-sm border border-rule bg-surface-alt px-3 py-2.5" data-testid="share">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="radiogroup" aria-label={t("orders.itemSource")} className="flex flex-wrap gap-x-4 gap-y-1">
          {(["new", "existing"] as const).map((mode) => (
            <label key={mode} className="flex items-center gap-2 text-sm text-text">
              <input
                type="radio"
                className="size-4"
                checked={share.mode === mode}
                onChange={() => onChange({ ...share, mode })}
              />
              {t(`orders.itemMode.${mode}`)}
            </label>
          ))}
        </div>
        {onRemove && (
          <Button type="button" variant="secondary" onClick={onRemove}>
            <X aria-hidden className="size-4" />
            {t("orders.removeItem")}
          </Button>
        )}
      </div>
      {share.mode === "new" ? (
        <div className="flex flex-wrap gap-3">
          <Field
            label={t("fieldName.name")}
            hint={t("orders.newItemNameHint")}
            error={at(errors, `${path}.name`)}
            className="flex-[2_1_14rem]"
          >
            <Input value={share.name} autoComplete="off" onChange={(event) => onChange({ ...share, name: event.target.value })} />
          </Field>
          <Field label={t("fieldName.form")} className="flex-[1_1_10rem]">
            <Select value={share.form} onChange={(event) => onChange({ ...share, form: event.target.value as ShareDraft["form"] })}>
              {/* An assembly is never paid for: its cost is its parts (S10). */}
              {ITEM_FORMS.filter((form) => form !== "assembly").map((form) => (
                <option key={form} value={form}>
                  {formLabel(form)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fieldName.stage")} className="flex-[1_1_10rem]">
            <Select value={share.stage} onChange={(event) => onChange({ ...share, stage: event.target.value })}>
              {ARRIVAL_STAGES.map((stage) => (
                <option key={stage} value={stage}>
                  {stageLabel(stage)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("fieldName.serial")} className="flex-[1_1_12rem]">
            <Input
              value={share.serial}
              autoComplete="off"
              spellCheck={false}
              className="font-mono"
              onChange={(event) => onChange({ ...share, serial: event.target.value })}
            />
          </Field>
          <Field label={t("fieldName.product_id")} className="flex-[1_1_14rem]">
            <Select value={share.productId} onChange={(event) => onChange({ ...share, productId: event.target.value })}>
              <option value="">{t("records.notRecorded")}</option>
              {products.map((product) => (
                <option key={product.id} value={product.id}>
                  {product.name}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      ) : (
        <ItemPicker
          value={share.reference}
          resolved={share.resolved}
          onChange={(change) => onChange({ ...share, ...change })}
          error={at(errors, `${path}.reference`)}
        />
      )}
      {sole ? (
        <p className="text-xs text-muted">{t("orders.soleShare")}</p>
      ) : (
        <Field
          label={t("orders.shareIn", { currency: code })}
          hint={t("orders.shareHint")}
          error={at(errors, `${path}.allocated`)}
          className="sm:max-w-64"
        >
          <Input
            value={share.allocated}
            inputMode="decimal"
            autoComplete="off"
            className="font-mono"
            onChange={(event) => onChange({ ...share, allocated: event.target.value })}
          />
        </Field>
      )}
    </div>
  );
}

/** A dated fact's three choices: not recorded, a day, some time between two
 *  days (rule 5). */
export function DayFields({
  legend,
  hint,
  value,
  onChange,
  errors,
}: {
  legend: string;
  hint?: string;
  value: DayDraft;
  onChange: (value: DayDraft) => void;
  errors: Partial<Record<"on" | "from" | "to", string>>;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 text-xs font-medium text-muted">{legend}</legend>
      {hint && <p className="text-xs text-muted">{hint}</p>}
      {(["unknown", "exact", "approximate"] as const).map((mode) => (
        <label key={mode} className="flex items-center gap-2 text-sm text-text">
          <input type="radio" className="size-4" checked={value.mode === mode} onChange={() => onChange({ ...value, mode })} />
          {t(`orders.dateMode.${mode}`)}
        </label>
      ))}
      {value.mode === "exact" && (
        <Field label={t("orders.dateOn")} required error={errors.on} className="sm:max-w-56">
          <Input type="date" value={value.on} onChange={(event) => onChange({ ...value, on: event.target.value })} />
        </Field>
      )}
      {value.mode === "approximate" && (
        <div className="flex flex-wrap gap-3">
          <Field label={t("orders.dateFrom")} required error={errors.from} className="flex-[1_1_10rem] sm:max-w-56">
            <Input type="date" value={value.from} onChange={(event) => onChange({ ...value, from: event.target.value })} />
          </Field>
          <Field label={t("orders.dateTo")} required error={errors.to} className="flex-[1_1_10rem] sm:max-w-56">
            <Input type="date" value={value.to} onChange={(event) => onChange({ ...value, to: event.target.value })} />
          </Field>
        </div>
      )}
    </fieldset>
  );
}
