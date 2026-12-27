import { useQuery, type useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { UseFormRegisterReturn } from "react-hook-form";
import { useNavigate, type NavigateOptions, type To } from "react-router-dom";

import { ApiError, listAll, recordKeys, records, type RecordKind } from "../../api/client";
import type { RecordBase, RecordEdit, RecordListQuery, RecordPage } from "../../api/types";
import i18n from "../../i18n";
import { fieldLabel } from "../../lib/labels";
import { characters, MAX_NAME_LENGTH, stored } from "../../lib/records";
import { serviceStrip } from "../../lib/serviceText";

/** What every reference-record screen shares besides its components: reading a
 *  collection or one record, what a write leaves in the cache, the form rules
 *  the server holds, and saying a refusal in the person's terms. */

type Collection<T> = {
  list: (query: RecordListQuery) => Promise<RecordPage<T>>;
  get: (id: string) => Promise<T>;
  update: (id: string, data: RecordEdit) => Promise<T>;
};

export function collection<T>(kind: RecordKind): Collection<T> {
  return records[kind] as unknown as Collection<T>;
}

/** Every record of a kind, archived ones too when asked. */
export function useRecordRows<T extends RecordBase>(kind: RecordKind, includeArchived: boolean) {
  return useQuery({
    queryKey: recordKeys.list(kind, includeArchived),
    queryFn: () => listAll<T>(collection<T>(kind).list, includeArchived),
  });
}

/** One record, archived or not; nothing while `id` is empty. */
export function useRecord<T extends RecordBase>(kind: RecordKind, id: string) {
  return useQuery({
    queryKey: recordKeys.one(kind, id),
    queryFn: () => collection<T>(kind).get(id),
    // A form that adds a record reads none.
    enabled: id !== "",
  });
}

/** The record as an edit form opened it, kept for as long as the form is open.
 *  The form's fields start from it and what it sends is its difference from
 *  them, so the two must be the same record: a refetch while the form is open
 *  (another tab's write, the window regaining focus) would otherwise make an
 *  untouched field look changed and send its old value back over the new one. */
export function useOpenedAs<T>(record: T): T {
  const [opened] = useState(record);
  return opened;
}

/** A control whose rendered text can differ from the stored text it was given
 *  (a textarea reads CRLF as LF; a one-line input drops line breaks). Selects,
 *  radios and dates are left out: their value is one of their options. */
function isTextControl(element: Element | null): element is HTMLInputElement | HTMLTextAreaElement {
  if (element instanceof HTMLTextAreaElement) return true;
  return (
    element instanceof HTMLInputElement &&
    ["text", "search", "url", "email", "tel"].includes(element.type)
  );
}

/** What the person changes in an edit form, for `planEdit`. Every control an
 *  edit form registers goes through `track`, which adds two things to its
 *  registration: an `input` listener, which records the field as changed (the
 *  browser fires `input` for typing, pasting, clearing and picking an option,
 *  and never for focus, blur or a control rewriting its own value), and a ref
 *  that keeps the text the control rendered when the form opened. react-hook-
 *  form reads a control's value back on blur, so its own state cannot tell a
 *  person's change from the browser's: this record is the only signal. */
export function useFormInput() {
  const [changed, setChanged] = useState<ReadonlySet<string>>(() => new Set());
  const [rendered] = useState(() => new Map<string, string>());
  const track = useCallback(
    <N extends string>(registration: UseFormRegisterReturn<N>) => ({
      ...registration,
      ref: (element: HTMLElement | null) => {
        registration.ref(element);
        // After react-hook-form's ref, which puts the opening value in the control.
        if (isTextControl(element) && !rendered.has(registration.name)) {
          rendered.set(registration.name, element.value);
        }
      },
      onInput: () =>
        setChanged((fields) =>
          fields.has(registration.name) ? fields : new Set(fields).add(registration.name),
        ),
    }),
    [rendered],
  );
  return { changed, rendered, track };
}

/** Whether the form is still shown, for a submit handler that finishes after
 *  the person may have left it (Cancel, the menu, Back, another slot's Edit).
 *  A save still finishing then lands in the cache and changes nothing else. */
export function useIsShown(): () => boolean {
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  return useCallback(() => shown.current, []);
}

/** `navigate`, for a form's submit handler: once the person has left the form
 *  a save still finishing takes nobody anywhere (`useIsShown`). */
export function useNavigateWhileShown(): (to: To, options?: NavigateOptions) => void {
  const navigate = useNavigate();
  const isShown = useIsShown();
  return useCallback(
    (to: To, options?: NavigateOptions) => {
      if (isShown()) void navigate(to, options);
    },
    [navigate, isShown],
  );
}

/** After a write: the record as the server now holds it, and every list of its
 *  kind read again. */
export async function recordSaved<T extends RecordBase>(
  queryClient: ReturnType<typeof useQueryClient>,
  kind: RecordKind,
  saved: T,
): Promise<void> {
  queryClient.setQueryData(recordKeys.one(kind, saved.id), saved);
  await queryClient.invalidateQueries({ queryKey: [...recordKeys.all(kind), "list"] });
}

/** A refusal in the person's terms. The reference routes answer with three
 *  codes and the field they concern (`docs/m1.md` → the conventions): this
 *  says what each means where the person can act on it, and falls back to the
 *  client's resolution (the catalogue for a known code, else the server's
 *  English) for anything else. */
export function refusalMessage(error: unknown): string {
  const t = i18n.t;
  if (!(error instanceof ApiError)) return t("common.requestFailed");
  const field = typeof error.params.field === "string" ? error.params.field : null;
  if (error.code === "record.conflict") {
    if (field === "name") return t("records.refusal.nameTaken");
    if (field === "archived" || field === "membership_id") return t("records.refusal.signsIn");
    return t("records.refusal.conflict");
  }
  if (error.code === "record.invalid") {
    if (field === "reason") return t("records.refusal.reasonRequired");
    if (field === "parent_id") return t("records.refusal.placeLoop");
    if (field === "rename") return t("records.refusal.nameOrRename");
    if (field) return t("records.refusal.invalid", { field: fieldLabel(field) });
  }
  if (error.code === "record.missing") {
    if (field === "id") return t("records.refusal.gone");
    if (field) return t("records.refusal.missingLink", { field: fieldLabel(field) });
  }
  return error.message;
}

/** The name rule the server holds: required once stripped as the request
 *  model strips (`stored`), and at most 200 characters of what is left. */
export function nameRules() {
  return {
    validate: (value: string) => {
      const text = stored(value);
      if (text === null) return i18n.t("validation.nameRequired");
      if (characters(text) > MAX_NAME_LENGTH) {
        return i18n.t("validation.nameTooLong", { max: MAX_NAME_LENGTH });
      }
      return true;
    },
  };
}

/** The reason's rule: nonblank whenever the edit corrects something, and
 *  nothing asked otherwise. Blank as the service judges it: `reason.strip()`
 *  in `audit_log.amended`, Python's set (`serviceStrip`), which also counts
 *  U+001C–U+001F as blank where the request model keeps them. */
export function reasonRules(corrections: string[]) {
  return {
    validate: (value: string) =>
      corrections.length === 0 ||
      serviceStrip(value) !== "" ||
      i18n.t("records.refusal.reasonRequired"),
  };
}

/** The reason as it is sent: stripped as the request model strips it. */
export function reasonText(value: string): string {
  return stored(value) ?? "";
}

