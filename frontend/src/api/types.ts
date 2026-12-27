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
