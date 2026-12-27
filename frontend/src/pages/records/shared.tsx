import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useId, type ReactNode } from "react";
import type { UseFormRegisterReturn } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { RecordKind } from "../../api/client";
import type { RecordBase } from "../../api/types";
import { Button, ErrorBanner, Field, Input, PageTitle, Textarea } from "../../components/ui";
import { formatDate } from "../../lib/format";
import { fieldLabel } from "../../lib/labels";
import type { NameChange } from "../../lib/records";
import { collection, recordSaved, refusalMessage } from "./data";

/** The components every reference-record screen shares: headings, facts, the
 *  name and correction controls of an edit form, and archiving. */

/** A page's way back to its list. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="inline-flex items-center gap-1 text-sm text-muted hover:text-text">
      <ArrowLeft aria-hidden className="size-4" />
      {children}
    </Link>
  );
}

/** A record page's or a form's heading block. */
export function RecordHeading({
  back,
  title,
  chips,
  actions,
}: {
  back: { to: string; label: string };
  title: ReactNode;
  chips?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="space-y-3">
      <BackLink to={back.to}>{back.label}</BackLink>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-[1_1_16rem] flex-wrap items-center gap-2">
          <PageTitle>{title}</PageTitle>
          {chips}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

/** A record's facts, label and value. A value that was not recorded says so
 *  (rule 6), never a blank. */
export function Facts({ rows }: { rows: { label: string; value: ReactNode | null }[] }) {
  const { t } = useTranslation();
  return (
    <dl className="divide-y divide-rule rounded-md border border-border bg-surface">
      {rows.map((row) => (
        <div key={row.label} className="flex flex-wrap gap-x-4 gap-y-0.5 px-3.5 py-2.5">
          <dt className="w-40 shrink-0 text-sm text-muted">{row.label}</dt>
          <dd className="min-w-0 flex-[1_1_12rem] text-sm text-text wrap-anywhere whitespace-pre-line">
            {row.value === null || row.value === "" ? (
              <span className="text-muted">{t("records.notRecorded")}</span>
            ) : (
              row.value
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** When the record was archived, said beside the restore action (rule 10). */
export function ArchivedNote({ record }: { record: RecordBase }) {
  const { t } = useTranslation();
  if (!record.archived_at) return null;
  return (
    <p className="rounded-sm border border-border-strong px-3 py-2 text-sm text-muted">
      {t("records.archivedNote", { date: formatDate(record.archived_at) })}
    </p>
  );
}

/** Archive or restore: one PATCH of `archived`. Archiving hides the record from
 *  lists and pickers and keeps every link to it (rule 10). */
export function ArchiveButton<T extends RecordBase>({
  kind,
  record,
  onError,
}: {
  kind: RecordKind;
  record: T;
  onError: (message: string | null) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const archived = record.archived_at !== null;
  const mutation = useMutation({
    mutationFn: () => collection<T>(kind).update(record.id, { archived: !archived }),
    onMutate: () => onError(null),
    onSuccess: (saved) => recordSaved(queryClient, kind, saved),
    onError: (error) => onError(refusalMessage(error)),
  });
  return (
    <Button
      type="button"
      variant="secondary"
      pending={mutation.isPending}
      onClick={() => mutation.mutate()}
    >
      {archived ? t("records.restore") : t("records.archive")}
    </Button>
  );
}

/** How a changed name is sent: a new name, or a correction of a name recorded
 *  wrongly. Drawn only once the name differs from the one recorded, and the
 *  person picks; nothing is preselected for them to miss. */
export function NameChangeChoice({
  value,
  onChange,
  error,
}: {
  value: NameChange | null;
  onChange: (value: NameChange) => void;
  error?: string;
}) {
  const { t } = useTranslation();
  const name = useId();
  return (
    <fieldset className="space-y-1.5 rounded-sm border border-border px-3 py-2.5">
      <legend className="px-1 text-xs font-medium text-muted">
        {t("records.nameChange.legend")}
        <span className="text-danger"> *</span>
      </legend>
      {(["rename", "correct"] as const).map((option) => (
        <label key={option} className="flex items-start gap-2 text-sm text-text">
          <input
            type="radio"
            name={name}
            className="mt-0.5 size-4 shrink-0"
            checked={value === option}
            onChange={() => onChange(option)}
          />
          <span>
            {t(`records.nameChange.${option}`)}
            <span className="block text-xs text-muted">{t(`records.nameChange.${option}Hint`)}</span>
          </span>
        </label>
      ))}
      {error && <span className="block text-xs text-danger">{error}</span>}
    </fieldset>
  );
}

/** The reason a correction needs, with what it corrects named, so the person
 *  knows why they are asked. */
export function CorrectionReason({
  corrections,
  registration,
  error,
}: {
  corrections: string[];
  /** `register("reason", reasonRules(corrections))` from the form. */
  registration: UseFormRegisterReturn;
  error?: string;
}) {
  const { t } = useTranslation();
  if (corrections.length === 0) return null;
  const fields = corrections.map(fieldLabel).join(t("common.listSeparator"));
  return (
    <Field
      label={t("records.reasonLabel")}
      required
      hint={t("records.reasonHint", { fields })}
      error={error}
    >
      <Textarea rows={2} {...registration} />
    </Field>
  );
}

/** The name field of an edit form, with the choice of how a changed name is
 *  sent beneath it once it differs. */
export function NameField({
  registration,
  error,
  changed,
  change,
  onChange,
  changeError,
}: {
  registration: UseFormRegisterReturn;
  error?: string;
  changed: boolean;
  change: NameChange | null;
  onChange: (value: NameChange) => void;
  changeError?: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-2">
      <Field label={t("fieldName.name")} required error={error}>
        <Input autoComplete="off" {...registration} />
      </Field>
      {changed && <NameChangeChoice value={change} onChange={onChange} error={changeError} />}
    </div>
  );
}

/** A form's Save and Cancel. */
export function FormActions({
  pending,
  cancelTo,
  saveLabel,
}: {
  pending: boolean;
  cancelTo: string;
  saveLabel: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap gap-2">
      <Button type="submit" pending={pending}>
        {pending ? t("records.saving") : saveLabel}
      </Button>
      <Link
        to={cancelTo}
        className="inline-flex items-center rounded-sm px-3 py-1.5 text-sm font-medium text-muted hover:bg-chip hover:text-text"
      >
        {t("records.cancel")}
      </Link>
    </div>
  );
}

export { ErrorBanner };
