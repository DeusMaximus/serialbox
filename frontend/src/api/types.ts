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
