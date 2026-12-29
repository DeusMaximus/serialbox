import { useQuery } from "@tanstack/react-query";
import { Pencil, Plus } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { listAll, records } from "../../api/client";
import type { Category, ItemDetail, ItemSlot, Person, Place, Product, TreeNode } from "../../api/types";
import { ItemCost, PurchasesTab, usePurchases } from "../../components/purchases";
import { formLabel, itemText } from "../../components/purchases/text";
import { ButtonLink, Button, Chip } from "../../components/ui";
import { formatDate } from "../../lib/format";
import { entryOf, entryPath, isSystem, takesParts, treeRows } from "../../lib/items";
import { usePresentationVersion } from "../../lib/presentation";
import { placePaths } from "../../lib/records";
import i18n from "../../i18n";
import { useRecordRows } from "../records/data";
import { ErrorBanner, Facts, RecordHeading } from "../records/shared";
import { itemRefusal, useEvents, useItem, useNodeDetails, useTree, useSlotsOf } from "./data";
import { HistoryList, HistoryTab } from "./history";
import { conditionText, dayText, itemName, stageText } from "./labels";
import { InstallForm, MoveForm, PartsTab, RemoveForm } from "./parts";
import { AssetTag, Tabs, type TabSpec } from "./shared";

/** The item page and the system page (#264). One record, one page (rule 13): a
 *  complete device or an assembly is a system, with its parts under the Parts
 *  tab; a part, an accessory and an expansion have the same page with the
 *  facts their form has. A part's page also says where it is installed and
 *  offers Move and Remove there.
 *
 *  Tabs show what exists now: Overview, Parts (anything that takes parts),
 *  Purchases (only for a principal who may see costs, rule 11) and History.
 *  Used with, Coverage and Files come with the slices that fill them, and no
 *  card or total stands in for them before then. */

function useNames() {
  const people = useRecordRows<Person>("people", true);
  const places = useRecordRows<Place>("places", true);
  const products = useRecordRows<Product>("products", true);
  const categories = useQuery({
    queryKey: ["records", "categories", "list", true],
    queryFn: () => listAll<Category>(records.categories.list, true),
  });
  const paths = placePaths(places.data ?? []);
  return {
    person: (id: string | null | undefined) => people.data?.find((row) => row.id === id) ?? null,
    place: (id: string | null | undefined) =>
      id ? { id, path: (paths.get(id) ?? []).join(i18n.t("places.pathSeparator")) || null } : null,
    product: (id: string | null | undefined) => products.data?.find((row) => row.id === id) ?? null,
    category: (id: string | null | undefined) => categories.data?.find((row) => row.id === id) ?? null,
    ready: people.data !== undefined && places.data !== undefined && products.data !== undefined,
  };
}

const TAB_IDS = ["overview", "parts", "purchases", "history"] as const;
type TabId = (typeof TAB_IDS)[number];

export function ItemPage() {
  usePresentationVersion();
  const { t } = useTranslation();
  const { id = "" } = useParams();
  const { data: item, error } = useItem(id);
  if (!item) {
    return (
      <div className="space-y-4">
        <RecordHeading back={{ to: "/systems", label: t("nav.systems") }} title={t("devices.one")} />
        {error ? <ErrorBanner message={itemRefusal(error)} /> : <p className="text-sm text-muted">{t("common.loading")}</p>}
      </div>
    );
  }
  return <ItemView key={item.id} item={item} />;
}

function ItemView({ item }: { item: ItemDetail }) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const requested = params.get("tab") as TabId | null;
  const system = isSystem(item.form);
  const holder = takesParts(item.form);
  const tree = useTree(holder ? item.id : "");
  const purchaseIds = holder ? (tree.data ?? []).map((node) => node.item_id) : [item.id];
  const purchases = usePurchases(holder && !tree.data ? [] : purchaseIds);
  // A system and an expansion always show their parts. A part shows them only
  // when it has slots or something installed in it: a drive has no Parts tab
  // (brief → *What may go in what*: no slots, no installed-parts panel).
  const [ownSlots] = useSlotsOf(item.form === "part" ? [item.id] : []);
  const partsHeld =
    holder && (item.form !== "part" || (ownSlots?.data?.length ?? 0) > 0 || (tree.data?.length ?? 0) > 1);
  // Once shown, the tab stays for this visit: removing a part's last child
  // must not take the tab, and an open form's warning, away with it.
  const [partsSeen, setPartsSeen] = useState(false);
  if (partsHeld && !partsSeen) setPartsSeen(true);
  const partsShown = partsHeld || partsSeen;
  const events = useEvents(item.id);
  const eventCount = events.data
    ? events.data.pages.at(-1)?.has_more
      ? null
      : events.data.pages.reduce((sum, page) => sum + page.items.length, 0)
    : undefined;
  const tabs: TabSpec[] = [
    { id: "overview", label: t("devices.tabs.overview") },
    ...(partsShown ? [{ id: "parts", label: t("devices.tabs.parts"), count: tree.data ? tree.data.length - 1 : undefined }] : []),
    ...(purchases.hidden ? [] : [{ id: "purchases", label: t("devices.tabs.purchases"), count: purchases.loading ? undefined : purchases.count }]),
    { id: "history", label: t("devices.tabs.history"), count: eventCount },
  ];
  const current = tabs.some((tab) => tab.id === requested) ? (requested as TabId) : "overview";
  const [installing, setInstalling] = useState(params.get("install") === "1");
  const setTab = (tab: string) => {
    const next = new URLSearchParams(params);
    if (tab === "overview") next.delete("tab");
    else next.set("tab", tab);
    next.delete("install");
    setParams(next, { replace: true });
  };
  const back = { to: entryPath(entryOf(item.form)), label: t(`deviceLists.${entryOf(item.form)}.title`) };
  const names = useNames();
  const product = names.product(item.product_id);
  return (
    <div className="space-y-5">
      <RecordHeading
        back={back}
        title={itemName({ name: item.name, form: item.form, product: product?.name ?? null, asset_tag: item.asset_tag ?? null })}
        chips={
          <>
            {item.asset_tag && (item.name || product) && <AssetTag tag={item.asset_tag} />}
            <Chip>{stageText(item.stage)}</Chip>
            {(item.condition === "failed" || item.condition === "degraded") && <Chip>{conditionText(item.condition)}</Chip>}
          </>
        }
        actions={
          <>
            {partsShown && (
              <Button
                type="button"
                onClick={() => {
                  setInstalling(true);
                  setTab("parts");
                }}
              >
                <Plus aria-hidden className="size-4" />
                {t("devices.install.open")}
              </Button>
            )}
            <ButtonLink to={`/items/${item.id}/edit`} variant="secondary">
              <Pencil aria-hidden className="size-4" />
              {t("records.edit")}
            </ButtonLink>
          </>
        }
      />
      <p className="-mt-2 text-sm text-muted" data-testid="item-description">
        {[formLabel(item.form), product?.name, item.unit_count > 1 ? t("devices.kit", { count: item.unit_count }) : null]
          .filter(Boolean)
          .join(t("common.dotSeparator"))}
      </p>
      {system && <SystemFacts item={item} names={names} />}
      <Tabs tabs={tabs} current={current} onChange={setTab}>
        {current === "overview" && <Overview item={item} names={names} />}
        {current === "parts" && (
          <PartsTab key={installing ? "installing" : "tree"} root={item.id} opened={installing} onOpened={() => setInstalling(false)} />
        )}
        {current === "purchases" && <PurchasesTab itemIds={purchaseIds} />}
        {current === "history" && <HistoryTab item={item.id} />}
      </Tabs>
    </div>
  );
}

type Names = ReturnType<typeof useNames>;

function PersonLink({ id, names }: { id: string | null | undefined; names: Names }) {
  const { t } = useTranslation();
  if (!id) return null;
  const person = names.person(id);
  return (
    <Link to={`/people/${id}`} className="text-accent hover:underline">
      {person?.name ?? t(names.ready ? "records.unreadable" : "common.loading")}
    </Link>
  );
}

function PlaceLink({ id, position, names }: { id: string | null | undefined; position: string | null; names: Names }) {
  const { t } = useTranslation();
  const place = names.place(id);
  if (!place) return null;
  const label = place.path ?? t(names.ready ? "records.unreadable" : "common.loading");
  return (
    <Link to={`/locations/${place.id}`} className="text-accent hover:underline">
      {position ? t("devices.where.placeAt", { place: label, position }) : label}
    </Link>
  );
}

/** The system page's facts row: primary assignee, owner and place (`docs/design.md`
 *  → *System page*). Role and support are M1c's and no read carries a built
 *  date, so they are left out rather than shown as not recorded. */
function SystemFacts({ item, names }: { item: ItemDetail; names: Names }) {
  const { t } = useTranslation();
  const assignee: ReactNode = item.assignee_person_id ? (
    <PersonLink id={item.assignee_person_id} names={names} />
  ) : item.assignee_place_id ? (
    <PlaceLink id={item.assignee_place_id} position={null} names={names} />
  ) : null;
  const facts = [
    { label: t("devices.facts.assignee"), value: assignee },
    { label: t("devices.facts.owner"), value: <PersonLink id={item.owner_id} names={names} /> },
    { label: t("devices.facts.place"), value: item.place_id ? <PlaceLink id={item.place_id} position={item.position} names={names} /> : null },
  ];
  return (
    <dl data-testid="facts-row" className="flex flex-wrap gap-x-8 gap-y-2 rounded-md border border-border bg-surface px-3.5 py-2.5">
      {facts.map((fact) => (
        <div key={fact.label} className="min-w-0">
          <dt className="text-xs text-muted">{fact.label}</dt>
          <dd className="text-sm text-text wrap-anywhere">{fact.value ?? <span className="text-muted">{t("records.notRecorded")}</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function Overview({ item, names }: { item: ItemDetail; names: Names }) {
  const { t } = useTranslation();
  const system = isSystem(item.form);
  const product = names.product(item.product_id);
  const category = names.category(item.category_id);
  const assembly = item.form === "assembly";
  const rows: { label: string; value: ReactNode | null }[] = [
    { label: t("devices.facts.form"), value: formLabel(item.form) },
    ...(assembly
      ? []
      : [
          {
            label: t("fieldName.product_id"),
            value: item.product_id ? (
              <Link to={`/products/${item.product_id}`} className="text-accent hover:underline">
                {product?.name ?? t(names.ready ? "records.unreadable" : "common.loading")}
              </Link>
            ) : null,
          },
          { label: t("fieldName.serial"), value: item.serial ? <span className="font-mono">{item.serial}</span> : null },
        ]),
    ...(category ? [{ label: t("devices.facts.category"), value: category.name }] : []),
    ...(item.unit_count > 1 ? [{ label: t("devices.facts.units"), value: String(item.unit_count) }] : []),
    { label: t("devices.facts.stage"), value: stageText(item.stage) },
    { label: t("fieldName.condition"), value: item.condition === "unknown" ? null : conditionText(item.condition) },
    { label: t("devices.facts.lastVerified"), value: item.last_verified_on ? formatDate(item.last_verified_on) : t("devices.facts.neverVerified") },
    ...(assembly
      ? []
      : [
          {
            label: t("devices.facts.originalPurchase"),
            value: dayText(item.original_purchase_on, item.original_purchase_on_latest, item.original_purchase_precision),
          },
          {
            label: t("devices.facts.manufactured"),
            value: dayText(item.manufactured_on, item.manufactured_on_latest, item.manufactured_precision),
          },
        ]),
    ...(system
      ? []
      : [
          { label: t("devices.facts.owner"), value: <PersonLink id={item.owner_id} names={names} /> },
          {
            label: item.root_id === item.id ? t("devices.facts.place") : t("devices.facts.placeOfRoot"),
            value: item.place_id ? <PlaceLink id={item.place_id} position={item.position} names={names} /> : null,
          },
        ]),
    { label: t("fieldName.notes"), value: item.notes },
  ];
  return (
    <div className="grid gap-5 md:grid-cols-[minmax(0,1fr)_300px]">
      <div className="min-w-0 space-y-5">
        {item.form === "part" && <Installation item={item} />}
        <Facts rows={rows} />
        <RecentHistory item={item.id} />
      </div>
      <div className="space-y-4">
        <ItemCost item={item} />
      </div>
    </div>
  );
}

/** Where a part is installed, from its root's tree, with Move and Remove; or
 *  that it is loose, with Install. */
function Installation({ item }: { item: ItemDetail }) {
  const { t } = useTranslation();
  const installed = item.root_id !== item.id;
  const tree = useTree(installed ? item.root_id : "");
  const read = tree.data ?? [];
  const details = useNodeDetails(read);
  const nodes = read.map((row) => ({ ...row, name: details.get(row.item_id)?.name ?? row.name }));
  const node = nodes.find((row) => row.item_id === item.id);
  const parent = node ? nodes.find((row) => row.item_id === node.parent_item_id) : undefined;
  const root = nodes[0];
  const holders = nodes.filter((row) => takesParts(row.form)).map((row) => row.item_id);
  const slotQueries = useSlotsOf(holders);
  const slotMap = new Map<string, ItemSlot[] | undefined>(holders.map((id, index) => [id, slotQueries[index]?.data]));
  const rows = treeRows(nodes, slotMap);
  const free = new Map(rows.map((row) => [row.item_id, row.free]));
  // The part an action is about is kept from when it opened: a lost answer
  // refetches the tree, and the part may then be somewhere else or loose, but
  // the form and its warning stay until the person closes it.
  const [open, setOpen] = useState<{ kind: "move" | "remove"; node: TreeNode } | { kind: "install" } | null>(null);
  const nodeLink = (row: TreeNode) => (
    <Link to={`/items/${row.item_id}`} className="text-accent hover:underline">
      {itemText({ name: row.name, form: row.form })}
    </Link>
  );
  return (
    <section aria-label={t("devices.installation.title")} className="space-y-3 rounded-md border border-border bg-surface px-3.5 py-3" data-testid="installation">
      <h2 className="text-sm font-semibold text-text">{t("devices.installation.title")}</h2>
      {installed ? (
        tree.error ? (
          <ErrorBanner message={itemRefusal(tree.error)} />
        ) : !node || !parent ? (
          <p className="text-sm text-muted">{t("common.loading")}</p>
        ) : (
          <p className="text-sm text-text">
            {node.slot ? (
              <>
                <span className="font-mono">{node.slot}</span> {t("devices.installation.of")} {nodeLink(parent)}
              </>
            ) : (
              <>
                {t("devices.installation.in")} {nodeLink(parent)}
              </>
            )}
            {root && root.item_id !== parent.item_id && (
              <>
                {t("common.dotSeparator")}
                {t("devices.installation.system")} {nodeLink(root)}
              </>
            )}
          </p>
        )
      ) : (
        <p className="text-sm text-muted">{t("devices.installation.loose")}</p>
      )}
      {!open && (
        <div className="flex flex-wrap gap-2">
          {installed ? (
            <>
              <Button type="button" variant="secondary" onClick={() => node && setOpen({ kind: "move", node })} disabled={!node}>
                {t("devices.move.open")}
              </Button>
              <Button type="button" variant="secondary" onClick={() => node && setOpen({ kind: "remove", node })} disabled={!node}>
                {t("devices.remove.open")}
              </Button>
            </>
          ) : (
            <Button type="button" variant="secondary" onClick={() => setOpen({ kind: "install" })}>
              {t("devices.installation.installIt")}
            </Button>
          )}
        </div>
      )}
      {open?.kind === "move" && <MoveForm part={open.node} tree={rows} free={free} onClose={() => setOpen(null)} />}
      {open?.kind === "remove" && <RemoveForm part={open.node} onClose={() => setOpen(null)} />}
      {open?.kind === "install" && (
        <InstallForm
          tree={[]}
          free={new Map()}
          parent=""
          part={{ ...item, role: null, product_name: null, path: [], place_name: null, asset_tag: item.asset_tag ?? undefined }}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  );
}

function RecentHistory({ item }: { item: string }) {
  const { t } = useTranslation();
  const events = useEvents(item);
  const recent = events.data?.pages[0]?.items.slice(0, 5);
  return (
    <section className="space-y-2" aria-labelledby="recent-history">
      <h2 id="recent-history" className="text-sm font-semibold text-text">
        {t("devices.recentHistory")}
      </h2>
      {events.error ? (
        <ErrorBanner message={itemRefusal(events.error)} />
      ) : !recent ? (
        <p className="text-sm text-muted">{t("common.loading")}</p>
      ) : recent.length === 0 ? (
        <p className="text-sm text-muted">{t("history.none")}</p>
      ) : (
        <HistoryList events={recent} subject={item} />
      )}
    </section>
  );
}
