import type {
  AccessToken,
  AccessTokenCreate,
  AccessTokenMinted,
  AuthSession,
  InstanceSettings,
  InstanceSettingsUpdate,
  Meta,
  OidcStart,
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
