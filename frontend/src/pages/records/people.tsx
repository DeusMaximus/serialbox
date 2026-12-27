import { useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";

import { records } from "../../api/client";
import type { Person } from "../../api/types";
import { RecordList } from "../../components/RecordList";
import { ButtonLink, Card, Chip, Field, Textarea } from "../../components/ui";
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

/** People (`docs/design.md` → *Shell and navigation*, Records): someone who can
 *  own, use or borrow things. A person signs in only through a membership,
 *  which only the claim assigns (#26), so these screens never offer one. */

export function PeopleList() {
  const { t } = useTranslation();
  const [includeArchived, setIncludeArchived] = useState(false);
  const { data, error } = useRecordRows<Person>("people", includeArchived);
  return (
    <RecordList
      title={t("people.title")}
      description={t("people.description")}
      add={{ label: t("people.add"), to: "/people/new" }}
      rows={data}
      error={error}
      includeArchived={includeArchived}
      onIncludeArchivedChange={setIncludeArchived}
      href={(person) => `/people/${person.id}`}
      name={(person) => person.name}
      filterText={(person) => `${person.name} ${person.notes ?? ""}`}
      chips={(person) => (person.membership_id ? <Chip>{t("people.signsIn")}</Chip> : null)}
      empty={t("people.empty")}
    />
  );
}

export function PersonPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: person, error } = useRecord<Person>("people", id);
  const [actionError, setActionError] = useState<string | null>(null);
  const back = { to: "/people", label: t("people.title") };
  if (!person) {
    return (
      <div className="space-y-4">
        <RecordHeading back={back} title={t("people.one")} />
        {error ? <ErrorBanner message={refusalMessage(error)} /> : <p className="text-sm text-muted">{t("common.loading")}</p>}
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={person.name}
        chips={
          <>
            {person.membership_id && <Chip>{t("people.signsIn")}</Chip>}
            {person.archived_at && <Chip>{t("list.archived")}</Chip>}
          </>
        }
        actions={
          <>
            <ButtonLink to={`/people/${person.id}/edit`} variant="secondary">
              <Pencil aria-hidden className="size-4" />
              {t("records.edit")}
            </ButtonLink>
            {/* A person who signs in keeps their sign-in's link (S12), so
                archiving them is not offered. */}
            {!person.membership_id && (
              <ArchiveButton kind="people" record={person} onError={setActionError} />
            )}
          </>
        }
      />
      <ErrorBanner message={actionError} />
      <ArchivedNote record={person} />
      {person.membership_id && <p className="text-sm text-muted">{t("people.signsInNote")}</p>}
      <Facts rows={[{ label: t("fieldName.notes"), value: person.notes }]} />
    </div>
  );
}

interface PersonValues {
  name: string;
  notes: string;
  reason: string;
}

/** Add a person, or edit one (`/people/:id/edit`). */
export function PersonFormPage({ editing }: { editing: boolean }) {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: person, error } = useRecord<Person>("people", editing ? id : "");
  const back = editing
    ? { to: `/people/${id}`, label: person?.name ?? t("people.one") }
    : { to: "/people", label: t("people.title") };
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={editing ? t("people.editTitle") : t("people.add")} />
      {editing && !person ? (
        error ? (
          <ErrorBanner message={refusalMessage(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <PersonForm person={editing ? (person ?? null) : null} />
      )}
    </div>
  );
}

function PersonForm({ person: opened }: { person: Person | null }) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const person = useOpenedAs(opened);
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  const { register, handleSubmit, watch, formState } = useForm<PersonValues>({
    defaultValues: { name: person?.name ?? "", notes: person?.notes ?? "", reason: "" },
  });
  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const after = { name: stored(values.name), notes: stored(values.notes) };
  const plan = person ? planEdit(person, after, nameChange ?? "rename", { changed, rendered, now: values }) : null;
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
      let saved: Person;
      if (person && plan) {
        if (Object.keys(plan.body).length === 0) {
          navigate(`/people/${person.id}`);
          return;
        }
        const body = corrections.length ? { ...plan.body, reason: reasonText(form.reason) } : plan.body;
        saved = await records.people.update(person.id, body);
      } else {
        saved = await records.people.create({ name: after.name ?? "", notes: after.notes });
      }
      await recordSaved(queryClient, "people", saved);
      navigate(`/people/${saved.id}`);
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
          cancelTo={person ? `/people/${person.id}` : "/people"}
          saveLabel={person ? t("records.saveChanges") : t("people.add")}
        />
      </form>
    </Card>
  );
}
