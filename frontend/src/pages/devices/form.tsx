import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { items, listAll, records } from "../../api/client";
import {
  ITEM_CONDITIONS,
  ITEM_FORMS,
  WRITABLE_STAGES,
  type Category,
  type ItemCreate,
  type ItemDetail,
  type ItemForm,
  type Person,
  type Place,
  type Product,
  type TagSettings,
} from "../../api/types";
import { formLabel } from "../../components/purchases/text";
import { Button, Card, Field, Input, Select, Textarea } from "../../components/ui";
import { dayChoice, dayDraft, dayErrors, type DayDraft } from "../../lib/acquisitions";
import { dayBody, dayOf, entryOf, entryPath, isSystem, nextTag, tagsInUse, unitCount } from "../../lib/items";
import { ITEM_IDENTITY_FIELDS, placePaths, planEdit, stored, type NameChange } from "../../lib/records";
import { DayFields } from "../orders/LinesEditor";
import { errorText } from "../orders/data";
import {
  reasonRules,
  reasonText,
  useFormInput,
  useNavigateWhileShown,
  useOpenedAs,
  useRecordRows,
} from "../records/data";
import { CorrectionReason, ErrorBanner, NameChangeChoice, RecordHeading } from "../records/shared";
import { answerLost, itemRefusal, itemsChanged, useItem, useTagSettings } from "./data";
import { conditionText, stageText } from "./labels";
import { OutcomeUnknown } from "./shared";

/** Adding and editing an item, in every form (#264, on #259's routes). Adding
 *  starts from the kind of thing it is (brief → *Everyday experience*: only
 *  identity and placement are needed at first) and always offers every kind,
 *  so an entry hidden from the menu never stops something being recorded.
 *
 *  An edit sends only what the person changed (the edit-form rule, #263): a
 *  changed name asks whether it is a new name or a correction, and changing or
 *  clearing a recorded serial or product asks for a reason. The tag field
 *  follows the tag setting (`docs/design.md` → *Asset tags*): shown where the
 *  kind uses tags, read-only where it does not and a tag was recorded, absent
 *  otherwise. Owner and primary assignee are set when the item is recorded;
 *  changing them is a transfer, which is M1c's. */

const DEFAULT_STAGE: Record<ItemForm, string> = {
  device: "in_service",
  assembly: "building",
  part: "in_hand",
  accessory: "in_service",
  expansion: "in_service",
};

const NO_DAY: DayDraft = { mode: "unknown", on: "", from: "", to: "" };

interface Values {
  form: ItemForm;
  name: string;
  serial: string;
  product_id: string;
  category_id: string;
  unit_count: string;
  stage: string;
  condition: string;
  last_verified_on: string;
  asset_tag: string;
  owner_id: string;
  assignee: string;
  place_id: string;
  position: string;
  notes: string;
  reason: string;
}

function useChoices() {
  const people = useRecordRows<Person>("people", false);
  const places = useRecordRows<Place>("places", false);
  const products = useRecordRows<Product>("products", false);
  const categories = useQuery({
    queryKey: ["records", "categories", "list", false],
    queryFn: () => listAll<Category>(records.categories.list, false),
  });
  const tags = useTagSettings();
  const failed = people.error ?? places.error ?? products.error ?? categories.error ?? tags.error;
  const ready = people.data && places.data && products.data && categories.data && tags.data;
  return {
    failed,
    ready: ready
      ? { people: people.data!, places: places.data!, products: products.data!, categories: categories.data!, tags: tags.data! }
      : null,
  };
}

type Choices = NonNullable<ReturnType<typeof useChoices>["ready"]>;

export function ItemFormPage({ editing }: { editing: boolean }) {
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const item = useItem(editing ? id : "");
  const choices = useChoices();
  const requested = params.get("form");
  const form = (ITEM_FORMS as readonly string[]).includes(requested ?? "") ? (requested as ItemForm) : "device";
  const back = editing
    ? { to: `/items/${id}`, label: item.data?.name ?? t("devices.one") }
    : { to: entryPath(entryOf(form)), label: t(`deviceLists.${entryOf(form)}.title`) };
  const failed = item.error ?? choices.failed;
  const ready = choices.ready && (!editing || item.data);
  return (
    <div className="space-y-5">
      <RecordHeading back={back} title={editing ? t("devices.editTitle") : t("devices.add")} />
      {!ready ? (
        failed ? (
          <ErrorBanner message={itemRefusal(failed)} />
        ) : (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        )
      ) : (
        // One form per record and kind: moving to another (Back, a link) starts a
        // new form, and a save still on its way from the old one takes nobody
        // anywhere (`useNavigateWhileShown`).
        <ItemForm_
          key={editing ? id : `new-${form}`}
          item={editing ? (item.data ?? null) : null}
          form={form}
          choices={choices.ready!}
        />
      )}
    </div>
  );
}

/** Where tags stand for this kind of item: used (a field), or not used (a
 *  recorded tag read-only, else nothing). The section is the item's own; a new
 *  item goes into Devices, which is the only section a new item can have here. */
function tagRule(form: ItemForm, categoryId: string, sectionId: string | null, choices: Choices): boolean {
  const category = choices.categories.find((row) => row.id === categoryId) ?? null;
  const sections = choices.tags.sections;
  const section = sectionId
    ? (sections.find((row) => row.section_id === sectionId) ?? null)
    : category
      ? (sections.find((row) => row.section_id === category.section_id) ?? null)
      : sections.length === 1
        ? sections[0]
        : null;
  return tagsInUse(form, category, section, choices.tags);
}

function ItemForm_({ item: opened, form: requestedForm, choices }: { item: ItemDetail | null; form: ItemForm; choices: Choices }) {
  const { t } = useTranslation();
  const navigate = useNavigateWhileShown();
  const queryClient = useQueryClient();
  const item = useOpenedAs(opened);
  const [failure, setFailure] = useState<string | null>(null);
  const [unknown, setUnknown] = useState(false);
  const [nameChange, setNameChange] = useState<NameChange | null>(null);
  const [nameChangeError, setNameChangeError] = useState<string | undefined>();
  // Whether the person chose the category: they changed the category control
  // themselves on this form, to a category or to "No category". Until then a
  // new item's category follows its product's default (none without a product
  // or a default). An edit never follows a default: the server applies one
  // only on a create, so an edit's category is the item's until changed.
  const [categoryChosen, setCategoryChosen] = useState(false);
  const [purchase, setPurchase] = useState<DayDraft>(() =>
    item ? dayDraft(dayOf(item.original_purchase_on, item.original_purchase_on_latest, item.original_purchase_precision)) : NO_DAY,
  );
  const [made, setMade] = useState<DayDraft>(() =>
    item ? dayDraft(dayOf(item.manufactured_on, item.manufactured_on_latest, item.manufactured_precision)) : NO_DAY,
  );
  const [submitted, setSubmitted] = useState(false);
  const { register, handleSubmit, watch, formState, setValue } = useForm<Values>({
    defaultValues: {
      form: item?.form ?? requestedForm,
      name: item?.name ?? "",
      serial: item?.serial ?? "",
      product_id: item?.product_id ?? "",
      category_id: item?.category_id ?? "",
      unit_count: String(item?.unit_count ?? 1),
      stage: item?.stage ?? DEFAULT_STAGE[requestedForm],
      condition: item?.condition ?? "unknown",
      last_verified_on: item?.last_verified_on ?? "",
      asset_tag: item?.asset_tag ?? "",
      owner_id: "",
      assignee: "",
      place_id: item?.root_id === item?.id ? (item?.place_id ?? "") : "",
      position: item?.root_id === item?.id ? (item?.position ?? "") : "",
      notes: item?.notes ?? "",
      reason: "",
    },
  });
  const { changed, rendered, track } = useFormInput();
  const values = watch();
  const form = item?.form ?? values.form;
  const assembly = form === "assembly";
  const system = isSystem(form);
  const loose = !item || item.root_id === item.id;
  const usesTags = tagRule(form, values.category_id, item?.section_id ?? null, choices);
  const tagShown = usesTags || Boolean(item?.asset_tag);
  const paths = placePaths(choices.places);
  const placeName = (place: Place) => (paths.get(place.id) ?? [place.name]).join(t("places.pathSeparator"));
  const stages = WRITABLE_STAGES.filter((stage) => stage !== "building" || assembly || item?.stage === "building");

  // What the person changed, as the server would store it.
  const after = {
    name: stored(values.name),
    serial: assembly ? null : stored(values.serial),
    product_id: assembly ? null : values.product_id || null,
    category_id: values.category_id || null,
    unit_count: form === "part" ? (unitCount(values.unit_count) ?? item?.unit_count ?? 1) : 1,
    stage: values.stage,
    condition: values.condition,
    last_verified_on: values.last_verified_on || null,
    notes: stored(values.notes),
    ...(usesTags ? { asset_tag: stored(values.asset_tag) } : {}),
  };
  const plan = item
    ? planEdit(item, after, nameChange ?? "rename", { changed, rendered, now: values }, ITEM_IDENTITY_FIELDS)
    : null;
  // Clearing a recorded name is a correction: there is no new name to give.
  const clearsName = plan?.nameChanged === true && after.name === null;
  const nameChanged = plan?.nameChanged === true && !clearsName;
  const corrections = [...(plan?.corrections ?? []), ...(clearsName && nameChange !== "correct" ? ["name"] : [])];

  const unitsBad = form === "part" && unitCount(values.unit_count) === null;
  const dateErrors = {
    purchase: dayErrors(purchase),
    made: dayErrors(made),
  };
  const dateMessages = (errors: ReturnType<typeof dayErrors>) =>
    submitted ? { on: errorText(errors.on), from: errorText(errors.from), to: errorText(errors.to) } : {};

  const editBody = (): Record<string, unknown> => {
    if (!item || !plan) return {};
    const body: Record<string, unknown> = { ...plan.body };
    if (clearsName) {
      delete body.rename;
      body.name = null;
    }
    if (!assembly) {
      const purchaseNow = dayBody("original_purchase_on", dayChoice(purchase));
      const purchaseWas = dayBody("original_purchase_on", dayOf(item.original_purchase_on, item.original_purchase_on_latest, item.original_purchase_precision));
      if (JSON.stringify(purchaseNow) !== JSON.stringify(purchaseWas)) Object.assign(body, purchaseNow);
      const madeNow = dayBody("manufactured_on", dayChoice(made));
      const madeWas = dayBody("manufactured_on", dayOf(item.manufactured_on, item.manufactured_on_latest, item.manufactured_precision));
      if (JSON.stringify(madeNow) !== JSON.stringify(madeWas)) Object.assign(body, madeNow);
    }
    if (loose && (changed.has("place_id") || changed.has("position"))) {
      const place = values.place_id || null;
      const position = place ? stored(values.position) : null;
      if (place !== (item.place_id ?? null) || position !== (item.position ?? null)) {
        body.place_id = place;
        body.position = position;
      }
    }
    return body;
  };

  const createBody = (): ItemCreate => {
    const body: ItemCreate = {
      form,
      stage: values.stage,
      name: after.name,
      condition: values.condition,
      notes: after.notes,
      category_id: after.category_id,
      ...(after.last_verified_on ? { last_verified_on: after.last_verified_on } : {}),
    };
    if (!assembly) {
      Object.assign(body, {
        serial: after.serial,
        product_id: after.product_id,
        ...dayBody("original_purchase_on", dayChoice(purchase)),
        ...dayBody("manufactured_on", dayChoice(made)),
      });
    }
    if (form === "part") body.unit_count = after.unit_count;
    // Blank follows auto-increment (or no tag when it is off): the field is
    // then left out, as the server reads an omitted tag.
    if (usesTags && after.asset_tag) body.asset_tag = after.asset_tag;
    if (values.owner_id) body.owner_id = values.owner_id;
    if (system && values.assignee) {
      const [kind, key] = values.assignee.split(":");
      if (kind === "person") body.assignee_person_id = key;
      else body.assignee_place_id = key;
    }
    if (values.place_id) {
      body.place_id = values.place_id;
      const position = stored(values.position);
      if (position) body.position = position;
    }
    return body;
  };

  const onSubmit = handleSubmit(async (form_) => {
    setSubmitted(true);
    setFailure(null);
    if (unknown) return;
    if (nameChanged && !nameChange) {
      setNameChangeError(t("records.nameChange.required"));
      return;
    }
    if (!assembly && (Object.keys(dateErrors.purchase).length || Object.keys(dateErrors.made).length)) return;
    if (unitsBad) return;
    try {
      let saved: ItemDetail;
      if (item) {
        const body = editBody();
        if (Object.keys(body).length === 0) {
          navigate(`/items/${item.id}`);
          return;
        }
        saved = await items.update(item.id, corrections.length ? { ...body, reason: reasonText(form_.reason) } : body);
      } else {
        saved = await items.create(createBody());
      }
      await itemsChanged(queryClient, saved);
      navigate(`/items/${saved.id}`);
    } catch (err) {
      if (answerLost(err)) setUnknown(true);
      else setFailure(itemRefusal(err));
    }
  });

  const tags: TagSettings = choices.tags;
  return (
    <form onSubmit={(event) => void onSubmit(event)} className="space-y-5" noValidate data-testid="item-form">
      <Card title={t("records.details")}>
        <div className="space-y-4">
          {item ? (
            <p className="text-sm text-text">
              <span className="text-xs text-muted">{t("devices.facts.form")}: </span>
              {formLabel(item.form)}
            </p>
          ) : (
            <Field label={t("devices.facts.form")} required hint={t(`devices.forms.${form}`)}>
              <Select
                {...register("form", {
                  // A new kind starts at its own stage unless the person chose one.
                  onChange: (event: { target: { value: ItemForm } }) => {
                    if (!formState.dirtyFields.stage) setValue("stage", DEFAULT_STAGE[event.target.value]);
                  },
                })}
              >
                {ITEM_FORMS.map((value) => (
                  <option key={value} value={value}>
                    {formLabel(value)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <div className="space-y-2">
            <Field label={t("fieldName.name")} hint={system ? t("devices.nameHint") : undefined}>
              <Input autoComplete="off" {...track(register("name"))} />
            </Field>
            {(nameChanged || clearsName) && (
              <NameChangeChoice
                value={clearsName ? "correct" : nameChange}
                onChange={(value) => {
                  setNameChange(value);
                  setNameChangeError(undefined);
                }}
                error={nameChangeError}
              />
            )}
          </div>
          {tagShown && (
            <TagField
              usesTags={usesTags}
              item={item}
              form={form}
              hint={
                usesTags && !item
                  ? tags.asset_tag_auto
                    ? t("devices.tag.autoHint", { tag: nextTag(tags) })
                    : t("devices.tag.manualHint")
                  : undefined
              }
              registration={track(register("asset_tag"))}
            />
          )}
          {!assembly && (
            <div className="flex flex-wrap gap-3">
              <Field label={t("fieldName.product_id")} className="min-w-0 flex-[1_1_14rem]">
                <Select
                  {...track(
                    register("product_id", {
                      // A new item takes its product's default category unless the
                      // person chose one (`categoryChosen`). It is filled in here, so
                      // what is shown is what is sent: the category is always sent on
                      // a create, null for none, and the server never fills in one the
                      // form hid.
                      onChange: (event: { target: { value: string } }) => {
                        if (item || categoryChosen) return;
                        const product = choices.products.find((row) => row.id === event.target.value);
                        const fallback = product?.default_category_id ?? "";
                        setValue("category_id", choices.categories.some((row) => row.id === fallback) ? fallback : "");
                      },
                    }),
                  )}
                >
                  <option value="">{t("devices.noProduct")}</option>
                  {choices.products.map((product) => (
                    <option key={product.id} value={product.id}>
                      {product.name}
                    </option>
                  ))}
                  {item?.product_id && !choices.products.some((row) => row.id === item.product_id) && (
                    <option value={item.product_id}>{t("devices.archivedProduct")}</option>
                  )}
                </Select>
              </Field>
              <Field label={t("fieldName.serial")} className="min-w-0 flex-[1_1_14rem]">
                <Input autoComplete="off" spellCheck={false} className="font-mono" {...track(register("serial"))} />
              </Field>
            </div>
          )}
          {assembly && <p className="text-xs text-muted">{t("devices.assemblyHint")}</p>}
          <div className="flex flex-wrap gap-3">
            <Field label={t("devices.facts.stage")} className="min-w-0 flex-[1_1_12rem]">
              <Select {...track(register("stage"))}>
                {stages.map((stage) => (
                  <option key={stage} value={stage}>
                    {stageText(stage)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label={t("fieldName.condition")} className="min-w-0 flex-[1_1_12rem]">
              <Select {...track(register("condition"))}>
                {ITEM_CONDITIONS.map((condition) => (
                  <option key={condition} value={condition}>
                    {conditionText(condition)}
                  </option>
                ))}
              </Select>
            </Field>
            {form === "part" && (
              <Field
                label={t("devices.facts.units")}
                hint={t("devices.unitsHint")}
                error={submitted && unitsBad ? t("devices.unitsRule") : undefined}
                className="min-w-0 flex-[1_1_8rem]"
              >
                <Input type="number" min={1} step={1} inputMode="numeric" {...track(register("unit_count"))} />
              </Field>
            )}
          </div>
          {choices.categories.length > 0 && (
            <Field label={t("devices.facts.category")}>
              <Select {...track(register("category_id", { onChange: () => setCategoryChosen(true) }))}>
                <option value="">{t("devices.noCategory")}</option>
                {choices.categories.map((category) => (
                  <option key={category.id} value={category.id}>
                    {category.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label={t("devices.facts.lastVerified")} hint={t("devices.verifiedHint")} className="sm:max-w-56">
            <Input type="date" {...track(register("last_verified_on"))} />
          </Field>
          {!assembly && (
            <div className="grid gap-4 sm:grid-cols-2">
              <DayFields legend={t("devices.facts.originalPurchase")} value={purchase} onChange={setPurchase} errors={dateMessages(dateErrors.purchase)} />
              <DayFields legend={t("devices.facts.manufactured")} value={made} onChange={setMade} errors={dateMessages(dateErrors.made)} />
            </div>
          )}
          <Field label={t("fieldName.notes")}>
            <Textarea {...track(register("notes"))} />
          </Field>
        </div>
      </Card>
      <Card title={t("devices.whoAndWhere")}>
        <div className="space-y-4">
          {!item ? (
            <>
              <Field label={t("devices.facts.owner")} hint={t("devices.ownerHint")}>
                <Select {...register("owner_id")}>
                  <option value="">{t("devices.ownerDefault")}</option>
                  {choices.people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </Select>
              </Field>
              {system && (
                <Field label={t("devices.facts.assignee")} hint={t("devices.assigneeHint")}>
                  <Select {...register("assignee")}>
                    <option value="">{t("devices.assigneeDefault")}</option>
                    <optgroup label={t("nav.people")}>
                      {choices.people.map((person) => (
                        <option key={person.id} value={`person:${person.id}`}>
                          {person.name}
                        </option>
                      ))}
                    </optgroup>
                    <optgroup label={t("nav.locations")}>
                      {choices.places.map((place) => (
                        <option key={place.id} value={`place:${place.id}`}>
                          {placeName(place)}
                        </option>
                      ))}
                    </optgroup>
                  </Select>
                </Field>
              )}
            </>
          ) : (
            <p className="text-xs text-muted">{t("devices.transferLater")}</p>
          )}
          {loose ? (
            <div className="flex flex-wrap gap-3">
              <Field label={t("devices.facts.place")} className="min-w-0 flex-[1_1_14rem]">
                <Select {...track(register("place_id"))}>
                  <option value="">{t("devices.noPlace")}</option>
                  {choices.places.map((place) => (
                    <option key={place.id} value={place.id}>
                      {placeName(place)}
                    </option>
                  ))}
                </Select>
              </Field>
              {values.place_id && (
                <Field label={t("devices.remove.position")} className="min-w-0 flex-[1_1_10rem]">
                  <Input autoComplete="off" {...track(register("position"))} />
                </Field>
              )}
            </div>
          ) : (
            <p className="text-xs text-muted">{t("devices.placeFromRoot")}</p>
          )}
        </div>
      </Card>
      <CorrectionReason
        corrections={corrections}
        registration={register("reason", reasonRules(corrections))}
        error={formState.errors.reason?.message}
      />
      {unknown && (
        <OutcomeUnknown
          message={item ? t("devices.uncertainEdit") : t("devices.uncertainCreate")}
          to={item ? `/items/${item.id}` : entryPath(entryOf(form))}
          linkText={t("devices.openNewTab")}
        />
      )}
      <ErrorBanner message={failure} />
      <div className="flex flex-wrap gap-2">
        {!unknown && (
          <Button type="submit" pending={formState.isSubmitting}>
            {formState.isSubmitting ? t("records.saving") : item ? t("records.saveChanges") : t("devices.add")}
          </Button>
        )}
        <Link
          to={item ? `/items/${item.id}` : entryPath(entryOf(form))}
          className="inline-flex items-center rounded-sm px-3 py-1.5 text-sm font-medium text-muted hover:bg-chip hover:text-text"
        >
          {t("records.cancel")}
        </Link>
      </div>
    </form>
  );
}

function TagField({
  usesTags,
  item,
  form,
  hint,
  registration,
}: {
  usesTags: boolean;
  item: ItemDetail | null;
  form: ItemForm;
  hint?: string;
  registration: ReturnType<ReturnType<typeof useFormInput>["track"]>;
}) {
  const { t } = useTranslation();
  if (!usesTags) {
    // A recorded tag on a kind that does not use tags: still shown, read-only,
    // with where to switch tags on (`docs/design.md` → *Asset tags*).
    return (
      <div className="space-y-1" data-testid="tag-read-only">
        <span className="block text-xs font-medium text-muted">{t("devices.tag.label")}</span>
        <span className="font-mono text-sm text-text">{item?.asset_tag}</span>
        <p className="text-xs text-muted">
          {t("devices.tag.offFor", { kind: formLabel(form) })}{" "}
          <Link to="/settings/tags" className="text-accent hover:underline">
            {t("devices.tag.whereToSwitch")}
          </Link>
        </p>
      </div>
    );
  }
  return (
    <Field label={t("devices.tag.label")} hint={hint ?? (item?.asset_tag ? t("devices.tag.editHint") : undefined)} className="sm:max-w-72">
      <Input autoComplete="off" spellCheck={false} className="font-mono" {...registration} />
    </Field>
  );
}
