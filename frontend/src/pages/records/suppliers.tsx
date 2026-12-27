import { useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";

import { records } from "../../api/client";
import type { Party } from "../../api/types";
import { RecordList } from "../../components/RecordList";
import { ButtonLink, Card, Chip, Field, Input, Textarea } from "../../components/ui";
import { usePresentationVersion } from "../../lib/presentation";
import { planEdit, stored, type NameChange } from "../../lib/records";
import {
  ArchiveButton,
  ArchivedNote,
  CorrectionReason,
  ErrorBanner,
  Facts,
  FormActions,
  NameField,
  RecordHeading,
} from "./shared";
import {
  nameRules,
  reasonRules,
  reasonText,
  recordSaved,
  refusalMessage,
  useFormInput,
  useNavigateWhileShown,
  useOpenedAs,
  useRecord,
  useRecordRows,
} from "./data";

/** Suppliers: the menu's name for parties, the brief's own word for them
 *  (rule 4's "supplier"). One record for a seller, a marketplace, a
 *  manufacturer, a coverage provider or a claim counterparty, because one
 *  business is often several of these. The model, the API and MCP keep
 *  "party", as Orders keeps "acquisition". */

/** A web address is a link only when it is one: an address recorded without
 *  a scheme is shown as text, never guessed into a URL. */
export function WebAddress({ url }: { url: string }) {
  if (!/^https?:\/\//i.test(url)) return <span className="font-mono">{url}</span>;
  return (
    <a href={url} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline">
      {url}
    </a>
  );
}

export function SuppliersList() {
  const { t } = useTranslation();
  const [includeArchived, setIncludeArchived] = useState(false);
  const { data, error } = useRecordRows<Party>("parties", includeArchived);
  return (
    <RecordList
      title={t("suppliers.title")}
      description={t("suppliers.description")}
      add={{ label: t("suppliers.add"), to: "/suppliers/new" }}
      rows={data}
      error={error}
      includeArchived={includeArchived}
      onIncludeArchivedChange={setIncludeArchived}
      href={(party) => `/suppliers/${party.id}`}
      name={(party) => party.name}
      filterText={(party) => `${party.name} ${party.url ?? ""}`}
      details={(party) => (party.url ? <span className="font-mono">{party.url}</span> : null)}
      empty={t("suppliers.empty")}
    />
  );
}

export function SupplierPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: party, error } = useRecord<Party>("parties", id);
  const [actionError, setActionError] = useState<string | null>(null);
  const back = { to: "/suppliers", label: t("suppliers.title") };
  if (!party) {
    return (
      <div className="space-y-4">
        <RecordHeading back={back} title={t("suppliers.one")} />
        {error ? (
          <ErrorBanner message={refusalMessage(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )}
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={party.name}
        chips={party.archived_at && <Chip>{t("list.archived")}</Chip>}
        actions={
          <>
            <ButtonLink to={`/suppliers/${party.id}/edit`} variant="secondary">
              <Pencil aria-hidden className="size-4" />
              {t("records.edit")}
            </ButtonLink>
            <ArchiveButton kind="parties" record={party} onError={setActionError} />
          </>
        }
      />
      <ErrorBanner message={actionError} />
      <ArchivedNote record={party} />
      <Facts
        rows={[
          { label: t("fieldName.url"), value: party.url ? <WebAddress url={party.url} /> : null },
          { label: t("fieldName.notes"), value: party.notes },
        ]}
      />
    </div>
  );
}

interface PartyValues {
  name: string;
  url: string;
  notes: string;
  reason: string;
}

export function SupplierFormPage({ editing }: { editing: boolean }) {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: party, error } = useRecord<Party>("parties", editing ? id : "");
  const back = editing
    ? { to: `/suppliers/${id}`, label: party?.name ?? t("suppliers.one") }
    : { to: "/suppliers", label: t("suppliers.title") };
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={editing ? t("suppliers.editTitle") : t("suppliers.add")} />
      {editing && !party ? (
        error ? (
          <ErrorBanner message={refusalMessage(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <SupplierForm party={editing ? (party ?? null) : null} />
      )}
    </div>
  );
}

function SupplierForm({ party: opened }: { party: Party | null }) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const party = useOpenedAs(opened);
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  const { register, handleSubmit, watch, formState } = useForm<PartyValues>({
    defaultValues: {
      name: party?.name ?? "",
      url: party?.url ?? "",
      notes: party?.notes ?? "",
      reason: "",
    },
  });
  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const after = { name: stored(values.name), url: stored(values.url), notes: stored(values.notes) };
  const plan = party ? planEdit(party, after, nameChange ?? "rename", { changed, rendered, now: values }) : null;
  // Compared as the server would store it, as every other field is.
  const nameChanged = after.name !== null && (plan?.nameChanged ?? false);
  const corrections = plan?.corrections ?? [];

  const onSubmit = handleSubmit(async (form) => {
    setFailure(null);
    if (nameChanged && !nameChange) {
      setNameChangeError(t("records.nameChange.required"));
      return;
    }
    try {
      let saved: Party;
      if (party && plan) {
        if (Object.keys(plan.body).length === 0) {
          navigate(`/suppliers/${party.id}`);
          return;
        }
        const body = corrections.length ? { ...plan.body, reason: reasonText(form.reason) } : plan.body;
        saved = await records.parties.update(party.id, body);
      } else {
        saved = await records.parties.create({
          name: after.name ?? "",
          url: after.url,
          notes: after.notes,
        });
      }
      await recordSaved(queryClient, "parties", saved);
      navigate(`/suppliers/${saved.id}`);
    } catch (err) {
      setFailure(refusalMessage(err));
    }
  });

  return (
    <Card title={t("records.details")}>
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <NameField
          registration={track(register("name", nameRules()))}
          error={formState.errors.name?.message}
          changed={nameChanged}
          change={nameChange}
          onChange={(value) => {
            setNameChange(value);
            setNameChangeError(undefined);
          }}
          changeError={nameChangeError}
        />
        <Field label={t("fieldName.url")} hint={t("suppliers.urlHint")}>
          <Input inputMode="url" autoComplete="off" spellCheck={false} {...track(register("url"))} />
        </Field>
        <Field label={t("fieldName.notes")}>
          <Textarea {...track(register("notes"))} />
        </Field>
        <CorrectionReason
          corrections={corrections}
          registration={register("reason", reasonRules(corrections))}
          error={formState.errors.reason?.message}
        />
        <ErrorBanner message={failure} />
        <FormActions
          pending={formState.isSubmitting}
          cancelTo={party ? `/suppliers/${party.id}` : "/suppliers"}
          saveLabel={party ? t("records.saveChanges") : t("suppliers.add")}
        />
      </form>
    </Card>
  );
}
