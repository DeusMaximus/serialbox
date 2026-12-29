/** The API's wire shapes, typed by hand. Each mirrors a backend schema; a field
 *  added there is added here in the same change. */

/** Instance-level facts the UI needs before it can render a form. */
export interface Meta {
  version: string;
  /** The catalogue tags a PATCH /settings accepts for interface_language. The
   *  browser's own manifest is held to the same set by the backend's parity test. */
  supported_interface_languages: string[];
}

/** Intl.DateTimeFormat dateStyle values, plus "locale" = the locale's default.
 *  A runtime list so the catalogue tests can drive every member's option label. */
export const DATE_STYLES = ["locale", "short", "medium", "long", "full"] as const;

export type DateStyle = (typeof DATE_STYLES)[number];

/** Intl.DateTimeFormat hourCycle values in real-world use; "locale" defers. */
export const HOUR_CYCLES = ["locale", "h12", "h23"] as const;

export type HourCycle = (typeof HOUR_CYCLES)[number];

/** The instance settings: one row, shared by every browser and agent. Dates and
 *  numbers are formatted in the interface language, in the browser's own time
 *  zone. */
export interface InstanceSettings {
  interface_language: string;
  date_style: DateStyle;
  hour_cycle: HourCycle;
  updated_at: string;
}

export interface InstanceSettingsUpdate {
  interface_language?: string;
  date_style?: DateStyle;
  hour_cycle?: HourCycle;
}

/** `GET /auth/session`: the SPA's bootstrap. Whether the instance is claimed,
 *  whether this browser is signed in, the language the setup and sign-in
 *  screens render in, and (signed in only) the CSRF token that travels back in
 *  `X-CSRF-Token` on every unsafe request. */
export interface AuthSession {
  state: "unclaimed" | "anonymous" | "signed_in";
  interface_language: string;
  csrf_token: string | null;
  /** Which way in this instance offers: a password (`local`), or a sign-in at
   *  the configured OpenID Connect provider (`oidc`). In OIDC mode `unclaimed`
   *  also means an administrator with no provider binding yet: the setup
   *  screen with the provider button, and the setup token from the API log. */
  auth_mode: "local" | "oidc";
  /** The provider's issuer URL, for naming it on the sign-in screen. OIDC mode only. */
  oidc_issuer: string | null;
  /** The signed-in principal's display name, where the provider supplied one. */
  display_name: string | null;
  /** The signed-in principal's sign-in name (local mode), lowercased by the
   *  server; null when no one is signed in or the principal has none. */
  login_name: string | null;
  /** The signed-in principal's role in its tenant membership; null when no one
   *  is signed in. */
  role: "administrator" | "user" | null;
  /** True on an `unclaimed` read when the instance has no administrator at all:
   *  the claim that follows is a first claim, which chooses the reference
   *  currency, so the setup screen asks for it. False for the other `unclaimed`
   *  (OIDC mode, an administrator with no binding yet) and on every other state. */
  first_claim: boolean;
}

/** `POST /auth/oidc/start`: where the browser goes next. The response also sets
 *  the login-binding cookie, so the navigation must happen in this tab. */
export interface OidcStart {
  authorization_url: string;
}

/** The scopes a personal access token may hold. `read` is required; `write` and
 *  `sensitive` are optional; `admin` exists on the wire and the server refuses
 *  to mint it. */
export const TOKEN_SCOPES = ["read", "write", "admin", "sensitive"] as const;

export type TokenScope = (typeof TOKEN_SCOPES)[number];

/** A personal access token as `GET /auth/tokens` lists it: everything but the
 *  secret. `token_prefix` is the public id inside the token, so a row can be
 *  matched to a client's configuration. */
export interface AccessToken {
  id: string;
  name: string;
  token_prefix: string;
  scopes: TokenScope[];
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
}

export interface AccessTokenCreate {
  name: string;
  scopes: TokenScope[];
  /** ISO 8601 with an offset, or omitted for a token that never expires. */
  expires_at?: string;
}

/** The mint response: the row plus the raw token, shown once. */
export interface AccessTokenMinted extends AccessToken {
  token: string;
}

/* ---------------------------------------------------------------------------
 * Reference records (#258): `backend/app/schemas/records.py`, under `/api`.
 * Identifiers are UUIDs, timestamps ISO 8601 instants, and a calendar day
 * (`YYYY-MM-DD`) is a day, never an instant. A null is "not recorded" (rule 6).
 * ------------------------------------------------------------------------- */

/** The REST collections, as the paths spell them. */
export type RecordCollection =
  | "people"
  | "places"
  | "parties"
  | "categories"
  | "products"
  | "product-slots"
  | "product-fields";

/** The columns every reference record carries. Archived is hidden from pickers
 *  and default lists, never gone (rule 10). */
export interface RecordBase {
  id: string;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

/** `GET` on a collection. Advance `offset` by `limit` while `has_more`. */
export interface RecordPage<T> {
  items: T[];
  offset: number;
  limit: number;
  has_more: boolean;
}

export interface RecordListQuery {
  /** 0 through 2147483647. Default 0. */
  offset?: number;
  /** 1 through 100. Default 50. */
  limit?: number;
  /** Default false: archived records are left out. */
  include_archived?: boolean;
}

/** Every edit takes these. `name` corrects a name that was recorded wrongly and
 *  needs `reason`; `rename` gives the record a new name and needs none. At most
 *  one of the two. `reason` is required, nonblank, whenever the edit changes or
 *  clears a recorded identity fact (a name through `name`, a place's kind, a
 *  product's model number or manufacturer, a slot's type); a first entry where
 *  nothing was recorded needs none. `archived` true archives, false restores. */
export interface RecordEdit {
  name?: string;
  rename?: string;
  reason?: string;
  archived?: boolean;
}

export interface Person extends RecordBase {
  name: string;
  /** The membership this person signs in with. Null: no sign-in. */
  membership_id: string | null;
  notes: string | null;
}

export interface PersonCreate {
  name: string;
  notes?: string | null;
}

export interface PersonEdit extends RecordEdit {
  notes?: string | null;
}

/** The server's place kinds, in its order. A runtime list so the catalogue
 *  test can drive every label. */
export const PLACE_KINDS = ["site", "room", "rack", "shelf", "box", "other"] as const;

export type PlaceKind = (typeof PLACE_KINDS)[number];

export interface Place extends RecordBase {
  name: string;
  kind: PlaceKind;
  /** The place this one is in. Null: a top-level place. */
  parent_id: string | null;
  notes: string | null;
}

export interface PlaceCreate {
  name: string;
  kind: PlaceKind;
  parent_id?: string | null;
  notes?: string | null;
}

export interface PlaceEdit extends RecordEdit {
  kind?: PlaceKind;
  parent_id?: string | null;
  notes?: string | null;
}

/** A seller, a marketplace, a manufacturer, a coverage provider or a claim
 *  counterparty: one record, because one business is often several. */
export interface Party extends RecordBase {
  name: string;
  url: string | null;
  notes: string | null;
}

export interface PartyCreate {
  name: string;
  url?: string | null;
  notes?: string | null;
}

export interface PartyEdit extends RecordEdit {
  url?: string | null;
  notes?: string | null;
}

export interface Category extends RecordBase {
  name: string;
  section_id: string;
  /** Null: the category has no say, and its section's setting decides. */
  asset_tags_in_use: boolean | null;
}

export interface CategoryCreate {
  name: string;
  /** Omitted: the caller's Devices section. */
  section_id?: string;
  asset_tags_in_use?: boolean | null;
}

export interface CategoryEdit extends RecordEdit {
  asset_tags_in_use?: boolean | null;
}

export const FIELD_TYPES = ["text", "number", "yes_no", "date", "select"] as const;

export type FieldType = (typeof FIELD_TYPES)[number];

/** A product specification's definition. */
export interface ProductField extends RecordBase {
  key: string;
  label: string;
  description: string;
  data_type: FieldType;
  unit: string | null;
  options: string[] | null;
}

export interface ProductFieldCreate {
  key: string;
  label: string;
  description: string;
  data_type: FieldType;
  unit?: string | null;
  options?: string[] | null;
}

/** One value for a product, in the column its field's type names. A number is
 *  plain decimal text, so the digits entered are the digits kept. */
export interface Specification {
  field_id: string;
  value_text?: string | null;
  value_number?: string | null;
  value_unit?: string | null;
  value_bool?: boolean | null;
  value_date?: string | null;
}

export interface StoredSpecification {
  field_id: string;
  data_type: FieldType;
  value_text: string | null;
  value_number: string | null;
  value_unit: string | null;
  value_bool: boolean | null;
  value_date: string | null;
}

/** How much is known of a dated fact: a day, a range, or nothing. */
export type DatePrecision = "unknown" | "approximate" | "exact";

export interface Product extends RecordBase {
  name: string;
  model_number: string | null;
  manufacturer_party_id: string | null;
  default_category_id: string | null;
  /** End of life: one day (exact), a range (approximate), or nulls (unknown). */
  end_of_life_on: string | null;
  end_of_life_on_latest: string | null;
  end_of_life_precision: DatePrecision;
  notes: string | null;
  specifications: StoredSpecification[];
}

/** Shared by create and edit. End of life is sent whole: `end_of_life_on`
 *  alone is one day, with `end_of_life_on_latest` a range, both null unknown.
 *  Omit both to leave it alone. */
export interface ProductDetails {
  model_number?: string | null;
  manufacturer_party_id?: string | null;
  default_category_id?: string | null;
  end_of_life_on?: string | null;
  end_of_life_on_latest?: string | null;
  notes?: string | null;
  /** Up to 100 distinct fields; omitted fields stay as they are. */
  specifications?: Specification[];
}

export interface ProductCreate extends ProductDetails {
  name: string;
}

export interface ProductEdit extends RecordEdit, ProductDetails {}

/** One bay, port or socket a product can take. */
export interface ProductSlot extends RecordBase {
  name: string;
  product_id: string;
  /** A free-text type key such as `m2-2280`. Null: untyped. */
  slot_type: string | null;
  sort_order: number;
}

export interface ProductSlotCreate {
  name: string;
  product_id: string;
  slot_type?: string | null;
  sort_order?: number;
}

export interface ProductSlotEdit extends RecordEdit {
  slot_type?: string | null;
  sort_order?: number;
}

export interface ProductSlotListQuery extends RecordListQuery {
  product_id?: string;
}

/* ---------------------------------------------------------------------------
 * Items (#259) and receipts (#261, #278): `backend/app/schemas/items.py` and
 * `acquisitions.py`. Money is decimal text the server rendered beside integer
 * minor units: the browser sends and shows the text, never a float (rule 7),
 * and never reads a scale from its locale.
 * ------------------------------------------------------------------------- */

export const ITEM_FORMS = ["device", "assembly", "part", "accessory", "expansion"] as const;

export type ItemForm = (typeof ITEM_FORMS)[number];

/** An amount with the currency stored beside it. */
export interface Money {
  currency: string;
  amount_minor: number;
  amount: string;
}

/** Why an item has no figure of its own (`Cost.reason`). */
export const COST_REASONS = ["assembly", "no_acquisition", "unknown_line", "unknown_share"] as const;

export type CostReason = (typeof COST_REASONS)[number];

/** An item's own cost: its share of the line that funded it, or why there is
 *  none. Absent from an item read the principal may not see costs on (rule 11). */
export interface Cost {
  acquisition_id?: string | null;
  line_id?: string | null;
  currency?: string | null;
  amount_minor?: number | null;
  amount?: string | null;
  /** The share's part of its line's entry snapshot, rounded down. */
  snapshot?: Money | null;
  reason?: CostReason | null;
}

/** The server's item stages, in its order. The last two archive an item and
 *  are M1c's to reach; nothing here writes them. */
export const ITEM_STAGES = [
  "planned",
  "ordered",
  "in_transit",
  "in_hand",
  "building",
  "in_service",
  "retired",
  "disposed",
] as const;

export type ItemStage = (typeof ITEM_STAGES)[number];

/** The stages an item can be given here: the archived two are M1c's. */
export const WRITABLE_STAGES = ["planned", "ordered", "in_transit", "in_hand", "building", "in_service"] as const;

export const ITEM_CONDITIONS = ["working", "degraded", "failed", "unknown"] as const;

export type ItemCondition = (typeof ITEM_CONDITIONS)[number];

export const ITEM_DISPOSITIONS = ["sold", "given_away", "recycled", "lost", "returned_in_claim"] as const;

/** An item as `GET /items/{id}` answers (`schemas/items.py` → `Item`). An
 *  installed item reports its root's place and primary assignment; `root_id`
 *  is its own id when it is loose. `asset_tag` is absent when the item has
 *  none and its kind does not use tags, null when it has none and could.
 *  `cost` is absent for a principal who may not see costs (rule 11). */
export interface Item {
  id: string;
  form: ItemForm;
  name: string | null;
  serial: string | null;
  stage: string;
  asset_tag?: string | null;
  product_id: string | null;
  cost?: Cost;
  section_id?: string;
  category_id?: string | null;
  unit_count?: number;
  disposition?: string | null;
  condition?: string;
  last_verified_on?: string | null;
  original_purchase_on?: string | null;
  original_purchase_on_latest?: string | null;
  original_purchase_precision?: DatePrecision;
  manufactured_on?: string | null;
  manufactured_on_latest?: string | null;
  manufactured_precision?: DatePrecision;
  notes?: string | null;
  owner_id?: string;
  assignee_person_id?: string | null;
  assignee_place_id?: string | null;
  root_id?: string;
  place_id?: string | null;
  position?: string | null;
  created_at?: string;
  updated_at?: string;
}

/** An item read whole: every field `GET /items/{id}` sends. */
export type ItemDetail = Item & Required<Omit<Item, "asset_tag" | "cost">>;

/** The facts an item create and an item edit share (`Details`). Dates are a
 *  day, a range (`_latest`), or both null for unknown. */
export interface ItemDetails {
  category_id?: string | null;
  product_id?: string | null;
  name?: string | null;
  serial?: string | null;
  unit_count?: number;
  stage?: string;
  condition?: string;
  last_verified_on?: string | null;
  original_purchase_on?: string | null;
  original_purchase_on_latest?: string | null;
  manufactured_on?: string | null;
  manufactured_on_latest?: string | null;
  notes?: string | null;
  /** Omitted: follow auto-increment on create, keep the tag on edit. Null:
   *  no tag. */
  asset_tag?: string | null;
  place_id?: string | null;
  position?: string | null;
  occurred_at?: string | null;
  occurred_at_latest?: string | null;
}

export interface ItemCreate extends ItemDetails {
  form: ItemForm;
  stage: string;
  section_id?: string;
  owner_id?: string;
  assignee_person_id?: string;
  assignee_place_id?: string;
}

export interface ItemEdit extends ItemDetails {
  rename?: string;
  reason?: string;
}

/** The menu's entries under Devices (#262): views of one table. */
export const DEVICE_ENTRIES = ["systems", "phones_tablets", "parts", "accessories", "expansions"] as const;

export type DeviceEntry = (typeof DEVICE_ENTRIES)[number];

export type ItemCounts = Record<DeviceEntry, number>;

export const PARTS_FILTERS = ["spare", "installed", "all"] as const;

export type PartsFilter = (typeof PARTS_FILTERS)[number];

export interface ItemListQuery {
  offset?: number;
  limit?: number;
  include_archived?: boolean;
  entry?: DeviceEntry;
  parts?: PartsFilter;
  q?: string;
  all_sections?: boolean;
}

/** One step of an installed item's path, from its parent up to the root. */
export interface PathStep {
  item_id: string;
  name: string | null;
  slot_id: string | null;
  slot: string | null;
}

/** A row of `GET /items` (`schemas/item_lists.py` → `Row`). A hidden parent
 *  masks `path`, `root_id` and the placement with nulls; a loose item has an
 *  empty path and is its own root. */
export interface ItemRow {
  id: string;
  section_id: string;
  form: ItemForm;
  role: string | null;
  name: string | null;
  serial: string | null;
  asset_tag?: string;
  product_id: string | null;
  product_name: string | null;
  stage: string;
  disposition: string | null;
  cost?: Cost;
  path: PathStep[] | null;
  root_id: string | null;
  place_id: string | null;
  place_name: string | null;
  position: string | null;
}

/** An item's own copy of a slot (#260). */
export interface ItemSlot {
  id: string;
  product_slot_id: string | null;
  name: string;
  slot_type: string | null;
  sort_order: number;
}

/** A row of `GET /items/{id}/tree`: flat, the requested item first at depth 0. */
export interface TreeNode {
  item_id: string;
  name: string | null;
  form: ItemForm;
  parent_item_id: string | null;
  installation_id: string | null;
  slot_id: string | null;
  slot: string | null;
  purpose: string | null;
  depth: number;
}

/** An installation as install, move and remove answer. */
export interface Stay {
  id: string;
  item_id: string;
  parent_item_id: string;
  slot_id: string | null;
  purpose: string | null;
  opened_event_id: string;
  opened_at: string | null;
  opened_at_latest: string | null;
  closed_event_id: string | null;
  closed_at: string | null;
  closed_at_latest: string | null;
}

export interface Occurrence {
  occurred_at?: string | null;
  occurred_at_latest?: string | null;
}

export interface Destination extends Occurrence {
  parent_item_id: string;
  slot_id?: string | null;
  purpose?: string | null;
}

export interface Removal extends Occurrence {
  place_id?: string | null;
  position?: string | null;
}

/** `GET` and `PATCH /asset-tag-settings`. */
export interface TagSettings {
  asset_tag_auto: boolean;
  asset_tag_digits: number;
  asset_tag_next: number;
  asset_tag_prefix: string;
  asset_tags_systems: boolean;
  asset_tags_parts: boolean;
  asset_tags_accessories: boolean;
  asset_tags_expansions: boolean;
  sections: { section_id: string; asset_tags_in_use: boolean | null }[];
}

export type TagSettingsEdit = Partial<Omit<TagSettings, "sections">>;

/** A link a history row names. A null id and name: the record is there and
 *  the caller cannot see it (rule 11). */
export interface ItemLink {
  item_id: string | null;
  name: string | null;
  form: ItemForm | null;
  asset_tag: string | null;
  product: string | null;
}

export interface StayLink {
  item_id: string | null;
  name: string | null;
  asset_tag: string | null;
  product: string | null;
  slot_id: string | null;
  slot: string | null;
}

export interface PlaceLink {
  place_id: string | null;
  name: string | null;
  position: string | null;
}

/** A row of `GET /items/{id}/events` (#264). */
export interface HistoryEvent {
  id: string;
  type: string;
  item: ItemLink;
  occurred_at: string | null;
  occurred_at_latest: string | null;
  occurred_precision: DatePrecision;
  recorded_at: string;
  system: ItemLink | null;
  from_stage: string | null;
  to_stage: string | null;
  to_disposition: string | null;
  from_condition: string | null;
  to_condition: string | null;
  notes: string | null;
  installed_in: StayLink | null;
  removed_from: StayLink | null;
  placed_at: PlaceLink | null;
  left_place: PlaceLink | null;
  owner: { person_id: string | null; name: string | null } | null;
  assignee: { person_id: string | null; place_id: string | null; name: string | null } | null;
}

/** What a receipt creates in place: the POST /items body, as the form sends it. */
export interface NewItem {
  form: ItemForm;
  stage: string;
  name?: string | null;
  serial?: string | null;
  product_id?: string | null;
}

export const ACQUISITION_KINDS = ["purchase", "gift", "trade", "warranty_replacement", "harvest"] as const;

export type AcquisitionKind = (typeof ACQUISITION_KINDS)[number];

/** The kinds a person records here (`_header`): the other two come from a
 *  claim and a harvest, which are M1c's. */
export const RECORDABLE_KINDS = ["purchase", "gift", "trade"] as const;

export const SELLER_TYPES = ["business", "private", "unknown"] as const;

export const ACQUISITION_CONDITIONS = ["new", "used", "refurbished", "unknown"] as const;

export const LINE_KINDS = ["item", "coverage", "shipping", "discount", "untracked"] as const;

export type LineKind = (typeof LINE_KINDS)[number];

/** The stages an item bought on a receipt can arrive in. */
export const ARRIVAL_STAGES = ["ordered", "in_transit", "in_hand"] as const;

export interface Share {
  id: string;
  item_id: string;
  allocated_minor: number | null;
  allocated: string | null;
}

export interface Line {
  id: string;
  position: number;
  kind: LineKind;
  description: string | null;
  amount_minor: number | null;
  amount: string | null;
  snapshot: Money | null;
  shares: Share[];
  /** What the line's explicit shares leave over. Null: not an item line, or
   *  its amount is unknown. */
  unallocated_minor: number | null;
  unallocated: string | null;
}

export interface AcquisitionHeader {
  id: string;
  kind: AcquisitionKind;
  currency: string;
  acquired_on: string | null;
  acquired_on_latest: string | null;
  acquired_precision: DatePrecision;
  seller_party_id: string | null;
  marketplace_party_id: string | null;
  seller_type: (typeof SELLER_TYPES)[number];
  condition: (typeof ACQUISITION_CONDITIONS)[number];
  order_reference: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface Acquisition extends AcquisitionHeader {
  lines: Line[];
}

export interface SnapshotEntry {
  currency: string;
  amount: string;
}

export interface NewShare {
  item_id?: string;
  new_item?: NewItem;
  /** Omitted: a sole item takes the whole line; in a bundle the share is unknown. */
  allocated?: string | null;
}

export interface NewLine {
  kind: LineKind;
  description?: string | null;
  amount?: string | null;
  snapshot?: SnapshotEntry | null;
  shares?: NewShare[];
}

export interface AcquisitionDetails {
  acquired_on?: string | null;
  acquired_on_latest?: string | null;
  seller_party_id?: string | null;
  marketplace_party_id?: string | null;
  seller_type?: string;
  condition?: string;
  order_reference?: string | null;
  notes?: string | null;
}

export interface AcquisitionCreate extends AcquisitionDetails {
  kind: string;
  currency: string;
  lines: NewLine[];
}

export interface EditShare {
  id: string;
  allocated?: string | null;
  item_id?: string;
}

export interface EditLine {
  id: string;
  description?: string | null;
  amount?: string | null;
  snapshot?: SnapshotEntry | null;
  shares?: EditShare[];
}

export interface AcquisitionEdit extends AcquisitionDetails {
  reason?: string;
  kind?: string;
  currency?: string;
  lines?: EditLine[];
  add_lines?: NewLine[];
}

/** `GET /tenant-settings`: what a snapshot converts into. `supported` is false
 *  when there is no code, or one with no scale the server holds. */
export interface ReferenceCurrency {
  reference_currency: string | null;
  supported: boolean;
}

/** Paged headers, as `GET /acquisitions` answers. */
export type AcquisitionPage = RecordPage<AcquisitionHeader>;
