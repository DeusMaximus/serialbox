"""The setup token: how an unclaimed instance meets its first administrator
(upstream §5.6, safe failure; upstream §5.7; upstream #188).

A fresh install starts **unclaimed** — no principal holds an administrator
membership, so no credential exists and every scoped route fails closed. The way in is a
high-entropy, single-use token the API **prints to its
own log at every start while the instance is unclaimed**, and nowhere else: the
log stream is the host operator's (upstream §5.3), so whoever can read it is whoever
should own the instance, and an operator who missed it restarts the container
rather than editing the database. `POST /auth/setup` presents it with the first
sign-in name and password; it is consumed by a successful claim and answers 410
afterwards.

The token lives in the process — its digest on `app.state` — never in the
database: a database backup must not carry a way in, and a claim decides under
the write gate whether an administrator exists, so a second process's token is
simply refused by the 410.
"""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass

from fastapi import FastAPI

from app.auth import credentials

STATE_ATTR = "setup_token"

log = logging.getLogger("serialbox.auth")


@dataclass
class SetupToken:
    """The digest of the token this process announced, or None once consumed or
    never issued (a claimed instance issues none)."""

    digest: str | None = None

    def issue(self) -> str:
        raw = credentials.new_token()
        self.digest = credentials.digest(raw)
        return raw

    def matches(self, presented: str) -> bool:
        if self.digest is None:
            return False
        return credentials.tokens_match(presented, self.digest)

    def consume(self) -> None:
        self.digest = None


class SetupCase(enum.Enum):
    """Which setup the token is for, as the service that decides the setup condition
    found it (#103). The banner says the one it is handed and never works it out."""

    #: No administrator yet: the claim creates the first one. Local mode's only case.
    FIRST_CLAIM = "first_claim"
    #: OIDC mode: an administrator exists with no `(issuer, subject)` (a switch from
    #: local mode, or `recovery rebind-oidc`). The sign-in is bound to it.
    BINDING = "binding"


def setup_token_state(app: FastAPI) -> SetupToken:
    state = getattr(app.state, STATE_ATTR, None)
    if state is None:
        state = SetupToken()
        setattr(app.state, STATE_ATTR, state)
    return state


def announce(
    app: FastAPI,
    *,
    case: SetupCase,
    setup_url: str,
    oidc_issuer: str | None = None,
) -> str:
    """Issue this process's token and print it. Called from the lifespan while the
    instance needs setting up: unclaimed, or in OIDC mode while an administrator is
    unbound (upstream #191), when the token is presented before the provider sign-in
    that binds. `case` is which of the two the caller's service found (#103); the
    line says that one. The return value is for tests, the log line is the product.

    A kept record (rule 20): fixed sentences, the configured address and issuer,
    and the token. Nothing from a request."""
    if oidc_issuer is None and case is SetupCase.BINDING:
        raise ValueError("binding is an OIDC-mode setup: name the issuer")
    raw = setup_token_state(app).issue()
    if oidc_issuer is None:
        state = "  This Serialbox instance has no administrator yet.\n"
        how = "enter this setup token with a sign-in name, a password and your reference currency:"
        then = "until the instance is claimed."
    elif case is SetupCase.BINDING:
        state = (
            "  This Serialbox instance has an administrator waiting to be\n"
            "  bound to an account at its identity provider.\n"
        )
        how = (
            f"enter this setup token, then sign in at {oidc_issuer}\n"
            "  — that account is bound to the administrator that exists:"
        )
        then = "until an identity is bound (AUTH_MODE=oidc)."
    else:
        state = "  This Serialbox instance has no administrator yet.\n"
        how = (
            f"enter this setup token, then sign in at {oidc_issuer}\n"
            "  — that account becomes the first administrator:"
        )
        then = "until an identity is bound (AUTH_MODE=oidc)."
    log.warning(
        "\n"
        "============================================================\n"
        "%s"
        "  Open %s and %s\n"
        "\n"
        "      %s\n"
        "\n"
        "  The token works once. A new one is printed at every start\n"
        "  %s\n"
        "============================================================",
        state,
        setup_url,
        how,
        raw,
        then,
    )
    return raw
