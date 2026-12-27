import { useQuery, type useQueryClient } from "@tanstack/react-query";

import { ApiError, listAll, recordKeys, records, type RecordKind } from "../../api/client";
import type { RecordBase, RecordEdit, RecordListQuery, RecordPage } from "../../api/types";
import i18n from "../../i18n";
import { fieldLabel } from "../../lib/labels";
import { characters, MAX_NAME_LENGTH } from "../../lib/records";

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

/** The name rule the server holds: required once stripped, and at most 200
 *  characters. */
export function nameRules() {
  return {
    validate: (value: string) => {
      const text = value.trim();
      if (text === "") return i18n.t("validation.nameRequired");
      if (characters(text) > MAX_NAME_LENGTH) {
        return i18n.t("validation.nameTooLong", { max: MAX_NAME_LENGTH });
      }
      return true;
    },
  };
}

/** The reason's rule: nonblank whenever the edit corrects something, and
 *  nothing asked otherwise. */
export function reasonRules(corrections: string[]) {
  return {
    validate: (value: string) =>
      corrections.length === 0 || value.trim() !== "" || i18n.t("records.refusal.reasonRequired"),
  };
}

