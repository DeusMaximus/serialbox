"""The first-claim e2e spec's own database (#90, #176), through the backend's own
settings: run from `backend/` in the backend's environment, as the spec does, so the URL
is never assembled twice and no Postgres client joins the frontend's dependencies.

    uv run python scripts/first_claim_database.py create|read|drop

- `create` drops the spec's database if it is there and creates it empty, then prints
  its URL;
- `read` prints the tenant's stored reference currency and every administrator's
  sign-in name, as JSON;
- `drop` drops it.

The spec's database is named after the configured one (`DATABASE_URL`, or the one the
`POSTGRES_*` values assemble), with `_first_claim` after it. Postgres reads a name by its
first 63 bytes, everywhere, `DROP DATABASE` included: a configured name of 63 bytes with
anything after it is the configured database. So a name that would not fit in 63 bytes is
the configured name cut to leave room for `_first_claim_` and a digest of the configured
name as Postgres reads it. The same database always gets the same name, so a run stopped
part-way leaves one the next run drops first. Whatever the name, every action refuses,
before it connects to anything, when it reads as the configured database's, and when the
configured URL names no database or carries a query option (`?database=` and its like
override what the path names, so the path the name was made from could be a decoy). Each
refusal is a fixed sentence on standard error, with status 2, and quotes no URL or name.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys

from sqlalchemy import NullPool, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings

#: The bytes of a name Postgres keeps: `NAMEDATALEN` less one, its default. A longer
#: name is cut to them, at a character's boundary, so two names that differ only past
#: them name one database.
NAME_BYTES = 63
SUFFIX = "_first_claim"
#: Hex digits of the digest a name too long for `SUFFIX` ends with.
DIGEST_CHARS = 12

NAMES_THE_CONFIGURED = (
    "Refused before dropping or creating anything: the first-claim spec's database would "
    "be the database the app's settings configure, as Postgres reads a name, by its first "
    "63 bytes. Give the configured database a name of its own (#176)."
)
URL_UNUSABLE = (
    "Refused before dropping or creating anything: the configured database URL "
    "(DATABASE_URL, or the one the POSTGRES_* values assemble) names no database or "
    "carries a query option, which can steer a connection to a database other than the "
    "one its path names. Give it a database name and no query option (#176)."
)
#: The status of a refusal: the helper was started wrongly, as a usage error is.
REFUSED = 2

ACTIONS = ("create", "read", "drop")


def as_postgres_reads(name: str) -> str:
    """The database a name reaches: its first 63 bytes, less a character they split."""
    return name.encode()[:NAME_BYTES].decode(errors="ignore")


def own_name(configured: str) -> str:
    """The spec's database for a configured name: `_first_claim` after it when that fits
    in 63 bytes, and otherwise the configured name cut to leave room for `_first_claim_`
    and the first hex digits of a digest of the configured name as Postgres reads it."""
    appended = configured + SUFFIX
    if len(appended.encode()) <= NAME_BYTES:
        return appended
    read = as_postgres_reads(configured)
    tail = f"{SUFFIX}_{hashlib.sha256(read.encode()).hexdigest()[:DIGEST_CHARS]}"
    head = read.encode()[: NAME_BYTES - len(tail)].decode(errors="ignore")
    return head + tail


def configured_url() -> URL:
    """The database the API would use, from the backend's own settings."""
    return make_url(get_settings().database_url)


class Refused(Exception):
    """An action refused before it connected to anything; its message is fixed."""


def own_url(configured: URL) -> URL:
    """The spec's database on the configured server, or `Refused` when it could be the
    configured database."""
    if configured.query or not configured.database:
        raise Refused(URL_UNUSABLE)
    own = configured.set(database=own_name(configured.database))
    if as_postgres_reads(own.database) == as_postgres_reads(configured.database):
        raise Refused(NAMES_THE_CONFIGURED)
    return own


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


async def _act(action: str, configured: URL, own: URL) -> str | None:
    if action in ("create", "drop"):
        engine = create_async_engine(
            configured.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
        )
        try:
            async with engine.connect() as conn:
                quoted = _quoted(own.database)
                await conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)")
                if action == "create":
                    await conn.exec_driver_sql(f"CREATE DATABASE {quoted}")
        finally:
            await engine.dispose()
        return own.render_as_string(hide_password=False) if action == "create" else None
    engine = create_async_engine(own, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            currencies = (
                (await conn.execute(text("SELECT reference_currency FROM tenant_settings")))
                .scalars()
                .all()
            )
            administrators = (
                (
                    await conn.execute(
                        text(
                            "SELECT p.login_name FROM principal p "
                            "JOIN membership m ON m.principal_id = p.id "
                            "WHERE m.role = 'administrator' ORDER BY p.login_name"
                        )
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await engine.dispose()
    return json.dumps(
        {"reference_currencies": list(currencies), "administrators": list(administrators)}
    )


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in ACTIONS:
        print("usage: first_claim_database.py create|read|drop", file=sys.stderr)
        return REFUSED
    configured = configured_url()
    try:
        own = own_url(configured)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return REFUSED
    printed = asyncio.run(_act(argv[0], configured, own))
    if printed is not None:
        print(printed)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
