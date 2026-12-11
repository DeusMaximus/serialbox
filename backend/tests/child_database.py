"""The database a process a test starts can reach (#178).

`tests/conftest.py` holds the suite's own fixtures and connections to the database it
chose (#170). A process a test starts with an environment it assembled is not held by
that guard: it builds its own settings, and a row that blanks `DATABASE_URL` has it
assemble a URL from `POSTGRES_*`, whose `POSTGRES_DB` is the configured database's name
unless the test gives it another. Such a test gives every child a database of the
suite's own (`CHOSEN`) and asserts, before the child runs, that the environment it hands
over reaches no name the configured database goes by, as Postgres reads a name.
"""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.config import Settings
from tests.conftest import _CHOSEN_URL, _configured_url, as_postgres_reads

#: The database this session was told it may destroy: a child given it reaches that one.
CHOSEN = _CHOSEN_URL.database

#: The settings as the operator configured them, read the way a child reads them: its
#: environment over `.env`. Read once, here, after the conftest set `DATABASE_URL` to the
#: chosen URL, which changes none of the `POSTGRES_*` values.
_CONFIGURED_SETTINGS = Settings()

#: Every name the configured database goes by, as Postgres reads one: the configured
#: URL's, and `POSTGRES_DB`, which a child whose `DATABASE_URL` is blank assembles from.
CONFIGURED = frozenset(
    as_postgres_reads(name) for name in (_configured_url.database, _CONFIGURED_SETTINGS.postgres_db)
)


def database_reached(env: Mapping[str, str]) -> str | None:
    """The database a process started with exactly `env` connects to, as Postgres reads
    its name, read as `app.config` and the engine read the settings. `None` when the URL
    is one SQLAlchemy cannot read: the engine and Alembic read it with `make_url` too, so
    such a process reaches no database.

    Where the process would fall back on what `env` leaves out (no `DATABASE_URL` at all,
    so `.env`'s; a blank one with no `POSTGRES_DB`, so `.env`'s or the default), or where
    a query option could steer the connection past the URL's path, the answer is the
    configured database: that is what such a process may reach. A URL that names no
    database reaches the one asyncpg defaults to: `PGDATABASE`, else the user's name; with
    no user either, the configured database."""
    if "DATABASE_URL" not in env:
        return as_postgres_reads(_configured_url.database)
    if not env["DATABASE_URL"]:
        if "POSTGRES_DB" not in env:
            return as_postgres_reads(_CONFIGURED_SETTINGS.postgres_db)
        user = env.get("POSTGRES_USER", _CONFIGURED_SETTINGS.postgres_user)
        return _named(env["POSTGRES_DB"], user, env)
    try:
        url = make_url(env["DATABASE_URL"])
    except (ArgumentError, ValueError):
        return None
    if url.query:
        return as_postgres_reads(_configured_url.database)
    return _named(url.database, url.username, env)


def _named(database: str | None, user: str | None, env: Mapping[str, str]) -> str:
    """The name a connection asks for: the database named, else asyncpg's default."""
    name = database or env.get("PGDATABASE") or user or env.get("PGUSER")
    return as_postgres_reads(name) if name else as_postgres_reads(_configured_url.database)


def reaches_the_configured(env: Mapping[str, str]) -> bool:
    """Whether a process started with exactly `env` may reach the configured database."""
    return database_reached(env) in CONFIGURED
