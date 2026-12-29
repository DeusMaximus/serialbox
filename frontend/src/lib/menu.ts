import { useCallback, useSyncExternalStore } from "react";

import type { DeviceEntry } from "../api/types";

/** The side menu's structure and the one thing it remembers: which groups are
 *  collapsed (`docs/design.md` → *Shell and navigation*). Kept in the browser,
 *  as the design says, so it is per browser and nothing is stored on the
 *  instance.
 *
 *  An entry is here only once the list it opens exists. Coverage and claims
 *  arrives with M1c, Changesets with M1b and Infrastructure with M2: until then
 *  each is left out, never shown disabled or empty. A group with no entries is
 *  left out with them. Devices (#264) also hides an entry while it would list
 *  nothing (`lib/items.ts` → `menuEntries`). */

export interface MenuEntry {
  to: string;
  label:
    | "nav.orders"
    | "nav.locations"
    | "nav.people"
    | "nav.products"
    | "nav.suppliers"
    | "nav.systems"
    | "nav.phonesTablets"
    | "nav.parts"
    | "nav.accessories"
    | "nav.expansions";
  /** Shown only to a principal who may read costs and receipts: an
   *  administrator. A user never sees Orders (rule 11; `docs/design.md` →
   *  *Principles*, 11), as the service refuses every receipt read to them. */
  costs?: true;
  /** One line on Home saying what the list holds. */
  summary:
    | "orders.description"
    | "places.description"
    | "people.description"
    | "products.description"
    | "suppliers.description"
    | "deviceLists.systems.description"
    | "deviceLists.phones_tablets.description"
    | "deviceLists.parts.description"
    | "deviceLists.accessories.description"
    | "deviceLists.expansions.description";
  /** The Devices entry this is, whose count the menu reads (#262). */
  entry?: DeviceEntry;
}

export interface MenuGroup {
  id: "devices" | "records";
  label: "nav.devices" | "nav.records";
  entries: readonly MenuEntry[];
}

export const MENU_GROUPS: readonly MenuGroup[] = [
  {
    id: "devices",
    label: "nav.devices",
    entries: [
      { to: "/systems", label: "nav.systems", summary: "deviceLists.systems.description", entry: "systems" },
      {
        to: "/phones-tablets",
        label: "nav.phonesTablets",
        summary: "deviceLists.phones_tablets.description",
        entry: "phones_tablets",
      },
      { to: "/parts", label: "nav.parts", summary: "deviceLists.parts.description", entry: "parts" },
      {
        to: "/accessories",
        label: "nav.accessories",
        summary: "deviceLists.accessories.description",
        entry: "accessories",
      },
      {
        to: "/expansions",
        label: "nav.expansions",
        summary: "deviceLists.expansions.description",
        entry: "expansions",
      },
    ],
  },
  {
    id: "records",
    label: "nav.records",
    entries: [
      { to: "/orders", label: "nav.orders", summary: "orders.description", costs: true },
      { to: "/locations", label: "nav.locations", summary: "places.description" },
      { to: "/people", label: "nav.people", summary: "people.description" },
      { to: "/products", label: "nav.products", summary: "products.description" },
      { to: "/suppliers", label: "nav.suppliers", summary: "suppliers.description" },
    ],
  },
];

/** The menu a principal of this role is shown. The role is the session's,
 *  the server's answer about who is signed in; `administrator` is the role
 *  `visibility.can_read_costs` admits. A group left with no entries goes. */
export function menuFor(role: string | null): readonly MenuGroup[] {
  return MENU_GROUPS.map((group) => ({
    ...group,
    entries: group.entries.filter((entry) => !entry.costs || role === "administrator"),
  })).filter((group) => group.entries.length > 0);
}

export const COLLAPSED_KEY = "serialbox.menu.collapsed";

/** The collapsed groups as stored: a JSON list of group ids. Anything else
 *  (missing, unreadable, another shape, an id no group has) reads as nothing
 *  collapsed, so a bad value can only ever open a group, never hide one. */
export function parseCollapsed(raw: string | null): Set<string> {
  if (!raw) return new Set();
  try {
    const value: unknown = JSON.parse(raw);
    if (!Array.isArray(value)) return new Set();
    const known = new Set(MENU_GROUPS.map((group) => group.id as string));
    return new Set(value.filter((id): id is string => typeof id === "string" && known.has(id)));
  } catch {
    return new Set();
  }
}

export function serializeCollapsed(collapsed: ReadonlySet<string>): string {
  return JSON.stringify([...collapsed].sort());
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    // Storage refused (a privacy mode): the menu still works, and forgets.
    return null;
  }
}

const listeners = new Set<() => void>();
let fallback: string | null = null;

function read(): string | null {
  const store = storage();
  if (!store) return fallback;
  try {
    return store.getItem(COLLAPSED_KEY);
  } catch {
    return fallback;
  }
}

function write(value: string): void {
  fallback = value;
  try {
    storage()?.setItem(COLLAPSED_KEY, value);
  } catch {
    // Full or refused: kept for this tab only.
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  // Another tab's change: the menu follows it, as the theme does.
  const onStorage = (event: StorageEvent) => {
    if (event.key === COLLAPSED_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

/** Whether a group is collapsed, and the toggle. */
export function useCollapsedGroup(id: string): [boolean, () => void] {
  const raw = useSyncExternalStore(subscribe, read, () => null);
  const collapsed = parseCollapsed(raw).has(id);
  const toggle = useCallback(() => {
    const next = parseCollapsed(read());
    if (next.has(id)) next.delete(id);
    else next.add(id);
    write(serializeCollapsed(next));
  }, [id]);
  return [collapsed, toggle];
}
