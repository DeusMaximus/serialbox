import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router-dom";

import { listAll, recordKeys, records } from "../../api/client";
import type { Party, Product, ProductSlot } from "../../api/types";
import { RecordList } from "../../components/RecordList";
import { Button, ButtonLink, Card, Chip, Field, Input, Select, Textarea } from "../../components/ui";
import { formatDate } from "../../lib/format";
import { usePresentationVersion } from "../../lib/presentation";
import {
  endOfLife,
  endOfLifeBody,
  planEdit,
  stored,
  type EndOfLife,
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
  useIsShown,
  useNavigateWhileShown,
  useOpenedAs,
  useRecord,
  useRecordRows,
} from "./data";
import i18n from "../../i18n";

/** Products: shared model information, reused by many items, with the slots
 *  the hardware can take (brief → *Core concepts*). Editing a product never
 *  rewrites an item's history. Specifications and a default category have no
 *  screen yet: their definitions and categories arrive with the item forms
 *  (#264), and an edit here leaves them as they are. */

function useParties() {
  const query = useRecordRows<Party>("parties", true);
  const byId = useMemo(
    () => new Map((query.data ?? []).map((party) => [party.id, party])),
    [query.data],
  );
  return { ...query, byId };
}

/** End of life as text: a day, a range, or not recorded (rule 6). */
function endOfLifeText(product: Product): string | null {
  const known = endOfLife(product);
  if (known.known === "exact") return formatDate(known.on);
  if (known.known === "approximate") {
    return i18n.t("products.endOfLifeRange", {
      from: formatDate(known.from),
      to: formatDate(known.to),
    });
  }
  return null;
}

export function ProductsList() {
  const { t } = useTranslation();
  const [includeArchived, setIncludeArchived] = useState(false);
  const { data, error } = useRecordRows<Product>("products", includeArchived);
  const { byId } = useParties();
  const maker = (product: Product) =>
    product.manufacturer_party_id ? (byId.get(product.manufacturer_party_id)?.name ?? null) : null;
  return (
    <RecordList
      title={t("products.title")}
      description={t("products.description")}
      add={{ label: t("products.add"), to: "/products/new" }}
      rows={data}
      error={error}
      includeArchived={includeArchived}
      onIncludeArchivedChange={setIncludeArchived}
      href={(product) => `/products/${product.id}`}
      name={(product) => product.name}
      filterText={(product) =>
        `${product.name} ${product.model_number ?? ""} ${maker(product) ?? ""}`
      }
      details={(product) => {
        const parts = [
          maker(product),
          product.model_number ? (
            <span key="model" className="font-mono">
              {product.model_number}
            </span>
          ) : null,
        ].filter(Boolean);
        if (parts.length === 0) return null;
        return parts.map((part, index) => (
          <span key={index}>
            {index > 0 && t("common.dotSeparator")}
            {part}
          </span>
        ));
      }}
      empty={t("products.empty")}
    />
  );
}

export function ProductPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: product, error } = useRecord<Product>("products", id);
  const { byId, error: partiesError } = useParties();
  const [actionError, setActionError] = useState<string | null>(null);
  const back = { to: "/products", label: t("products.title") };
  if (!product) {
    return (
      <div className="space-y-4">
        <RecordHeading back={back} title={t("products.one")} />
        {error ? (
          <ErrorBanner message={refusalMessage(error)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )}
      </div>
    );
  }
  const maker = product.manufacturer_party_id ? byId.get(product.manufacturer_party_id) : undefined;
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={product.name}
        chips={product.archived_at && <Chip>{t("list.archived")}</Chip>}
        actions={
          <>
            <ButtonLink to={`/products/${product.id}/edit`} variant="secondary">
              <Pencil aria-hidden className="size-4" />
              {t("records.edit")}
            </ButtonLink>
            <ArchiveButton kind="products" record={product} onError={setActionError} />
          </>
        }
      />
      <ErrorBanner message={actionError} />
      <ErrorBanner message={partiesError ? refusalMessage(partiesError) : null} />
      <ArchivedNote record={product} />
      <Facts
        rows={[
          {
            label: t("fieldName.manufacturer_party_id"),
            value: product.manufacturer_party_id ? (
              <Link
                to={`/suppliers/${product.manufacturer_party_id}`}
                className="text-accent hover:underline"
              >
                {maker?.name ?? t(partiesError ? "records.unreadable" : "common.loading")}
              </Link>
            ) : null,
          },
          {
            label: t("fieldName.model_number"),
            value: product.model_number ? (
              <span className="font-mono">{product.model_number}</span>
            ) : null,
          },
          { label: t("products.endOfLife"), value: endOfLifeText(product) },
          { label: t("fieldName.notes"), value: product.notes },
        ]}
      />
      <ProductSlots product={product} />
    </div>
  );
}

type EndOfLifeMode = EndOfLife["known"];

interface ProductValues {
  name: string;
  manufacturer_party_id: string;
  model_number: string;
  eol: EndOfLifeMode;
  eol_on: string;
  eol_from: string;
  eol_to: string;
  notes: string;
  reason: string;
}

export function ProductFormPage({ editing }: { editing: boolean }) {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: product, error } = useRecord<Product>("products", editing ? id : "");
  const { data: parties, error: partiesError } = useParties();
  const back = editing
    ? { to: `/products/${id}`, label: product?.name ?? t("products.one") }
    : { to: "/products", label: t("products.title") };
  const ready = parties !== undefined && (!editing || product !== undefined);
  // The suppliers are what the maker is chosen from: the form waits for them too,
  // and says so when they cannot be read.
  const failed = error ?? partiesError;
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={editing ? t("products.editTitle") : t("products.add")} />
      {!ready ? (
        failed ? (
          <ErrorBanner message={refusalMessage(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        <ProductForm product={editing ? (product ?? null) : null} parties={parties} />
      )}
    </div>
  );
}

function initialEndOfLife(product: Product | null) {
  const known = product ? endOfLife(product) : ({ known: "unknown" } as EndOfLife);
  return {
    eol: known.known,
    eol_on: known.known === "exact" ? known.on : "",
    eol_from: known.known === "approximate" ? known.from : "",
    eol_to: known.known === "approximate" ? known.to : "",
  };
}

function chosenEndOfLife(values: ProductValues): EndOfLife {
  if (values.eol === "exact") return { known: "exact", on: values.eol_on };
  if (values.eol === "approximate") {
    return { known: "approximate", from: values.eol_from, to: values.eol_to };
  }
  return { known: "unknown" };
}

function ProductForm({
  product: opened,
  parties,
}: {
  product: Product | null;
  parties: Party[];
}) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const product = useOpenedAs(opened);
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  const { register, handleSubmit, watch, formState } = useForm<ProductValues>({
    defaultValues: {
      name: product?.name ?? "",
      manufacturer_party_id: product?.manufacturer_party_id ?? "",
      model_number: product?.model_number ?? "",
      ...initialEndOfLife(product),
      notes: product?.notes ?? "",
      reason: "",
    },
  });
  // A current supplier, or the maker already recorded even if archived.
  const makers = parties.filter(
    (party) => !party.archived_at || party.id === product?.manufacturer_party_id,
  );

  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const after = {
    name: stored(values.name),
    manufacturer_party_id: values.manufacturer_party_id || null,
    model_number: stored(values.model_number),
    notes: stored(values.notes),
  };
  const eolAfter = endOfLifeBody(chosenEndOfLife(values));
  const eolBefore = product
    ? endOfLifeBody(endOfLife(product))
    : endOfLifeBody({ known: "unknown" });
  // End of life is one fact entered through four controls: sent when the
  // person changed any of them, and what they now say differs from what is stored.
  const eolChanged =
    ["eol", "eol_on", "eol_from", "eol_to"].some((field) => changed.has(field)) &&
    (eolAfter.end_of_life_on !== eolBefore.end_of_life_on ||
      eolAfter.end_of_life_on_latest !== eolBefore.end_of_life_on_latest);
  const plan = product ? planEdit(product, after, nameChange ?? "rename", { changed, rendered, now: values }) : null;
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
      let saved: Product;
      if (product && plan) {
        const body: Record<string, unknown> = { ...plan.body };
        if (eolChanged) Object.assign(body, eolAfter);
        if (Object.keys(body).length === 0) {
          navigate(`/products/${product.id}`);
          return;
        }
        if (corrections.length) body.reason = reasonText(form.reason);
        saved = await records.products.update(product.id, body);
      } else {
        saved = await records.products.create({
          name: after.name ?? "",
          manufacturer_party_id: after.manufacturer_party_id,
          model_number: after.model_number,
          notes: after.notes,
          ...(eolChanged ? eolAfter : {}),
        });
      }
      await recordSaved(queryClient, "products", saved);
      navigate(`/products/${saved.id}`);
    } catch (err) {
      setFailure(refusalMessage(err));
    }
  });

  const required = { required: t("products.dateRequired") };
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
          label={t("fieldName.manufacturer_party_id")}
          hint={makers.length === 0 ? t("products.noSuppliers") : undefined}
        >
          <Select {...track(register("manufacturer_party_id"))}>
            <option value="">{t("records.notRecorded")}</option>
            {makers.map((party) => (
              <option key={party.id} value={party.id}>
                {party.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t("fieldName.model_number")}>
          <Input autoComplete="off" spellCheck={false} className="font-mono" {...track(register("model_number"))} />
        </Field>
        <fieldset className="space-y-2">
          <legend className="mb-1 text-xs font-medium text-muted">{t("products.endOfLife")}</legend>
          <p className="text-xs text-muted">{t("products.endOfLifeHint")}</p>
          {(["unknown", "exact", "approximate"] as const).map((mode) => (
            <label key={mode} className="flex items-center gap-2 text-sm text-text">
              <input type="radio" value={mode} className="size-4" {...track(register("eol"))} />
              {t(`products.endOfLifeMode.${mode}`)}
            </label>
          ))}
          {values.eol === "exact" && (
            <Field
              label={t("products.endOfLifeOn")}
              required
              error={formState.errors.eol_on?.message}
              className="sm:max-w-56"
            >
              <Input type="date" {...track(register("eol_on", required))} />
            </Field>
          )}
          {values.eol === "approximate" && (
            <div className="flex flex-wrap gap-3">
              <Field
                label={t("products.endOfLifeFrom")}
                required
                error={formState.errors.eol_from?.message}
                className="flex-[1_1_10rem] sm:max-w-56"
              >
                <Input type="date" {...track(register("eol_from", required))} />
              </Field>
              <Field
                label={t("products.endOfLifeTo")}
                required
                error={formState.errors.eol_to?.message}
                className="flex-[1_1_10rem] sm:max-w-56"
              >
                <Input
                  type="date"
                  {...track(register("eol_to", {
                    ...required,
                    validate: (to, all) =>
                      !all.eol_from || to >= all.eol_from || t("products.dateOrder"),
                  }))}
                />
              </Field>
            </div>
          )}
        </fieldset>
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
          cancelTo={product ? `/products/${product.id}` : "/products"}
          saveLabel={product ? t("records.saveChanges") : t("products.add")}
        />
      </form>
    </Card>
  );
}

/* ------------------------------------------------------------------ slots */

function useSlots(productId: string) {
  return useQuery({
    // Archived slots too: the next position counts them, and the toggle shows them.
    queryKey: recordKeys.slots(productId, true),
    queryFn: () =>
      listAll<ProductSlot>(
        (query) => records.productSlots.list({ ...query, product_id: productId }),
        true,
      ),
  });
}

/** A product's slots: what the model can physically take, one row per bay,
 *  port or socket. Added, renamed, corrected and archived here. */
function ProductSlots({ product }: { product: Product }) {
  const { t } = useTranslation();
  const { data: slots, error } = useSlots(product.id);
  const [includeArchived, setIncludeArchived] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const shown = slots?.filter((slot) => includeArchived || !slot.archived_at);
  // A new slot goes after every slot, archived ones included, so its position
  // needs the slots read whole: until then it is unknown, not 0 (rule 6), and
  // no slot can be added. A later read that fails keeps the last complete one,
  // and with it the add form and its draft.
  const next =
    slots === undefined ? null : Math.max(0, ...slots.map((slot) => slot.sort_order + 1));
  return (
    <Card title={t("slots.title")} description={t("slots.description")} level={2}>
      <div className="space-y-3">
        <ErrorBanner message={error ? refusalMessage(error) : null} />
        <label className="flex items-center gap-2 text-sm text-text">
          <input
            type="checkbox"
            className="size-4"
            checked={includeArchived}
            onChange={(event) => setIncludeArchived(event.target.checked)}
          />
          {t("slots.showArchived")}
        </label>
        {shown === undefined ? (
          error ? null : (
            <p className="text-sm text-muted">{t("common.loading")}</p>
          )
        ) : shown.length === 0 ? (
          <p className="text-sm text-muted">{t("slots.empty")}</p>
        ) : (
          <ul data-testid="slot-list" className="divide-y divide-rule rounded-md border border-border">
            {shown.map((slot) =>
              editing === slot.id ? (
                <li key={slot.id} className="px-3.5 py-3">
                  <SlotForm product={product} slot={slot} onDone={() => setEditing(null)} />
                </li>
              ) : (
                <SlotRow key={slot.id} slot={slot} onEdit={() => setEditing(slot.id)} />
              ),
            )}
          </ul>
        )}
        {!product.archived_at && editing === null && next !== null && (
          <div className="border-t border-rule pt-3">
            <h3 className="mb-2 text-sm font-semibold text-text">{t("slots.add")}</h3>
            <SlotForm product={product} slot={null} next={next} onDone={() => undefined} />
          </div>
        )}
      </div>
    </Card>
  );
}

function SlotRow({ slot, onEdit }: { slot: ProductSlot; onEdit: () => void }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const archived = slot.archived_at !== null;
  const toggle = useMutation({
    mutationFn: () => records.productSlots.update(slot.id, { archived: !archived }),
    onMutate: () => setFailure(null),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: [...recordKeys.all("productSlots"), slot.product_id] }),
    onError: (err) => setFailure(refusalMessage(err)),
  });
  return (
    <li data-testid="slot-row" className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2.5">
      <div className="min-w-0 flex-[1_1_12rem]">
        <div className={`font-mono text-sm wrap-anywhere ${archived ? "text-muted" : "text-text"}`}>
          {slot.name}
        </div>
        <div className="text-xs text-muted">
          {slot.slot_type ? (
            t("slots.typed", { type: slot.slot_type })
          ) : (
            t("slots.untyped")
          )}
        </div>
        {failure && <div className="mt-1 text-xs text-danger">{failure}</div>}
      </div>
      {archived && <Chip>{t("list.archived")}</Chip>}
      <div className="flex shrink-0 gap-2">
        {!archived && (
          <Button type="button" variant="secondary" onClick={onEdit}>
            {t("records.edit")}
          </Button>
        )}
        <Button type="button" variant="secondary" pending={toggle.isPending} onClick={() => toggle.mutate()}>
          {archived ? t("records.restore") : t("records.archive")}
        </Button>
      </div>
    </li>
  );
}

interface SlotValues {
  name: string;
  slot_type: string;
  reason: string;
}

/** Add a slot (`slot` null), or edit one in place. A new slot goes after the
 *  others, so slots read in the order they were added. */
function SlotForm({
  product,
  slot: opened,
  next,
  onDone,
}: {
  product: Product;
  slot: ProductSlot | null;
  /** Where a new slot goes; an edit keeps its own position. */
  next?: number;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const slot = useOpenedAs(opened);
  const isShown = useIsShown();
  const [failure, setFailure] = useState<string | null>(null);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  const { register, handleSubmit, watch, reset, formState } = useForm<SlotValues>({
    defaultValues: { name: slot?.name ?? "", slot_type: slot?.slot_type ?? "", reason: "" },
  });
  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const after = { name: stored(values.name), slot_type: stored(values.slot_type) };
  const plan = slot ? planEdit(slot, after, nameChange ?? "rename", { changed, rendered, now: values }) : null;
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
      if (slot && plan) {
        if (Object.keys(plan.body).length > 0) {
          const body = corrections.length ? { ...plan.body, reason: reasonText(form.reason) } : plan.body;
          await records.productSlots.update(slot.id, body);
        }
      } else if (next !== undefined) {
        await records.productSlots.create({
          name: after.name ?? "",
          product_id: product.id,
          slot_type: after.slot_type,
          sort_order: next,
        });
        reset();
      }
      await queryClient.invalidateQueries({
        queryKey: [...recordKeys.all("productSlots"), product.id],
      });
      // Closing this editor once another is open would close that one instead.
      if (isShown()) onDone();
    } catch (err) {
      setFailure(refusalMessage(err));
    }
  });

  return (
    <form onSubmit={onSubmit} className="space-y-3" noValidate>
      <div className="flex flex-wrap gap-3">
        <div className="min-w-0 flex-[1_1_12rem]">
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
        </div>
        <Field label={t("fieldName.slot_type")} hint={t("slots.typeHint")} className="min-w-0 flex-[1_1_12rem]">
          <Input autoComplete="off" spellCheck={false} className="font-mono" {...track(register("slot_type"))} />
        </Field>
      </div>
      <CorrectionReason
        corrections={corrections}
        registration={register("reason", reasonRules(corrections))}
        error={formState.errors.reason?.message}
      />
      <ErrorBanner message={failure} />
      <div className="flex flex-wrap gap-2">
        <Button type="submit" pending={formState.isSubmitting}>
          {slot ? t("records.saveChanges") : t("slots.addButton")}
        </Button>
        {slot && (
          <Button type="button" variant="secondary" onClick={onDone}>
            {t("records.cancel")}
          </Button>
        )}
      </div>
    </form>
  );
}
