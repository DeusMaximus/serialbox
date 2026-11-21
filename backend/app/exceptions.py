from collections.abc import Mapping


class DomainError(Exception):
    """Base for errors raised by the service layer, shared by REST and MCP.

    `detail` is the English sentence and stays the exception's str() — MCP's
    ToolError and the REST `detail` field both carry it unchanged (upstream #25 is
    additive). `code` is the stable semantic identifier (`app/error_codes.py`)
    a client switches on and the browser translates; `params` carry the values
    the sentence interpolates — snake_case keys, JSON-scalar values, and only
    values every raise of that code can promise (the shared fixture declares
    them, and the frontend catalogue test holds translations to that set).
    """

    def __init__(self, detail: str, *, code: str, params: Mapping[str, object] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.params: dict[str, object] = dict(params or {})


class NotFoundError(DomainError):
    pass


class ConflictError(DomainError):
    """State conflict, e.g. a write the current state of a record refuses."""


class InvalidInputError(DomainError):
    """Payload is well-formed but semantically invalid for this operation."""


class UnauthenticatedError(DomainError):
    """No credential, or a presented one that fails, on a route that needs one
    (upstream §5.5). 401. Raised by the authorization dependency (`app/auth/dependency.py`)
    and the resolver, not by a service — the service layer trusts that a caller
    reached it. `challenge`, when set, is the `WWW-Authenticate` value the
    response carries (RFC 7235 §3.1 — a 401 names the scheme it accepts): the
    dependency's bare `Bearer` for an absent credential, and RFC 6750's
    `Bearer error="invalid_token"` for a presented bearer that failed (upstream #189)."""

    def __init__(
        self,
        detail: str,
        *,
        code: str,
        params: Mapping[str, object] | None = None,
        challenge: str | None = None,
    ):
        super().__init__(detail, code=code, params=params)
        self.challenge = challenge


class CredentialRejectedError(DomainError):
    """A credential presented in a request *body* — the owner password, the
    setup token — is wrong (upstream §5.5 family 3). **403**, not 401: RFC 9110 §15.5.2
    makes every 401 owe a challenge applicable to the resource, and these routes
    refuse the one HTTP scheme the app speaks (`Bearer`, `bearer_refused`), so
    there is no honest challenge to send; upstream §15.5.4's 403 — credentials were
    provided and are insufficient — is the status that fits (Codex upstream #202 round 2,
    f4). The codes (`auth.login_failed`, `auth.setup_token_invalid`) are the
    contract clients switch on; the status is the same for both failure kinds
    (T11)."""


class ForbiddenError(DomainError):
    """An authenticated principal without the scope the route requires (upstream §5.5).
    403 — the credential is valid, the grant is not enough. Raised by the
    authorization dependency and by the import-apply admin check."""


class GoneError(DomainError):
    """The thing addressed existed once and is deliberately gone for good (410):
    the setup token's route after the instance is claimed (upstream §5.5, family 3)."""


class PayloadTooLargeError(DomainError):
    """A request body past the budget the route policy registry declares for
    its route (`max_body_bytes`; upstream §5.6 resource exhaustion; upstream #221 item 1). 413.
    Rendered — not raised — by the pre-routing gate for the app's routes and by
    the protocol guards for the mount's, before the body is read whole; the
    bundled nginx answers the same code from `client_max_body_size`."""


class RateLimitedError(DomainError):
    """The failure budget is shut (429, upstream §5.6 brute force): `retry_after` is the
    whole seconds until the next attempt is allowed, sent as `Retry-After` by the
    handler as well as in `params`."""

    def __init__(
        self,
        detail: str,
        *,
        code: str,
        params: Mapping[str, object] | None = None,
        retry_after: int,
    ):
        super().__init__(detail, code=code, params=params)
        self.retry_after = retry_after


class UnavailableError(DomainError):
    """A dependency the request needs is unreachable — the OpenID Connect
    provider during a login (upstream §5.6, safe failure: new logins fail, existing
    sessions and tokens are untouched). 503."""
