"""Stable semantic error codes for the REST envelope.

The contract: every code below reaches the wire as a `DomainError` raise (the
failed-response envelope). A code is `<domain>.<condition>`, both segments
snake_case — it describes the condition, not the emission site or the Python
class, so two raises of one condition share one code. Codes are wire contract:
renaming one is a breaking API change. A refusal names the field and the rule,
never a credential or a secret value (rule 20).

The browser renders known codes through the i18n catalogue (`api.<domain>.
<condition>` — always exactly that depth, so keep codes to two segments) and
falls back to the English `detail` for codes it doesn't know. The list below is
mirrored in `frontend/src/lib/__fixtures__/api-error-codes.json` together with
each code's guaranteed params; `tests/test_error_envelope.py` holds this module
and that fixture together, and the frontend catalogue suite holds the
translations to the fixture. The inventory API precedes its screens (#263). Its codes are
pinned in tests/fixtures/record-error-codes.json until the screens move them
to the shared fixture with their catalogue entries.
"""

# --- reference records (#258) ------------------------------------------------
RECORD_MISSING = "record.missing"
RECORD_CONFLICT = "record.conflict"
RECORD_INVALID = "record.invalid"


# --- invalid input (422) ---------------------------------------------------
NAME_BLANK = "name.blank"
VALUE_OUT_OF_RANGE = "value.out_of_range"
SETTINGS_FIELD_REQUIRED = "settings.field_required"
SETTINGS_VALUE_INVALID = "settings.value_invalid"
# The reference currency a first claim chooses (#58): left out or blank, or not three
# letters. `params.field` names the field; the submitted code is never echoed.
SETTINGS_REFERENCE_CURRENCY_REQUIRED = "settings.reference_currency_required"
SETTINGS_REFERENCE_CURRENCY_INVALID = "settings.reference_currency_invalid"

# --- ingress refusals (before routing — app/ingress.py, upstream §5.6) ----------------
# 421: the Host header names nothing the instance answers to. 403: an unsafe
# request's Origin (or Referer) fails the three-way rule. `params.setting` is
# the .env key that fixes it, so the sentence can point at it.
INGRESS_HOST_NOT_ALLOWED = "ingress.host_not_allowed"
INGRESS_ORIGIN_NOT_ALLOWED = "ingress.origin_not_allowed"
# 429 from the bundled nginx alone: the per-peer limit on the three OAuth
# endpoints an unauthenticated party can drive (`/mcp/authorize`, `/mcp/token`,
# `/mcp/register`; upstream §5.5 family 8, M6-7). Carries `Cache-Control: no-store` like
# every family-8 failure (Codex upstream #212 round 1, f4). The app has no raise site for
# it — its own budgets are upstream #193's.
INGRESS_RATE_LIMITED = "ingress.rate_limited"
# 413: a request body past the budget the route policy registry declares for
# the route (`RoutePolicy.max_body_bytes`; the anonymous routes that take one),
# refused before it is read whole — by the pre-routing gate, the protocol
# guards and the bundled nginx alike (upstream #221 item 1). `params.limit` from the app.
INGRESS_BODY_TOO_LARGE = "ingress.body_too_large"
# 503 from the MCP OAuth registration endpoint: the client-record collection
# is at its cap and a new registration must wait for unlinked ones to expire
# (upstream #221 item 2). Rendered by the registration guard; `Retry-After` names the
# lifetime. No params.
AUTH_MCP_REGISTRATIONS_FULL = "auth.mcp_registrations_full"

# --- authorization refusals (the route-policy dependency — app/auth, upstream §5.5) ----
# 401: no credential, or a presented one that fails, on a route that needs one.
# 403: an authenticated principal whose scope is insufficient. Raised by the
# authorization dependency; no params (the sentence names no value).
AUTH_UNAUTHENTICATED = "auth.unauthenticated"
AUTH_FORBIDDEN = "auth.forbidden"

# --- local password authentication (upstream §5.5 families 2–3, upstream §5.6) --------
# 403 `login_failed` / `setup_token_invalid`: the presented form secret is wrong
# — an unknown sign-in name and a wrong password are one body (T11); 403 rather
# than a challenge-less 401 — see `exceptions.CredentialRejectedError`. 410
# `setup_claimed`: the instance already has an administrator. 429 `too_many_attempts`: the failure
# budget is shut, `params.
# retry_after` in seconds. 403 `csrf_failed` / `origin_required`: a cookie-borne
# unsafe request without the session-bound token, or without an Origin/Referer.
# 422 `password_too_short` / `password_too_long`: `params.min` / `params.max`.
# 422 `login_name_invalid`: a sign-in name outside its alphabet or length,
# `params.field` is `login_name`.
AUTH_LOGIN_FAILED = "auth.login_failed"
AUTH_SETUP_TOKEN_INVALID = "auth.setup_token_invalid"
AUTH_SETUP_CLAIMED = "auth.setup_claimed"
AUTH_TOO_MANY_ATTEMPTS = "auth.too_many_attempts"
AUTH_CSRF_FAILED = "auth.csrf_failed"
AUTH_ORIGIN_REQUIRED = "auth.origin_required"
AUTH_PASSWORD_TOO_SHORT = "auth.password_too_short"
AUTH_PASSWORD_TOO_LONG = "auth.password_too_long"
AUTH_LOGIN_NAME_INVALID = "auth.login_name_invalid"

# --- personal access tokens (upstream §5.5 family 6, upstream §5.6) -----------------
# 401 `bearer_invalid`: an `Authorization` header was presented and failed —
# unknown, wrong secret, expired, revoked, malformed, or not a bearer at all; one
# body for every kind (T11). 404 `token_not_found`: no token with that id among
# the caller's own. 422 `token_scope_invalid`: the requested scopes are empty,
# unknown, lack `read`, or include `admin` (no admin tokens in the starter
# template). 422 `token_expiry_in_past`: the requested expiry has already passed.
AUTH_BEARER_INVALID = "auth.bearer_invalid"
AUTH_TOKEN_NOT_FOUND = "auth.token_not_found"
AUTH_TOKEN_SCOPE_INVALID = "auth.token_scope_invalid"
AUTH_TOKEN_EXPIRY_IN_PAST = "auth.token_expiry_in_past"

# --- browser OIDC (M6-6, upstream #191 — upstream §5.5 family 3, upstream §5.6 open redirect)
# ---------------
# 404 `not_in_this_mode`: the route belongs to the other authentication mode
# (`POST /auth/login` in OIDC mode, `POST /auth/oidc/start` in local mode) — a
# 404 rather than a 401 so the anonymous fallback does not turn a mode into a
# challenge. 503 `oidc_provider_unavailable`: discovery or the code exchange at
# the provider failed; existing sessions and tokens are untouched (upstream §5.6, safe
# failure). The callback never answers JSON to a browser navigation — its
# refusals are the `auth_error` words in `services/oidc.py` (`CallbackError`),
# carried back to the SPA in the query string; they are not envelope codes.
AUTH_NOT_IN_THIS_MODE = "auth.not_in_this_mode"
AUTH_OIDC_PROVIDER_UNAVAILABLE = "auth.oidc_provider_unavailable"

# --- request validation (FastAPI's 422 list shape) -------------------------
REQUEST_VALIDATION = "request.validation"

# --- text a query could not carry: a filter holding a NUL (`services/text.py`) ------
REQUEST_TEXT_UNSTORABLE = "request.text_unstorable"

# --- parser-stage failures (the 400 the framework raises before any schema
# --- or service runs: multipart with no boundary, an unreadable body) -------
REQUEST_BODY_INVALID = "request.body_invalid"


def all_codes() -> tuple[str, ...]:
    """Every code constant in this module, for the fixture-parity test."""
    return tuple(
        sorted(
            value for name, value in globals().items() if name.isupper() and isinstance(value, str)
        )
    )
