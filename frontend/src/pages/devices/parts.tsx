import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { itemKeys, items } from "../../api/client";
import type { ItemRow, ItemSlot, Place, TreeNode } from "../../api/types";
import { formLabel, itemText } from "../../components/purchases/text";
import { Button, Card, Chip, EmptyState, ErrorBanner, Field, Input, Select } from "../../components/ui";
import { dayChoice, dayErrors, type DayDraft } from "../../lib/acquisitions";
import { nodeAndBelow, occurrence, takesParts, treeRows, type TreeRow } from "../../lib/items";
import { placePaths } from "../../lib/records";
import { DayFields } from "../orders/LinesEditor";
import { errorText } from "../orders/data";
import { useIsShown, useRecordRows } from "../records/data";
import { answerLost, itemRefusal, itemsChanged, useNodeDetails, useSlotsOf, useTree } from "./data";
import { ItemSearchPicker } from "./picker";
import { rowName } from "./labels";
import { OutcomeUnknown } from "./shared";

/** The Parts tab (`docs/design.md` → *System page: Parts tab*): the
 *  containment tree as recorded, one row per item indented under the item it
 *  is installed in, each item's free slots beside it, and Install, Move and
 *  Remove. The tree comes from `GET /items/{id}/tree` and nothing in it is
 *  inferred: a part installed with no slot has none, and a slot belongs to the
 *  item it is on.
 *
 *  Not drawn yet: the cost column and the hardware total (M1d's totals), the
 *  coverage column (M1c), the layout view and "show removed parts" (M1c). */

const NO_DATE: DayDraft = { mode: "unknown", on: "", from: "", to: "" };

function nodeName(node: Pick<TreeNode, "name" | "form">): string {
  return itemText({ name: node.name, form: node.form });
}

/** A date's errors in words, only for the fields that have one: an empty
 *  object is a date that may be sent. */
function dateError(draft: DayDraft): Partial<Record<"on" | "from" | "to", string>> {
  const errors = dayErrors(draft);
  const out: Partial<Record<"on" | "from" | "to", string>> = {};
  for (const field of ["on", "from", "to"] as const) {
    const text = errorText(errors[field]);
    if (text) out[field] = text;
  }
  return out;
}

/** A write's three outcomes, shared by Install, Move and Remove: saved,
 *  refused (said beside the button), or unknown (said, and never sent again). */
function useAction(onDone: () => void) {
  const queryClient = useQueryClient();
  // An answer that returns after the person closed this form, or opened
  // another in its place, refreshes the cache and touches nothing on screen.
  const isShown = useIsShown();
  const [pending, setPending] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [unknown, setUnknown] = useState(false);
  const run = async (send: () => Promise<unknown>) => {
    if (pending || unknown) return;
    setPending(true);
    setRefusal(null);
    try {
      await send();
      await itemsChanged(queryClient);
      if (isShown()) onDone();
    } catch (error) {
      if (answerLost(error)) {
        setUnknown(true);
        // What the page shows may be stale either way: read it again.
        void itemsChanged(queryClient);
      } else setRefusal(itemRefusal(error));
    } finally {
      setPending(false);
    }
  };
  return { pending, refusal, unknown, run };
}

/** The slots a part can go into on a parent: its free ones when the tree is
 *  known, else every present slot (the service refuses an occupied one). */
function SlotSelect({
  slots,
  value,
  onChange,
}: {
  slots: ItemSlot[] | undefined;
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <Field label={t("devices.install.slot")} hint={slots && slots.length === 0 ? t("devices.install.noSlots") : undefined}>
      <Select value={value} onChange={(event) => onChange(event.target.value)} disabled={!slots}>
        <option value="">{t("devices.install.noSlot")}</option>
        {slots?.map((slot) => (
          <option key={slot.id} value={slot.id}>
            {slot.name}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** Where a part goes: an item in this tree, or another found by search. */
function ParentChoice({
  nodes,
  exclude,
  value,
  onChange,
  outside,
  onOutside,
}: {
  nodes: readonly TreeNode[];
  exclude: ReadonlySet<string>;
  value: string;
  onChange: (value: string) => void;
  outside: ItemRow | null;
  onOutside: (row: ItemRow | null) => void;
}) {
  const { t } = useTranslation();
  const choices = nodes.filter((node) => takesParts(node.form) && !exclude.has(node.item_id));
  return (
    <div className="space-y-3">
      {!outside && choices.length > 0 && (
        <Field label={t("devices.install.parent")}>
          <Select value={value} onChange={(event) => onChange(event.target.value)}>
            {choices.map((node) => (
              <option key={node.item_id} value={node.item_id}>
                {"\u2003".repeat(node.depth)}
                {nodeName(node)}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <ItemSearchPicker
        label={t("devices.install.elsewhere")}
        hint={t("devices.install.elsewhereHint")}
        query={{}}
        chosen={outside}
        onChoose={onOutside}
      />
    </div>
  );
}

/** The free slots of a parent as the tree shows them, or every slot of one
 *  found by search. */
function useParentSlots(parent: string, tree: readonly TreeNode[], free: ReadonlyMap<string, ItemSlot[] | null>) {
  const inTree = tree.some((node) => node.item_id === parent);
  const read = useQuery({
    queryKey: itemKeys.slots(parent),
    queryFn: () => items.slots(parent),
    enabled: parent !== "" && !inTree,
  });
  if (parent === "") return undefined;
  return inTree ? (free.get(parent) ?? undefined) : read.data;
}

export function InstallForm({
  tree,
  free,
  parent: initialParent,
  slot: initialSlot,
  part: fixedPart,
  onClose,
}: {
  tree: readonly TreeNode[];
  free: ReadonlyMap<string, ItemSlot[] | null>;
  parent: string;
  slot?: string;
  /** The part, when the form is opened from the part's own page. */
  part?: ItemRow | null;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [part, setPart] = useState<ItemRow | null>(fixedPart ?? null);
  const [parent, setParent] = useState(initialParent);
  const [outside, setOutside] = useState<ItemRow | null>(null);
  const [slot, setSlot] = useState(initialSlot ?? "");
  const [date, setDate] = useState<DayDraft>(NO_DATE);
  const [submitted, setSubmitted] = useState(false);
  const action = useAction(onClose);
  const target = outside?.id ?? parent;
  const slots = useParentSlots(target, tree, free);
  const errors = dateError(date);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (!part || !target || Object.keys(errors).length > 0) return;
    void action.run(() =>
      items.install(part.id, { parent_item_id: target, slot_id: slot || null, ...occurrence(dayChoice(date)) }),
    );
  };
  return (
    <Card title={t("devices.install.title")}>
      <form onSubmit={submit} className="space-y-4" noValidate data-testid="install-form">
        {fixedPart ? (
          <p className="text-sm text-text">{t("devices.install.thisPart", { part: rowName(fixedPart) })}</p>
        ) : (
          <ItemSearchPicker
            label={t("devices.install.part")}
            hint={t("devices.install.partHint")}
            query={{ entry: "parts", parts: "spare" }}
            chosen={part}
            onChoose={setPart}
            error={submitted && !part ? t("devices.install.partRequired") : undefined}
          />
        )}
        <ParentChoice
          nodes={tree}
          exclude={new Set(part ? [part.id] : [])}
          value={parent}
          onChange={(value) => {
            setParent(value);
            setSlot("");
          }}
          outside={outside}
          onOutside={(row) => {
            setOutside(row);
            setSlot("");
          }}
        />
        {submitted && !target && <p className="text-xs text-danger">{t("devices.install.parentRequired")}</p>}
        <SlotSelect slots={slots} value={slot} onChange={setSlot} />
        <DayFields legend={t("devices.install.when")} value={date} onChange={setDate} errors={submitted ? errors : {}} />
        <ActionFooter action={action} label={t("devices.install.submit")} onClose={onClose} linkTo={part ? `/items/${part.id}` : "/parts"} />
      </form>
    </Card>
  );
}

function ActionFooter({
  action,
  label,
  onClose,
  linkTo,
}: {
  action: ReturnType<typeof useAction>;
  label: string;
  onClose: () => void;
  linkTo: string;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3">
      {action.unknown && (
        <OutcomeUnknown message={t("devices.uncertainAction")} to={linkTo} linkText={t("devices.openNewTab")} />
      )}
      <ErrorBanner message={action.refusal} />
      <div className="flex flex-wrap gap-2">
        {!action.unknown && (
          <Button type="submit" pending={action.pending}>
            {action.pending ? t("records.saving") : label}
          </Button>
        )}
        <Button type="button" variant="secondary" onClick={onClose}>
          {action.unknown ? t("devices.close") : t("records.cancel")}
        </Button>
      </div>
    </div>
  );
}

export function MoveForm({
  part,
  tree,
  free,
  onClose,
}: {
  part: TreeNode;
  tree: readonly TreeNode[];
  free: ReadonlyMap<string, ItemSlot[] | null>;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const below = nodeAndBelow(tree, part.item_id);
  const [parent, setParent] = useState(part.parent_item_id ?? "");
  const [outside, setOutside] = useState<ItemRow | null>(null);
  const [slot, setSlot] = useState("");
  const [date, setDate] = useState<DayDraft>(NO_DATE);
  const [submitted, setSubmitted] = useState(false);
  const action = useAction(onClose);
  const target = outside?.id ?? parent;
  const slots = useParentSlots(target, tree, free);
  const errors = dateError(date);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (!target || Object.keys(errors).length > 0) return;
    void action.run(() =>
      items.move(part.item_id, { parent_item_id: target, slot_id: slot || null, ...occurrence(dayChoice(date)) }),
    );
  };
  return (
    <Card title={t("devices.move.title", { part: nodeName(part) })}>
      <form onSubmit={submit} className="space-y-4" noValidate data-testid="move-form">
        <ParentChoice
          nodes={tree}
          exclude={below}
          value={parent}
          onChange={(value) => {
            setParent(value);
            setSlot("");
          }}
          outside={outside}
          onOutside={(row) => {
            setOutside(row);
            setSlot("");
          }}
        />
        <SlotSelect slots={slots} value={slot} onChange={setSlot} />
        <DayFields legend={t("devices.move.when")} value={date} onChange={setDate} errors={submitted ? errors : {}} />
        <ActionFooter action={action} label={t("devices.move.submit")} onClose={onClose} linkTo={`/items/${part.item_id}`} />
      </form>
    </Card>
  );
}

export function RemoveForm({ part, onClose }: { part: Pick<TreeNode, "item_id" | "name" | "form">; onClose: () => void }) {
  const { t } = useTranslation();
  const places = useRecordRows<Place>("places", false);
  const paths = placePaths(places.data ?? []);
  const [place, setPlace] = useState("");
  const [position, setPosition] = useState("");
  const [date, setDate] = useState<DayDraft>(NO_DATE);
  const [submitted, setSubmitted] = useState(false);
  const action = useAction(onClose);
  const errors = dateError(date);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitted(true);
    if (Object.keys(errors).length > 0) return;
    const at = position.trim();
    void action.run(() =>
      items.remove(part.item_id, {
        ...(place ? { place_id: place, ...(at ? { position: at } : {}) } : {}),
        ...occurrence(dayChoice(date)),
      }),
    );
  };
  return (
    <Card title={t("devices.remove.title", { part: nodeName(part) })}>
      <form onSubmit={submit} className="space-y-4" noValidate data-testid="remove-form">
        <Field label={t("devices.remove.place")} hint={t("devices.remove.placeHint")}>
          <Select value={place} onChange={(event) => setPlace(event.target.value)}>
            <option value="">{t("devices.remove.noPlace")}</option>
            {[...(places.data ?? [])]
              .map((row) => ({ id: row.id, path: (paths.get(row.id) ?? [row.name]).join(t("places.pathSeparator")) }))
              .sort((a, b) => a.path.localeCompare(b.path))
              .map((row) => (
                <option key={row.id} value={row.id}>
                  {row.path}
                </option>
              ))}
          </Select>
        </Field>
        {place && (
          <Field label={t("devices.remove.position")}>
            <Input value={position} autoComplete="off" onChange={(event) => setPosition(event.target.value)} />
          </Field>
        )}
        <DayFields legend={t("devices.remove.when")} value={date} onChange={setDate} errors={submitted ? errors : {}} />
        <ActionFooter action={action} label={t("devices.remove.submit")} onClose={onClose} linkTo={`/items/${part.item_id}`} />
      </form>
    </Card>
  );
}

type Open =
  | { kind: "install"; parent: string; slot?: string }
  | { kind: "move"; node: TreeNode }
  | { kind: "remove"; node: TreeNode }
  | null;

/** The tree of `root` with its free slots and the forms that change it. */
export function PartsTab({ root, opened, onOpened }: { root: string; opened?: boolean; onOpened?: () => void }) {
  const { t } = useTranslation();
  const tree = useTree(root);
  const nodes = tree.data ?? [];
  const holders = nodes.filter((node) => takesParts(node.form)).map((node) => node.item_id);
  const slotQueries = useSlotsOf(holders);
  const slotMap = new Map<string, ItemSlot[] | undefined>(holders.map((id, index) => [id, slotQueries[index]?.data]));
  const details = useNodeDetails(nodes);
  // Each row carries what it is called, so the forms name it the same way.
  const rows = treeRows(nodes, slotMap).map((row) => ({ ...row, name: details.get(row.item_id)?.name ?? row.name }));
  const free = new Map(rows.map((row) => [row.item_id, row.free]));
  const [open, setOpen] = useState<Open>(opened ? { kind: "install", parent: root } : null);
  const close = () => {
    setOpen(null);
    onOpened?.();
  };
  if (tree.error) return <ErrorBanner message={itemRefusal(tree.error)} />;
  if (!tree.data) return <p className="text-sm text-muted">{t("common.loading")}</p>;
  const [top, ...parts] = rows;
  const form =
    open?.kind === "install" ? (
      <InstallForm key={`${open.parent}-${open.slot ?? ""}`} tree={rows} free={free} parent={open.parent} slot={open.slot} onClose={close} />
    ) : open?.kind === "move" ? (
      <MoveForm key={open.node.item_id} part={open.node} tree={rows} free={free} onClose={close} />
    ) : open?.kind === "remove" ? (
      <RemoveForm key={open.node.item_id} part={open.node} onClose={close} />
    ) : null;
  return (
    <div className="space-y-4" data-testid="parts-tab">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted">
          {parts.length === 0 ? t("devices.tree.nothing") : t("devices.tree.count", { count: parts.length })}
        </p>
        {!open && (
          <Button type="button" onClick={() => setOpen({ kind: "install", parent: root })}>
            {t("devices.install.open")}
          </Button>
        )}
      </div>
      {form}
      <ul data-testid="tree" className="divide-y divide-rule overflow-hidden rounded-md border border-border bg-surface">
        <FreeSlots row={top} depth={0} onInstall={(slot) => setOpen({ kind: "install", parent: root, slot })} />
        {top.noSlots && (
          <li className="px-3.5 py-2 text-xs text-muted">{t("devices.tree.noSlotsOwn")}</li>
        )}
        {parts.map((row) => (
          <TreeLine
            key={row.item_id}
            row={row}
            serial={details.get(row.item_id)?.serial ?? null}
            onMove={() => setOpen({ kind: "move", node: row })}
            onRemove={() => setOpen({ kind: "remove", node: row })}
            onInstall={(slot) => setOpen({ kind: "install", parent: row.item_id, slot })}
          />
        ))}
        {parts.length === 0 && !top.free?.length && (
          <li className="px-3.5 py-3">
            <EmptyState>{t("devices.tree.empty")}</EmptyState>
          </li>
        )}
      </ul>
    </div>
  );
}

function indent(depth: number) {
  return { paddingInlineStart: `${0.875 + depth * 1.25}rem` };
}

function TreeLine({
  row,
  serial,
  onMove,
  onRemove,
  onInstall,
}: {
  row: TreeRow;
  serial: string | null;
  onMove: () => void;
  onRemove: () => void;
  onInstall: (slot: string) => void;
}) {
  const { t } = useTranslation();
  const depth = row.depth - 1;
  return (
    <>
      <li data-testid="tree-row" data-depth={row.depth} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 pe-3.5" style={indent(depth)}>
        <span className="min-w-0 flex-[1_1_12rem]">
          <Link to={`/items/${row.item_id}`} className="text-sm font-medium text-text hover:underline">
            {nodeName(row)}
          </Link>
          {row.form !== "part" && <Chip className="ms-2">{formLabel(row.form)}</Chip>}
          <span className="mt-0.5 block text-xs text-muted">
            {row.slot ? (
              <span className="font-mono" data-testid="tree-slot">
                {row.slot}
              </span>
            ) : (
              t("devices.tree.noSlot")
            )}
            {serial && (
              <>
                {t("common.dotSeparator")}
                <span className="font-mono">{serial}</span>
              </>
            )}
          </span>
        </span>
        <span className="flex shrink-0 gap-1">
          <Button type="button" variant="secondary" onClick={onMove} aria-label={t("devices.move.labelFor", { part: nodeName(row) })}>
            {t("devices.move.open")}
          </Button>
          <Button type="button" variant="secondary" onClick={onRemove} aria-label={t("devices.remove.labelFor", { part: nodeName(row) })}>
            {t("devices.remove.open")}
          </Button>
        </span>
      </li>
      <FreeSlots row={row} depth={depth + 1} onInstall={onInstall} />
    </>
  );
}

function FreeSlots({ row, depth, onInstall }: { row: TreeRow; depth: number; onInstall: (slot: string) => void }) {
  const { t } = useTranslation();
  return (
    <>
      {row.free?.map((slot) => (
        <li key={slot.id} data-testid="free-slot" className="flex flex-wrap items-center gap-x-3 py-2 pe-3.5 text-sm" style={indent(depth)}>
          <span className="min-w-0 flex-1 text-muted">
            <span className="font-mono text-text">{slot.name}</span>
            {t("common.dotSeparator")}
            {t("devices.tree.free")}
          </span>
          <Button
            type="button"
            variant="secondary"
            onClick={() => onInstall(slot.id)}
            aria-label={t("devices.tree.installInto", { slot: slot.name, item: nodeName(row) })}
          >
            {t("devices.tree.installHere")}
          </Button>
        </li>
      ))}
    </>
  );
}
