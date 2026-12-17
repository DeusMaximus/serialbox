"""The MCP OAuth proxy's state table — what both of its writers agree on (upstream #214).

`mcp_oauth_state` (Alembic-owned; never portable, rule 21) is one key-value
table holding FastMCP's seven collections. Two writers reach it: the proxy in
`app/auth/mcp_oauth.py`, on every OAuth transition, and the host-side
`recovery rebind-oidc` (`app/services/oidc.py`), which purges the grants of an
owner the instance no longer trusts. The proxy imports the service module, so
the service cannot import the proxy; what both need lives here — the collection
names and which of them are *a grant's*, the grant lock's key, the storage key
and the store itself — so neither side carries a private copy that can drift.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, SupportsFloat
from urllib.parse import quote

import asyncpg
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from key_value.aio._utils.managed_entry import ManagedEntry
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from sqlalchemy.engine import make_url

from app.config import Settings
from app.models import MCP_OAUTH_STATE_TABLE
from app.services.audit import external_reference
from app.services.text import is_storable_text

log = logging.getLogger("serialbox.auth")

# --- the collections ----------------------------------------------------------------------

#: The grant record — the provider's token set for one link, keyed by the grant
#: id. FastMCP's own name for the collection; the record gate's adapter reads and
#: writes this same one.
GRANT_COLLECTION = "mcp-upstream-tokens"
#: Issued token id (JTI) → the grant record it was minted on.
JTI_COLLECTION = "mcp-jti-mappings"
#: Refresh-token metadata, keyed by the token's hash.
REFRESH_COLLECTION = "mcp-refresh-tokens"
#: An authorization code the client has not yet exchanged — it already carries
#: the provider's token response (`idp_tokens`) for whoever signed in, so the
#: rebind reads it for what to revoke at the provider, as it does a grant.
CODE_COLLECTION = "mcp-authorization-codes"
#: Dynamically registered clients (RFC 7591).
CLIENT_COLLECTION = "mcp-oauth-proxy-clients"
#: Consent transactions in flight.
TRANSACTION_COLLECTION = "mcp-oauth-transactions"
#: The consent page's CSRF tokens, keyed by the token's hash: one per render of the page.
CSRF_COLLECTION = "mcp-consent-csrf-tokens"

#: Every collection the proxy keeps in the table: what it builds an adapter for, each a
#: collection whose unreadable row reads as absent (#169). A collection FastMCP adds is
#: not here, and the proxy refuses to build until it is.
STATE_COLLECTIONS: frozenset[str] = frozenset(
    {
        GRANT_COLLECTION,
        JTI_COLLECTION,
        REFRESH_COLLECTION,
        CODE_COLLECTION,
        CLIENT_COLLECTION,
        TRANSACTION_COLLECTION,
        CSRF_COLLECTION,
    }
)

#: The one record a stored value this instance cannot read writes (#169): the store's read
#: of a value Python cannot parse or that is no object, and an adapter's of one that is not
#: its record. It names the collection, one of the server's constants, and nothing of the
#: value or of the error that refused it (rule 20).
UNREADABLE_VALUE = "MCP OAuth: a stored value of %s could not be read; read as absent"


def read_as_absent(collection: object) -> None:
    """Record that a stored value of `collection` was read as absent (`UNREADABLE_VALUE`)."""
    log.warning(
        UNREADABLE_VALUE,
        collection if collection in STATE_COLLECTIONS else "another collection",
    )


#: The collections that are *a grant's* — every row of them names, maps to or
#: holds an upstream credential — and so what a rebind purges. A registered
#: client and a consent transaction belong to no grant and stay: the client can
#: link again, and a consent the new owner completes is checked at issuance.
GRANT_COLLECTIONS: frozenset[str] = frozenset(
    {GRANT_COLLECTION, JTI_COLLECTION, REFRESH_COLLECTION, CODE_COLLECTION}
)

#: What an `auth.mcp_grant_revoked` row's `ended_by` says when the rebind, not a
#: client at `/mcp/revoke` or the provider's refresh response, ended the grant.
ENDED_BY_REBIND = "rebind"
#: …and when a change of sign-in binding ended it (#101): `OIDC_ISSUER` names another
#: issuer than the grant's, or the instance runs in local mode, which issues none. The
#: start that sees the change purges the grant, and a use or a refresh that meets it
#: first ends it there; neither asks the old provider anything.
ENDED_BY_BINDING_CHANGE = "binding_changed"

# --- the client records' bounds (upstream #221 item 2)
# ---------------------------------------------

#: A client record's lifetime until a grant links it: a registration nobody
#: authorized, a CIMD document nobody linked, expires after this; issuance
#: makes the record permanent (`ClientRecords.keep`). A day covers a client
#: that registers now and whose owner completes the browser leg later.
UNLINKED_CLIENT_TTL_SECONDS = 24 * 60 * 60
#: Live client records the collection holds at most, linked and unlinked
#: together: a registration past it is refused until unlinked ones expire.
#: Each is bounded by the registration body budget, so this bounds the bytes.
MAX_CLIENT_RECORDS = 1024
#: How often, at most, the expired rows of every collection are deleted — the
#: adapter reads an expired row as absent but never removes it.
CULL_INTERVAL_SECONDS = 60.0

# --- the grant lock -----------------------------------------------------------------------

#: Postgres advisory-lock namespace for the grant lock — the two-int4 form,
#: which cannot collide with the write gate's single int8 key; spells "moa",
#: so it is recognisable in `pg_locks`.
GRANT_LOCK_NAMESPACE = 0x6D6F61


def lock_key(handle: str) -> int:
    """A grant handle as the int4 half of an advisory-lock key. Derived here, not
    by `hashtext` in SQL: the handle can be a secret (an authorization code),
    and the engine's DEBUG log would otherwise print it as a bound parameter."""
    return int.from_bytes(hashlib.sha256(handle.encode()).digest()[:4], "big", signed=True)


# --- the store ----------------------------------------------------------------------------

#: Connections the state store may hold: the proxy touches it a handful of
#: times per request, on one owner's traffic.
STATE_STORE_POOL_SIZE = 2
#: HKDF salt for the storage key — distinct from anything FastMCP derives from
#: the same material, so the signing key and the encryption key differ.
STORAGE_KEY_SALT = b"serialbox-mcp-oauth-state"


class OAuthStateStore(PostgreSQLStore):
    """The `py-key-value-aio` PostgreSQL adapter over the app's own database,
    with a pool sized for the proxy's traffic (the library's default opens
    ten connections). The table exists before first use — Alembic owns it — so
    the adapter's `CREATE TABLE IF NOT EXISTS` never runs. Two queries of its
    own (upstream #221 item 2): the live count of a collection, and the cull of every
    expired row — the adapter treats an expired row as absent and leaves it."""

    async def _create_pool(self) -> asyncpg.Pool:
        assert self._url is not None
        # Pass the URL's explicit port as a keyword argument too (#132): asyncpg's
        # `_parse_hostlist` reads ambient `PGPORT` and hands it to `int()` whenever the
        # `port` kwarg is None, even when the DSN authority already carries `:port`, so a
        # malformed `PGPORT` would raise `ValueError` quoting it in the store alone.
        port = make_url(self._url).port
        return await asyncpg.create_pool(
            self._url,
            port=port,
            min_size=1,
            max_size=STATE_STORE_POOL_SIZE,
        )

    # A client names the keys it asks about (`client_id`, a code, a transaction), and
    # a NUL in one was a 500 from Postgres on anonymous routes (upstream #346). No row can have
    # such a key, so the lookup's honest answer is the protocol's own "no such thing".
    # Nothing else needs the guard: the proxy mints every key it stores under, and it
    # deletes only what a lookup has just found.
    async def _get_managed_entry(self, *, key: str, collection: str) -> ManagedEntry | None:
        if not is_storable_text(key):
            return None
        return await self._read_entry(key=key, collection=collection)

    # The adapter's own read, with the row's value read by `parse_stored` (#169). The
    # library's parse catches what `json.loads` raises for text that is not JSON and
    # refuses a value that is not an object, as exceptions the proxy's routes did not
    # catch: a value Postgres keeps as `jsonb` and Python cannot parse (a number past
    # Python's limit on an integer's digits, nesting past the parser's depth) and a value
    # that is a scalar or an array were each a 500 on refresh and revocation. Such a row
    # is one this instance cannot read, as one another signing key wrote is: it reads as
    # absent, so each route answers what the protocol answers for a record it does not
    # hold, and nothing of the value or the error is kept (rule 20). Every read the store
    # makes of a value, for every collection, is this one: the library's batch reads call
    # it key by key.
    async def _read_entry(self, *, key: str, collection: str) -> ManagedEntry | None:
        row = await self._initialized_pool.fetchrow(
            f"SELECT value, created_at, expires_at FROM {self._table_name} "  # noqa: S608
            "WHERE collection = $1 AND key = $2",
            collection,
            key,
        )
        if row is None:
            return None
        value = parse_stored(row["value"])
        if not isinstance(value, dict):
            read_as_absent(collection)
            return None
        return ManagedEntry(value=value, created_at=row["created_at"], expires_at=row["expires_at"])

    async def holds_live(self, collection: str, key: str) -> bool:
        """Whether `collection` holds a row under `key` that has not expired, by the
        database's clock, whatever its value: what tells a row a read could not open from
        no row at all (#169). Its keys are the proxy's own: a grant id, a token id from
        the proxy's signed token, a token's hash."""
        await self.setup()
        pool = self._initialized_pool
        return bool(
            await pool.fetchval(
                f"SELECT EXISTS (SELECT 1 FROM {self._table_name} "  # noqa: S608
                "WHERE collection = $1 AND key = $2 "
                "AND (expires_at IS NULL OR expires_at > now()))",
                collection,
                key,
            )
        )

    async def count_live(self, collection: str) -> int:
        """Rows of `collection` that have not expired."""
        await self.setup()
        pool = self._initialized_pool
        return await pool.fetchval(
            f"SELECT count(*) FROM {self._table_name} "  # noqa: S608 — the name is Alembic's
            "WHERE collection = $1 AND (expires_at IS NULL OR expires_at > now())",
            collection,
        )

    async def cull_expired(self, collection: str | None = None) -> int:
        """Delete every expired row — of one collection, or of all; returns how
        many."""
        await self.setup()
        pool = self._initialized_pool
        if collection is None:
            result = await pool.execute(
                f"DELETE FROM {self._table_name} "  # noqa: S608 — the name is Alembic's
                "WHERE expires_at IS NOT NULL AND expires_at < now()"
            )
        else:
            result = await pool.execute(
                f"DELETE FROM {self._table_name} "  # noqa: S608 — the name is Alembic's
                "WHERE collection = $1 AND expires_at IS NOT NULL AND expires_at < now()",
                collection,
            )
        # asyncpg answers the command tag: "DELETE <n>".
        return int(result.rsplit(" ", 1)[-1])


def storage_key(signing_key: bytes) -> bytes:
    """The Fernet key for the state store's values, HKDF-derived from the
    signing key under a storage-specific salt."""
    derived = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=STORAGE_KEY_SALT, info=b"Fernet"
    ).derive(signing_key)
    return base64.urlsafe_b64encode(derived)


def asyncpg_dsn(database_url: str) -> str:
    """The SQLAlchemy URL (`postgresql+asyncpg://…`) as the DSN asyncpg takes.

    asyncpg percent-decodes the host, which SQLAlchemy does not: a zone id's `%`
    is written `%25` here, RFC 6874's spelling, or `fe80::1%12` would reach the
    resolver as `fe80::1` and a control character (upstream #299). Every `%` is encoded,
    an explicit DATABASE_URL's included, so the store reads exactly the host the
    engine reads. An RFC 6874 `%25` in an explicit URL is a zone beginning `25` to
    both, and is never decoded first: that would break a real zone `%25`.

    SQLAlchemy's `make_url` does not percent-decode the database path and does not
    treat `#` as a fragment or strip tabs/newlines, whereas asyncpg's DSN parser
    passes the DSN through `urllib.parse.urlparse` and `unquote`: a `#` in the
    database name dropped the entire query (`ssl`, `target_session_attrs`), `%XX`
    was decoded, and `\\t`/`\\r`/`\\n` were stripped. Percent-encoding the database
    path (`quote(url.database, safe="")`) preserves both the database name and the
    query identically across both readers; an empty database (`""`, trailing `/` with
    no name) is cleared to `None` so asyncpg applies the same fallback SQLAlchemy's
    `translate_connect_args` does (#132).

    SQLAlchemy's asyncpg dialect takes `ssl` in the URL query and hands it to
    `asyncpg.connect(ssl=…)`, while asyncpg's own DSN parser reads `sslmode` and sends
    `ssl` to Postgres as a server setting, which Postgres refuses (#132). Rewrite `ssl`
    to `sslmode` here so both readers negotiate the same TLS mode."""
    url = make_url(database_url).set(drivername="postgresql")
    if url.host and "%" in url.host:
        url = url.set(host=url.host.replace("%", "%25"))
    if url.database:
        url = url.set(database=quote(url.database, safe=""))
    elif url.database == "":
        url = url._replace(database=None)
    if "ssl" in url.query:
        query = dict(url.query)
        query["sslmode"] = query.pop("ssl")
        url = url.set(query=query)
    return url.render_as_string(hide_password=False)


# --- a grant's attribution (#124) ---------------------------------------------------------

#: The key, beside the encrypted envelope in a grant record's stored value, of what the
#: grant's ending is audited with: the tenant it was issued in and its client's
#: fingerprint, the two things an `auth.mcp_grant_revoked` row shows of it. Kept outside
#: the envelope so that a purge reads them whatever signing key the instance has, or
#: none (#124): local mode needs no key, and a record another key wrote cannot be
#: opened. It is part of the grant's own row, so it is written by the statement that
#: writes the record (at issuance, and again at every refresh), deleted by the one that
#: deletes it, and expires with it.
ATTRIBUTION_KEY = "serialbox_attribution"
#: The shape `audit.external_reference` gives a client id: the only client text an
#: attribution holds, and the only one a purge believes of what it reads.
_CLIENT_REFERENCE = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class GrantAttribution:
    """What a grant stores beside its record: the tenant the grant was issued in, and
    its client's fingerprint (`audit.external_reference`), never the client id itself.
    Neither is a credential: the row it is stored in already shows both."""

    tenant_id: uuid.UUID
    client: str

    def stored(self) -> dict[str, str]:
        return {"tenant_id": str(self.tenant_id), "client": self.client}


def tenant_uuid(value: object) -> uuid.UUID | None:
    """A tenant id as a record or an attribution holds it, or None for anything else."""
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def grant_attribution(record: Mapping[str, Any]) -> GrantAttribution | None:
    """A grant record's attribution, as written: the tenant it names and its client id's
    fingerprint. None for a record that names no tenant, which has nothing to attribute
    its ending to."""
    tenant_id = tenant_uuid(record.get("tenant_id"))
    if tenant_id is None:
        return None
    return GrantAttribution(tenant_id, external_reference(str(record.get("client_id") or "")))


def parse_stored(stored: str | bytes) -> object:
    """JSON text a row of the state table holds, as Python reads it, or None for text
    Python cannot read (#142): the one place a reader of the table parses what it read,
    the store's own read for the proxy (`OAuthStateStore._read_entry`, #169) and, in the
    caller's transaction, a whole stored value (`state_value_opener`), the
    attribution beside a record (`oidc._attributions`), or the payload of the id_token a
    pending code's stored provider response holds (`oidc._code_issuer`), which nothing
    verifies before the exchange. Postgres keeps as `jsonb` what Python's parser
    refuses: a number past Python's limit on an integer's digits (`ValueError`), arrays
    or objects nested past the depth the parser reaches (`RecursionError`), and text that
    is not JSON at all or bytes that encode no text (`ValueError`: a row should hold
    neither, and an id_token's payload can be either). None is also what JSON's `null`
    reads as, which every reader of this takes as nothing to believe alike. Nothing of
    the text or the error is kept (rule 20)."""
    try:
        return json.loads(stored)
    except (ValueError, RecursionError):
        return None


def stored_attribution(stored: object) -> GrantAttribution | None:
    """The attribution a grant row stores beside its record (`ATTRIBUTION_KEY`), read
    without opening the record. None for a row that stores none, which a grant issued
    before #124 does not, or one whose shape is not the one written: a tenant id that is
    a canonical UUID and a client fingerprint, and nothing else. What is believed of it
    is text the server made, so a purge never writes into the security-event log what the
    row did not get from the server (rule 20)."""
    if not isinstance(stored, dict) or set(stored) != {"tenant_id", "client"}:
        return None
    tenant_id, client = tenant_uuid(stored["tenant_id"]), stored["client"]
    if tenant_id is None or stored["tenant_id"] != str(tenant_id):
        return None
    if not isinstance(client, str) or not _CLIENT_REFERENCE.fullmatch(client):
        return None
    return GrantAttribution(tenant_id, client)


class AttributingEncryptionWrapper(FernetEncryptionWrapper):
    """The store's encrypting wrapper, which also writes a grant record's attribution
    beside its envelope (#124). Every value is encrypted as the library encrypts it; a
    value of the grant collection gets `ATTRIBUTION_KEY` too, made from the record being
    written, so whichever writer puts a grant record (the record gate, or a path of the
    SDK's this module has not enumerated) writes its attribution in the same statement.
    The envelope's own two keys are all the library reads back: a read ignores the
    attribution."""

    def _envelope(self, value: Mapping[str, Any], collection: str | None) -> dict[str, Any]:
        envelope = self._encrypt_value(dict(value))
        if collection == GRANT_COLLECTION:
            attribution = grant_attribution(value)
            if attribution is not None:
                envelope[ATTRIBUTION_KEY] = attribution.stored()
        return envelope

    async def put(
        self,
        key: str,
        value: Mapping[str, Any],
        *,
        collection: str | None = None,
        ttl: SupportsFloat | None = None,
    ) -> None:
        return await self.key_value.put(
            key=key, value=self._envelope(value, collection), collection=collection, ttl=ttl
        )

    async def put_many(
        self,
        keys: Sequence[str],
        values: Sequence[Mapping[str, Any]],
        *,
        collection: str | None = None,
        ttl: SupportsFloat | None = None,
    ) -> None:
        return await self.key_value.put_many(
            keys=keys,
            values=[self._envelope(value, collection) for value in values],
            collection=collection,
            ttl=ttl,
        )


def build_state_store(settings: Settings) -> tuple[OAuthStateStore, FernetEncryptionWrapper]:
    """The store and its encrypting wrapper for `settings`: the proxy's, and the
    rebind's when it reads the grant records it is about to purge. The wrapper writes
    a grant record's attribution beside it (`AttributingEncryptionWrapper`, #124)."""
    store = OAuthStateStore(
        url=asyncpg_dsn(settings.database_url), table_name=MCP_OAUTH_STATE_TABLE
    )
    wrapped = AttributingEncryptionWrapper(
        key_value=store,
        fernet=Fernet(storage_key(settings.mcp_oauth_signing_key_bytes)),
        raise_on_decryption_error=False,
    )
    return store, wrapped


def state_value_opener(settings: Settings) -> Callable[[str], dict | None]:
    """A row's stored value opened as the store opens it, for a reader that reads the row
    in its own transaction (`oidc._purge_mcp_grants`, #125): the JSON the adapter keeps
    in `value`, decrypted by the wrapper `build_state_store` builds for `settings`, which
    connects to nothing until it is used. None for a value this instance cannot open,
    which another signing key wrote, and for one Python cannot parse (`parse_stored`,
    #142), which the store's own read refuses too. It says nothing of expiry: the store
    would read an expired row as absent by the process's clock, and the reader's own query
    decides which rows are live, by the database's."""
    _, wrapped = build_state_store(settings)

    def open_value(stored: str) -> dict | None:
        value = parse_stored(stored)
        if not isinstance(value, dict):
            return None
        # The wrapper's own decryption, which its `get` applies to what the store reads;
        # it answers None for what it cannot decrypt (`raise_on_decryption_error=False`).
        opened = wrapped._decrypt_value(value)  # noqa: SLF001
        return opened if isinstance(opened, dict) else None

    return open_value
