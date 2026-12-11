"""What `tests/child_database.py` reads an environment as (#178).

The helper decides, before a test starts a process with an environment it assembled,
whether that process may reach the configured database. Each way a process finds its
database is driven here: the URL given, a blank one assembled from POSTGRES_*, one left
out so `.env` speaks, a query option, a URL naming no database, and one nothing can read.
"""

from __future__ import annotations

import pytest

from tests.child_database import CHOSEN, CONFIGURED, database_reached, reaches_the_configured
from tests.conftest import _CHOSEN_URL, _configured_url, as_postgres_reads

#: The configured database's name and the chosen one's, as this session holds them.
NAME = _configured_url.database
URL = "postgresql+asyncpg://u:p@db.example:5433/"
OTHER = "serialbox_178_elsewhere"


def test_the_names_differ():
    """The rows below mean something only if the two databases are two."""
    # As Postgres reads each: the configured name may be longer than the 63 bytes it keeps.
    assert as_postgres_reads(NAME) in CONFIGURED and CHOSEN == _CHOSEN_URL.database
    assert as_postgres_reads(CHOSEN) not in CONFIGURED and OTHER not in CONFIGURED


#: (label, the environment a process is started with, whether it may reach the
#: configured database).
ROWS = [
    # The URL the conftest set, as every inheriting child has it.
    ("chosen-url", {"DATABASE_URL": str(_CHOSEN_URL)}, False),
    ("configured-url", {"DATABASE_URL": URL + NAME}, True),
    (
        "configured-url-other-host",
        {"DATABASE_URL": f"postgresql+asyncpg://u:p@[::1]:1/{NAME}"},
        True,
    ),
    ("other-url", {"DATABASE_URL": URL + OTHER}, False),
    # Left out, the process reads `.env`'s, or assembles the configured URL.
    ("no-database-url", {}, True),
    ("no-database-url-postgres-db-given", {"POSTGRES_DB": OTHER}, True),
    # Blank: assembled from POSTGRES_*, `.env`'s POSTGRES_DB unless one is given (the shape
    # #178 found: the row gave none).
    ("blank-no-postgres-db", {"DATABASE_URL": ""}, True),
    ("blank-configured-postgres-db", {"DATABASE_URL": "", "POSTGRES_DB": NAME}, True),
    ("blank-chosen-postgres-db", {"DATABASE_URL": "", "POSTGRES_DB": CHOSEN}, False),
    ("blank-other-postgres-db", {"DATABASE_URL": "", "POSTGRES_DB": OTHER}, False),
    # An empty POSTGRES_DB names no database: asyncpg asks for PGDATABASE, else the user's.
    (
        "blank-empty-postgres-db-user-named-so",
        {"DATABASE_URL": "", "POSTGRES_DB": "", "POSTGRES_USER": NAME},
        True,
    ),
    (
        "blank-empty-postgres-db-pgdatabase",
        {"DATABASE_URL": "", "POSTGRES_DB": "", "POSTGRES_USER": OTHER, "PGDATABASE": NAME},
        True,
    ),
    (
        "blank-empty-postgres-db-other-user",
        {"DATABASE_URL": "", "POSTGRES_DB": "", "POSTGRES_USER": OTHER},
        False,
    ),
    # A URL naming no database: the same default.
    ("url-no-database-user-named-so", {"DATABASE_URL": f"postgresql+asyncpg://{NAME}@db/"}, True),
    (
        "url-no-database-pgdatabase",
        {"DATABASE_URL": f"postgresql+asyncpg://{OTHER}@db/", "PGDATABASE": NAME},
        True,
    ),
    ("url-no-database-other-user", {"DATABASE_URL": f"postgresql+asyncpg://{OTHER}@db/"}, False),
    ("url-no-database-no-user", {"DATABASE_URL": "postgresql+asyncpg://db/"}, True),
    # A query option can steer the connection past the path's name.
    ("query-option", {"DATABASE_URL": URL + OTHER + f"?database={NAME}"}, True),
    ("query-option-harmless-looking", {"DATABASE_URL": URL + OTHER + "?ssl=disable"}, True),
    # Nothing can read it, the engine and Alembic included: no database is reached.
    ("unreadable", {"DATABASE_URL": "not a url"}, False),
    ("unreadable-port", {"DATABASE_URL": f"postgresql+asyncpg://u:p@db:port/{NAME}"}, False),
]


@pytest.mark.parametrize(("env", "reaches"), [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_what_a_process_may_reach(env, reaches):
    assert reaches_the_configured(env) is reaches


def test_a_name_is_read_as_postgres_reads_it():
    """Postgres keeps a name's first 63 bytes, at a character's boundary."""
    long = "a" * 62 + "é" + "tail"
    assert database_reached({"DATABASE_URL": "", "POSTGRES_DB": long}) == "a" * 62
    assert database_reached({"DATABASE_URL": URL + "b" * 70}) == "b" * 63


def test_an_unreadable_url_reaches_nothing():
    assert database_reached({"DATABASE_URL": "not a url"}) is None
