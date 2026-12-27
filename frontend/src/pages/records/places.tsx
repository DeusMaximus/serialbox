import { useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";

import { records } from "../../api/client";
import { PLACE_KINDS, type Place, type PlaceKind } from "../../api/types";
import { RecordList } from "../../components/RecordList";
import { ButtonLink, Card, Chip, Field, Select, Textarea } from "../../components/ui";
import { placeKindLabel } from "../../lib/labels";
import { usePresentationVersion } from "../../lib/presentation";
import {
  placeAndDescendants,
  placePaths,
  planEdit,
  stored,
  type NameChange,
} from "../../lib/records";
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
import i18n from "../../i18n";

/** Locations: the menu's name for places (`docs/design.md` → *Shell and
 *  navigation*). A hierarchy, site → room → rack, shelf or box, so a row says
 *  where the place is as well as what it is called. */

/** Every place, archived ones too: a path runs through an archived parent, so
 *  the paths are built from all of them and the list leaves archived rows out
 *  itself. */
function useAllPlaces() {
  const query = useRecordRows<Place>("places", true);
  const paths = useMemo(() => placePaths(query.data ?? []), [query.data]);
  return { ...query, paths };
}

function joinPath(names: string[] | undefined): string {
  return (names ?? []).join(i18n.t("places.pathSeparator"));
}

/** Where a place is: its parent's path, or "Top level". */
function parentPath(place: Place, paths: Map<string, string[]>): string {
  return place.parent_id
    ? joinPath(paths.get(place.parent_id))
    : i18n.t("places.topLevel");
}

export function PlacesList() {
  const { t } = useTranslation();
  const [includeArchived, setIncludeArchived] = useState(false);
  const { data, error, paths } = useAllPlaces();
  const rows = data?.filter((place) => includeArchived || !place.archived_at);
  return (
    <RecordList
      title={t("places.title")}
      description={t("places.description")}
      add={{ label: t("places.add"), to: "/locations/new" }}
      rows={rows}
      error={error}
      includeArchived={includeArchived}
      onIncludeArchivedChange={setIncludeArchived}
      href={(place) => `/locations/${place.id}`}
      name={(place) => place.name}
      filterText={(place) => `${joinPath(paths.get(place.id))} ${placeKindLabel(place.kind)}`}
      details={(place) =>
        place.parent_id
          ? t("places.inside", { path: parentPath(place, paths) })
          : t("places.atTopLevel")
      }
      chips={(place) => <Chip>{placeKindLabel(place.kind)}</Chip>}
      empty={t("places.empty")}
    />
  );
}

export function PlacePage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: place, error } = useRecord<Place>("places", id);
  const { data: all, paths, error: allError } = useAllPlaces();
  const [actionError, setActionError] = useState<string | null>(null);
  const back = { to: "/locations", label: t("places.title") };
  if (!place) {
    return (
      <div className="space-y-4">
        <RecordHeading back={back} title={t("places.one")} />
        {error ? (
          <ErrorBanner message={refusalMessage(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )}
      </div>
    );
  }
  // Its parent's path and what it contains come from every place: until they
  // are read they are not known, which is not the same as nothing (rule 6).
  const children = all?.filter((other) => other.parent_id === place.id && !other.archived_at);
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={place.name}
        chips={
          <>
            <Chip>{placeKindLabel(place.kind)}</Chip>
            {place.archived_at && <Chip>{t("list.archived")}</Chip>}
          </>
        }
        actions={
          <>
            <ButtonLink to={`/locations/${place.id}/edit`} variant="secondary">
              <Pencil aria-hidden className="size-4" />
              {t("records.edit")}
            </ButtonLink>
            <ArchiveButton kind="places" record={place} onError={setActionError} />
          </>
        }
      />
      <ErrorBanner message={actionError} />
      <ErrorBanner message={allError ? refusalMessage(allError) : null} />
      <ArchivedNote record={place} />
      <Facts
        rows={[
          { label: t("fieldName.kind"), value: placeKindLabel(place.kind) },
          {
            label: t("fieldName.parent_id"),
            value: place.parent_id ? (
              <Link to={`/locations/${place.parent_id}`} className="text-accent hover:underline">
                {all ? parentPath(place, paths) : t(allError ? "records.unreadable" : "common.loading")}
              </Link>
            ) : (
              t("places.topLevel")
            ),
          },
          {
            label: t("places.contains"),
            value:
              children === undefined ? (
                t(allError ? "records.unreadable" : "common.loading")
              ) : children.length === 0 ? (
                t("places.containsNothing")
              ) : (
                <ul className="space-y-0.5">
                  {children.map((child) => (
                    <li key={child.id}>
                      <Link to={`/locations/${child.id}`} className="text-accent hover:underline">
                        {child.name}
                      </Link>
                    </li>
                  ))}
                </ul>
              ),
          },
          { label: t("fieldName.notes"), value: place.notes },
        ]}
      />
    </div>
  );
}

interface PlaceValues {
  name: string;
  kind: PlaceKind | "";
  parent_id: string;
  notes: string;
  reason: string;
}

export function PlaceFormPage({ editing }: { editing: boolean }) {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: place, error } = useRecord<Place>("places", editing ? id : "");
  const { data: all, paths, error: allError } = useAllPlaces();
  const back = editing
    ? { to: `/locations/${id}`, label: place?.name ?? t("places.one") }
    : { to: "/locations", label: t("places.title") };
  const ready = all !== undefined && (!editing || place !== undefined);
  // Every place is what the parent is chosen from and what keeps a loop out:
  // the form waits for them too, and says so when they cannot be read.
  const failed = error ?? allError;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={editing ? t("places.editTitle") : t("places.add")} />
      {!ready ? (
        failed ? (
          <ErrorBanner message={refusalMessage(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <PlaceForm place={editing ? (place ?? null) : null} all={all} paths={paths} />
      )}
    </div>
  );
}

function PlaceForm({
  place: opened,
  all,
  paths,
}: {
  place: Place | null;
  all: Place[];
  paths: Map<string, string[]>;
}) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const place = useOpenedAs(opened);
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  const { register, handleSubmit, watch, formState } = useForm<PlaceValues>({
    defaultValues: {
      name: place?.name ?? "",
      kind: place?.kind ?? "",
      parent_id: place?.parent_id ?? "",
      notes: place?.notes ?? "",
      reason: "",
    },
  });
  // A parent is a current place that is not this one or inside it, or the
  // parent already recorded, archived or not: an unchanged link stays valid.
  const excluded = place ? placeAndDescendants(all, place.id) : new Set<string>();
  const parents = all
    .filter(
      (other) =>
        !excluded.has(other.id) && (!other.archived_at || other.id === place?.parent_id),
    )
    .map((other) => ({ id: other.id, path: joinPath(paths.get(other.id)) }))
    .sort((a, b) => a.path.localeCompare(b.path));

  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const after = {
    name: stored(values.name),
    kind: values.kind || null,
    parent_id: values.parent_id || null,
    notes: stored(values.notes),
  };
  const plan = place ? planEdit(place, after, nameChange ?? "rename", { changed, rendered, now: values }) : null;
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
      let saved: Place;
      if (place && plan) {
        if (Object.keys(plan.body).length === 0) {
          navigate(`/locations/${place.id}`);
          return;
        }
        const body = corrections.length ? { ...plan.body, reason: reasonText(form.reason) } : plan.body;
        saved = await records.places.update(place.id, body);
      } else {
        saved = await records.places.create({
          name: after.name ?? "",
          kind: after.kind as PlaceKind,
          parent_id: after.parent_id,
          notes: after.notes,
        });
      }
      await recordSaved(queryClient, "places", saved);
      navigate(`/locations/${saved.id}`);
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
        <Field
          label={t("fieldName.kind")}
          required
          hint={place ? t("places.kindHint") : undefined}
          error={formState.errors.kind?.message}
        >
          <Select {...track(register("kind", { required: t("places.kindRequired") }))}>
            {!place && <option value="">{t("places.kindChoose")}</option>}
            {PLACE_KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {placeKindLabel(kind)}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("fieldName.parent_id")} hint={t("places.parentHint")}>
          <Select {...track(register("parent_id"))}>
            <option value="">{t("places.topLevel")}</option>
            {parents.map((parent) => (
              <option key={parent.id} value={parent.id}>
                {parent.path}
              </option>
            ))}
          </Select>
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
          cancelTo={place ? `/locations/${place.id}` : "/locations"}
          saveLabel={place ? t("records.saveChanges") : t("places.add")}
        />
      </form>
    </Card>
  );
}
