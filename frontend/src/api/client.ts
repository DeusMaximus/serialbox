import type {
  AccessToken,
  Acquisition,
  AcquisitionCreate,
  AcquisitionEdit,
  AcquisitionPage,
  Destination,
  HistoryEvent,
  ItemCounts,
  ItemCreate,
  ItemDetail,
  ItemEdit,
  ItemListQuery,
  ItemRow,
  ItemSlot,
  Removal,
  Stay,
  TagSettings,
  TagSettingsEdit,
  TreeNode,
  ReferenceCurrency,
  AccessTokenCreate,
  AccessTokenMinted,
  AuthSession,
  Category,
  CategoryCreate,
  CategoryEdit,
  InstanceSettings,
  InstanceSettingsUpdate,
  Meta,
  OidcStart,
  Party,
  PartyCreate,
  PartyEdit,
  Person,
  PersonCreate,
  PersonEdit,
  Place,
  PlaceCreate,
  PlaceEdit,
  Product,
  ProductCreate,
  ProductEdit,
  ProductField,
  ProductFieldCreate,
  ProductSlot,
  ProductSlotCreate,
  ProductSlotEdit,
  ProductSlotListQuery,
  RecordCollection,
  RecordListQuery,
  RecordPage,
} from "./types";
import type { ApiErrorBody, ResolvedApiError } from "../lib/apiError";
import { resolveApiError } from "../lib/apiError";

const API_BASE: string = import.meta.env.VITE_API_BASE ?? "/api";

export class ApiError extends Error {
  status: number;
  /** Stable semantic code (`auth.login_failed`), or null when the body carried
   *  none: a proxy page, a non-JSON body. */
  code: string | null;
  /** The code's structured values, snake_case keys as sent on the wire. */
  params: Record<string, unknown>;
  /** The server's English fallback. `message` is the catalogue rendering when
   *  the code is known, so banners localise for free; this stays the raw text. */
  detail: string;

  constructor(status: number, resolved: string | ResolvedApiError) {
    const full: ResolvedApiError =
      typeof resolved === "string"
        ? { message: resolved, detail: resolved, code: null, params: {} }
        : resolved;
    super(full.message);
    this.name = "ApiError";
    this.status = status;
    this.code = full.code;
    this.params = full.params;
    this.detail = full.detail;
  }
}

/** One resolution for every failed response, so no caller grows its own opinion
 *  about the error envelope. */
async function throwApiError(res: Response): Promise<never> {
  let body: ApiErrorBody | null = null;
  try {
    body = (await res.json()) as ApiErrorBody;
  } catch {
    // non-JSON error body: resolveApiError falls back to statusText
  }
  throw new ApiError(res.status, resolveApiError(res.statusText, body));
}

/** The session-bound CSRF token: obtained from `GET /auth/session` for a
 *  signed-in browser and sent in `X-CSRF-Token` on every cookie-borne unsafe
 *  request. Held in a module variable rather than storage: it lives exactly as
 *  long as the tab, the same lifetime as the session cookie it is bound to, and
 *  is re-read on every session refresh (`setCsrfToken`). The cookie itself is
 *  `HttpOnly`, so JS never sees or sends it explicitly; `credentials:
 *  "same-origin"` is what carries it. */
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

/** The token the next unsafe request will carry. One per session, so it also
 *  says which session a request was sent under. */
export function csrfTokenInUse(): string | null {
  return csrfToken;
}

const UNSAFE = new Set(["POST", "PATCH", "PUT", "DELETE"]);

function withCsrf(method: string, headers: HeadersInit): HeadersInit {
  if (csrfToken && UNSAFE.has(method.toUpperCase())) {
    return { ...headers, "X-CSRF-Token": csrfToken };
  }
  return headers;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? "GET";
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "same-origin",
    ...init,
    headers: withCsrf(method, { "Content-Type": "application/json", ...init?.headers }),
  });
  if (!res.ok) {
    await throwApiError(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

function post(body: unknown): RequestInit {
  return { method: "POST", body: JSON.stringify(body) };
}

function patch(body: unknown): RequestInit {
  return { method: "PATCH", body: JSON.stringify(body) };
}

/** A collection's query string, from the parameters that were given. */
function listQuery(query: RecordListQuery & { product_id?: string } = {}): string {
  const params = new URLSearchParams();
  if (query.offset !== undefined) params.set("offset", String(query.offset));
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.include_archived) params.set("include_archived", "true");
  if (query.product_id) params.set("product_id", query.product_id);
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** The four calls every reference collection answers (#258): list, create, one
 *  record, and an edit. There is no delete: a record is archived (rule 4). */
function collection<T, New, Edit, Query extends RecordListQuery = RecordListQuery>(
  path: RecordCollection,
) {
  return {
    list: (query?: Query) => request<RecordPage<T>>(`/${path}${listQuery(query)}`),
    create: (data: New) => request<T>(`/${path}`, post(data)),
    get: (id: string) => request<T>(`/${path}/${encodeURIComponent(id)}`),
    update: (id: string, data: Edit) =>
      request<T>(`/${path}/${encodeURIComponent(id)}`, patch(data)),
  };
}

/** Every page of a collection, in the server's order (by name, then id). The
 *  reference collections are a household's people, places, makers and models:
 *  tens to hundreds of rows, read whole so a list can be filtered and a place's
 *  path built. The page is the API's largest. */
export async function listAll<T>(
  list: (query: RecordListQuery) => Promise<RecordPage<T>>,
  includeArchived: boolean,
): Promise<T[]> {
  const rows: T[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await list({ offset, limit, include_archived: includeArchived });
    rows.push(...page.items);
    if (!page.has_more) return rows;
  }
}

export const records = {
  people: collection<Person, PersonCreate, PersonEdit>("people"),
  places: collection<Place, PlaceCreate, PlaceEdit>("places"),
  parties: collection<Party, PartyCreate, PartyEdit>("parties"),
  categories: collection<Category, CategoryCreate, CategoryEdit>("categories"),
  products: collection<Product, ProductCreate, ProductEdit>("products"),
  productSlots: collection<ProductSlot, ProductSlotCreate, ProductSlotEdit, ProductSlotListQuery>(
    "product-slots",
  ),
  /** Definitions are created and listed; the API has no edit or single read. */
  productFields: {
    list: (query?: RecordListQuery) =>
      request<RecordPage<ProductField>>(`/product-fields${listQuery(query)}`),
    create: (data: ProductFieldCreate) => request<ProductField>("/product-fields", post(data)),
  },
};

export type RecordKind = "people" | "places" | "parties" | "products";

/** Query keys: one root per collection, so a write invalidates every list and
 *  record of its kind at once. */
export const recordKeys = {
  all: (kind: RecordKind | "productSlots") => ["records", kind] as const,
  list: (kind: RecordKind, includeArchived: boolean) =>
    ["records", kind, "list", includeArchived] as const,
  one: (kind: RecordKind, id: string) => ["records", kind, "one", id] as const,
  slots: (productId: string, includeArchived: boolean) =>
    ["records", "productSlots", productId, includeArchived] as const,
};

/** Receipts (#261, #278). A PATCH that appends lines is not idempotent: each
 *  submission appends again, so a caller reads the receipt back before it
 *  offers to retry an uncertain write (`docs/m1.md`). */
export const acquisitions = {
  list: (query: { offset?: number; limit?: number } = {}) =>
    request<AcquisitionPage>(`/acquisitions${listQuery(query)}`),
  create: (data: AcquisitionCreate) => request<Acquisition>("/acquisitions", post(data)),
  get: (id: string) => request<Acquisition>(`/acquisitions/${encodeURIComponent(id)}`),
  update: (id: string, data: AcquisitionEdit) =>
    request<Acquisition>(`/acquisitions/${encodeURIComponent(id)}`, patch(data)),
  reference: () => request<ReferenceCurrency>("/tenant-settings"),
};

/** Every receipt header, newest first, read whole as the Records lists are. */
export async function listAllAcquisitions(): Promise<AcquisitionPage["items"]> {
  const rows: AcquisitionPage["items"] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await acquisitions.list({ offset, limit });
    rows.push(...page.items);
    if (!page.has_more) return rows;
  }
}

/** `GET /items`'s query string: only the parameters given, so every default
 *  stays the server's. */
function itemListQuery(query: ItemListQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === false || value === "") continue;
    params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

const itemPath = (reference: string, action = "") =>
  `/items/${encodeURIComponent(reference)}${action ? `/${action}` : ""}`;

/** Items (#259), their lists and search (#262), containment (#260) and
 *  history (#264). A reference is a UUID or an asset tag, encoded as one URL
 *  segment. Install, move and remove are not idempotent: a second send after
 *  a lost answer is a second operation, so no caller sends one by itself. */
export const items = {
  get: (reference: string) => request<ItemDetail>(itemPath(reference)),
  list: (query: ItemListQuery = {}) => request<RecordPage<ItemRow>>(`/items${itemListQuery(query)}`),
  counts: () => request<ItemCounts>("/item-counts"),
  create: (data: ItemCreate) => request<ItemDetail>("/items", post(data)),
  update: (reference: string, data: ItemEdit) => request<ItemDetail>(itemPath(reference), patch(data)),
  slots: (reference: string) => request<ItemSlot[]>(itemPath(reference, "slots")),
  tree: (reference: string) => request<TreeNode[]>(itemPath(reference, "tree")),
  events: (reference: string, query: { offset?: number; limit?: number } = {}) =>
    request<RecordPage<HistoryEvent>>(`${itemPath(reference, "events")}${listQuery(query)}`),
  install: (reference: string, data: Destination) => request<Stay>(itemPath(reference, "install"), post(data)),
  move: (reference: string, data: Destination) => request<Stay>(itemPath(reference, "move"), post(data)),
  remove: (reference: string, data: Removal) => request<Stay>(itemPath(reference, "remove"), post(data)),
};

/** The tag settings (#259): read by every item form, changed from Settings by
 *  an administrator's session. */
export const tagSettings = {
  get: () => request<TagSettings>("/asset-tag-settings"),
  update: (data: TagSettingsEdit) => request<TagSettings>("/asset-tag-settings", patch(data)),
};

export const acquisitionKeys = {
  all: ["acquisitions"] as const,
  list: () => ["acquisitions", "list"] as const,
  one: (id: string) => ["acquisitions", "one", id] as const,
  reference: () => ["acquisitions", "reference"] as const,
};

/** Items are read by the receipt screens and by their own pages. Every key is
 *  under `["items"]`, so an item write that invalidates the root refreshes the
 *  lists, the menu's counts, every tree and every history at once. */
export const itemKeys = {
  all: ["items"] as const,
  one: (reference: string) => ["items", "one", reference] as const,
  list: (query: ItemListQuery) => ["items", "list", query] as const,
  counts: () => ["items", "counts"] as const,
  slots: (reference: string) => ["items", "slots", reference] as const,
  tree: (reference: string) => ["items", "tree", reference] as const,
  events: (reference: string) => ["items", "events", reference] as const,
  tagSettings: () => ["items", "tag-settings"] as const,
};

export const api = {
  getMeta: () => request<Meta>("/meta"),

  /** The SPA bootstrap: claim state, whether this browser is signed in, the
   *  language for the setup and sign-in screens, and the CSRF token. */
  getAuthSession: () => request<AuthSession>("/auth/session"),
  /** Claim an unclaimed instance (local mode): the setup token from the API log,
   *  the administrator's sign-in name, a password, and the reference currency
   *  they chose (an ISO 4217 code; never defaulted). */
  setup: (token: string, loginName: string, password: string, referenceCurrency: string) =>
    request<AuthSession>(
      "/auth/setup",
      post({
        token,
        login_name: loginName,
        password,
        reference_currency: referenceCurrency,
      }),
    ),
  /** A wrong name and a wrong password are one refusal, `auth.login_failed`. */
  login: (loginName: string, password: string) =>
    request<AuthSession>("/auth/login", post({ login_name: loginName, password })),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  /** OIDC mode: begin a sign-in at the provider. The setup token is needed only
   *  while the instance reports `unclaimed`, and the reference currency only
   *  when that is a first claim (`first_claim`); the caller navigates to the URL. */
  oidcStart: (setupToken?: string, referenceCurrency?: string) =>
    request<OidcStart>(
      "/auth/oidc/start",
      post({
        ...(setupToken ? { setup_token: setupToken } : {}),
        ...(referenceCurrency ? { reference_currency: referenceCurrency } : {}),
      }),
    ),

  /** Personal access tokens, managed from a browser session only. The mint
   *  response is the one time the secret is readable. */
  listTokens: () => request<AccessToken[]>("/auth/tokens"),
  createToken: (data: AccessTokenCreate) => request<AccessTokenMinted>("/auth/tokens", post(data)),
  revokeToken: (id: string) => request<void>(`/auth/tokens/${id}`, { method: "DELETE" }),

  getSettings: () => request<InstanceSettings>("/settings"),
  updateSettings: (data: InstanceSettingsUpdate) =>
    request<InstanceSettings>("/settings", patch(data)),
};

/** Instance facts: static for the life of the process, so fetched once. */
export const metaQuery = {
  queryKey: ["meta"],
  queryFn: api.getMeta,
  staleTime: Infinity,
} as const;

/** The auth session. Short staleTime so a sign-in or sign-out elsewhere in the
 *  app reflects quickly; the AuthGate keeps `setCsrfToken` in step with it. */
export const authSessionQuery = {
  queryKey: ["auth-session"],
  queryFn: api.getAuthSession,
  staleTime: 30_000,
} as const;

/** The signed-in principal's access tokens. Fresh on every visit to the
 *  section: a token minted or revoked from another tab shows without a reload. */
export const tokensQuery = {
  queryKey: ["auth-tokens"],
  queryFn: api.listTokens,
  staleTime: 0,
} as const;

/** The instance settings row. One shared key, fetched once, fresh until a save
 *  writes through it. */
export const settingsQuery = {
  queryKey: ["settings"],
  queryFn: api.getSettings,
  staleTime: Infinity,
} as const;
