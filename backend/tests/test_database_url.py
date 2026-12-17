"""The database URL assembled from POSTGRES_* (upstream #299), and its way into alembic (upstream
#300).

`Settings._assemble_database_url` writes one URL; its readers do not read a host
the same way, so each is asserted on what it actually receives:

- **SQLAlchemy** (`app/db.py`, `tests/conftest.py`) takes the bracketed host
  verbatim — `make_url` does not percent-decode it — and its asyncpg dialect hands
  that string to `asyncpg.connect(host=…)`. A zone id stays raw: `[fe80::1%eth0]`.
  RFC 6874's `%25` would parse, and reach the resolver as `fe80::1%25eth0`.
- **asyncpg's own DSN parser** (`app/auth/mcp_oauth_state.asyncpg_dsn`, the MCP
  OAuth state store) percent-decodes the host, so there the zone is `%25`.
- **alembic** (`alembic/env.py`) stores the URL in a ConfigParser, which
  interpolates `%` — a percent-encoded password, a zone id.

Pure, no database: the alembic leg runs offline (`--sql`), which parses the URL
and writes the DDL without connecting.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest
from asyncpg.connect_utils import (
    SessionAttribute,
    SSLMode,
    _parse_connect_arguments,
    _parse_connect_dsn_and_args,
)
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql.asyncpg import dialect as asyncpg_dialect
from sqlalchemy.engine import make_url

from app.auth.mcp_oauth_state import OAuthStateStore, asyncpg_dsn
from app.config import Settings
from tests.child_database import reaches_the_configured

BACKEND = Path(__file__).resolve().parents[1]

PORT = 6543
DATABASE = "serialbox_299"

#: POSTGRES_HOST as written, and the host every reader must end up with.
HOSTS = [
    ("127.0.0.1", "127.0.0.1"),
    ("db", "db"),
    ("localhost", "localhost"),
    ("::1", "::1"),
    ("2001:db8::1", "2001:db8::1"),
    ("[::1]", "::1"),
    ("fe80::1%eth0", "fe80::1%eth0"),
    # A numeric zone (an interface index): two hex digits after the `%`, which a
    # percent-decoder turns into one control character if the zone reaches it raw.
    ("fe80::1%12", "fe80::1%12"),
    # A zone that begins `25` (interface 25). The engine reads it raw, so no reader may
    # take its `%25` for RFC 6874's escaped `%` (GLM's round-1 remedy for finding 2).
    ("fe80::1%25", "fe80::1%25"),
    ("[fe80::1%eth0]", "fe80::1%eth0"),
    ("::ffff:127.0.0.1", "::ffff:127.0.0.1"),
    ("2001:DB8::1", "2001:DB8::1"),
]

#: (user, password): the plain pair, and one that must be percent-encoded — `@`, `/`
#: and `:` split a URL's authority, `%` is what ConfigParser interpolates (upstream #300), and
#: a space is the one character SQLAlchemy's renderer leaves raw.
CREDENTIALS = [
    ("serialbox", "serialbox"),
    ("sb@x:user", "p@ss w/%rd:+=#?"),
]


def _settings(host: str, user: str = "serialbox", password: str = "serialbox") -> Settings:
    # `_env_file=None` and an explicit `database_url=""`: a developer's .env, or the
    # DATABASE_URL conftest exports, must not stand in for the assembled URL.
    return Settings(
        _env_file=None,
        database_url="",
        postgres_host=host,
        postgres_port=PORT,
        postgres_db=DATABASE,
        postgres_user=user,
        postgres_password=password,
    )


@pytest.mark.parametrize(("user", "password"), CREDENTIALS)
@pytest.mark.parametrize(("setting", "host"), HOSTS)
def test_assembled_url_round_trips_through_sqlalchemy(setting, host, user, password):
    url = make_url(_settings(setting, user, password).database_url)

    assert url.drivername == "postgresql+asyncpg"
    assert url.host == host
    assert url.port == PORT
    assert url.database == DATABASE
    assert url.username == user
    assert url.password == password


@pytest.mark.parametrize(("setting", "host"), HOSTS)
def test_engine_hands_asyncpg_the_bare_host(setting, host):
    # What `create_async_engine` passes to `asyncpg.connect` — the resolver sees
    # this string, so brackets or an encoded zone here are a failed connect.
    _, kwargs = asyncpg_dialect().create_connect_args(make_url(_settings(setting).database_url))

    assert kwargs["host"] == host
    assert kwargs["port"] == PORT


def _asyncpg_reads(dsn: str):
    """The (addresses, params) asyncpg makes of a DSN string: the parser
    `asyncpg.create_pool` runs on the MCP OAuth state store's DSN."""
    return _parse_connect_dsn_and_args(
        dsn=dsn,
        host=None,
        port=None,
        user=None,
        password=None,
        passfile=None,
        database=None,
        ssl=None,
        service=None,
        servicefile=None,
        direct_tls=None,
        server_settings=None,
        target_session_attrs=None,
        krbsrvname=None,
        gsslib=None,
    )


@pytest.mark.parametrize(("user", "password"), CREDENTIALS)
@pytest.mark.parametrize(("setting", "host"), HOSTS)
def test_state_store_dsn_round_trips_through_asyncpg(setting, host, user, password):
    addrs, params = _asyncpg_reads(asyncpg_dsn(_settings(setting, user, password).database_url))

    assert addrs == [(host, PORT)]
    assert params.user == user
    assert params.password == password
    assert params.database == DATABASE


def test_default_host_is_loopback_ipv4(monkeypatch):
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    settings = Settings(_env_file=None, database_url="")

    assert make_url(settings.database_url).host == "127.0.0.1"


@pytest.mark.parametrize(
    "setting", ["db:5433", "127.0.0.1:5432", "[::1]:5432", "[db:5433]", "::zz"]
)
def test_a_colon_outside_an_ipv6_literal_is_refused(setting):
    # The port is POSTGRES_PORT. Unrefused, `db:5433` would be bracketed as if it
    # were an address and fail at the resolver, far from the setting that caused it.
    with pytest.raises(ValidationError, match="POSTGRES_HOST"):
        _settings(setting)


def test_an_explicit_database_url_is_left_alone():
    # POSTGRES_HOST is only read to assemble the URL; set DATABASE_URL and the
    # host is inert, so a stale or odd value there refuses nothing.
    explicit = "postgresql+asyncpg://someone:secret@[2001:db8::7]:5433/elsewhere"
    settings = Settings(_env_file=None, database_url=explicit, postgres_host="db:5433")

    assert settings.database_url == explicit


#: An explicit DATABASE_URL, used as written. The engine reads its bracketed host
#: verbatim, so the state store must read that same host whatever the spelling —
#: RFC 6874's `%25` included, which the engine takes as a zone beginning `25`. On
#: `main` the two disagreed there: the state store decoded what the engine did not.
EXPLICIT_URLS = [
    "postgresql+asyncpg://u:p@[fe80::1%eth0]:5433/d",
    "postgresql+asyncpg://u:p@[fe80::1%25eth0]:5433/d",
    "postgresql+asyncpg://u:p@[fe80::1%12]:5433/d",
    "postgresql+asyncpg://u:p@[2001:db8::7]:5433/d",
    "postgresql+asyncpg://u:p@db.example:5433/d",
]


@pytest.mark.parametrize("url", EXPLICIT_URLS)
def test_state_store_reads_the_host_the_engine_reads(url):
    settings = Settings(_env_file=None, database_url=url)
    _, engine = asyncpg_dialect().create_connect_args(make_url(settings.database_url))
    addrs, _ = _asyncpg_reads(asyncpg_dsn(settings.database_url))

    assert settings.database_url == url
    assert addrs == [(engine["host"], engine["port"])]


#: env.py run for real, in a fresh interpreter (it reads `get_settings()`, which
#: this process has cached): offline, so it parses the URL without connecting,
#: then the URL read back the way each mode reads it — `get_main_option` offline,
#: `get_section` online (the dict `async_engine_from_config` is given).
_ALEMBIC_PROBE = """
import io, json, sys
from alembic import command
from alembic.config import Config
from app.config import get_settings

cfg = Config("alembic.ini", output_buffer=io.StringIO())
command.upgrade(cfg, "head", sql=True)
with open(sys.argv[1], "w") as out:
    json.dump(
        {
            "assembled": get_settings().database_url,
            "offline": cfg.get_main_option("sqlalchemy.url"),
            "online": cfg.get_section(cfg.config_ini_section)["sqlalchemy.url"],
            "ddl": "CREATE TABLE principal" in cfg.output_buffer.getvalue(),
        },
        out,
    )
"""


@pytest.mark.parametrize(
    ("setting", "host", "user", "password"),
    [
        ("127.0.0.1", "127.0.0.1", *CREDENTIALS[1]),  # upstream #300 alone
        ("::1", "::1", *CREDENTIALS[0]),  # upstream #299 alone
        ("2001:db8::1", "2001:db8::1", *CREDENTIALS[1]),
        ("fe80::1%eth0", "fe80::1%eth0", *CREDENTIALS[0]),  # a `%` from the host
    ],
)
def test_alembic_reads_the_url_it_was_given(tmp_path, setting, host, user, password):
    result = tmp_path / "alembic.json"
    env = {
        **os.environ,
        "DATABASE_URL": "",
        "POSTGRES_HOST": setting,
        "POSTGRES_PORT": str(PORT),
        "POSTGRES_DB": DATABASE,
        "POSTGRES_USER": user,
        "POSTGRES_PASSWORD": password,
    }
    # Offline, so nothing connects; and the database it renders for is not the configured
    # one's, as Postgres reads a name, whatever its host (#178).
    assert not reaches_the_configured(env)
    run = subprocess.run(
        [sys.executable, "-c", _ALEMBIC_PROBE, str(result)],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stderr[-2000:]

    seen = json.loads(result.read_text())
    assert seen["ddl"]
    assert make_url(seen["assembled"]).host == host
    assert seen["offline"] == seen["assembled"]
    assert seen["online"] == seen["assembled"]


# --- #132: query allowlist and port parity across the engine and the state store --------


def _engine_reads(database_url: str):
    """What SQLAlchemy's asyncpg dialect hands `asyncpg.connect`, parsed by asyncpg."""
    args, kw = asyncpg_dialect().create_connect_args(make_url(database_url))
    kw = dict(kw)
    kw.pop("async_fallback", False)
    kw.pop("async_creator_fn", None)
    kw.pop("prepared_statement_cache_size", 100)
    kw.pop("prepared_statement_name_func", None)
    bound = inspect.signature(asyncpg.connect).bind(*args, **kw)
    bound.apply_defaults()
    arguments = {
        k: v
        for k, v in bound.arguments.items()
        if k not in {"loop", "timeout", "connection_class", "record_class"}
    }
    return _parse_connect_arguments(**arguments)


def _store_reads(database_url: str):
    """What `OAuthStateStore._create_pool` hands `asyncpg.create_pool`, parsed by asyncpg."""
    dsn = asyncpg_dsn(database_url)
    port = make_url(dsn).port
    bound = inspect.signature(asyncpg.connect).bind(dsn, port=port)
    bound.apply_defaults()
    arguments = {
        k: v
        for k, v in bound.arguments.items()
        if k not in {"loop", "timeout", "connection_class", "record_class"}
    }
    return _parse_connect_arguments(**arguments)


@pytest.fixture(scope="module")
def dummy_ca_cert(tmp_path_factory) -> Path:
    """A self-signed PEM certificate so asyncpg's `verify-ca` and `verify-full` modes
    load a root CA and can be compared across both readers."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "serialbox-test-ca.invalid")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    path = tmp_path_factory.mktemp("ca") / "root.crt"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("disable", SSLMode.disable),
        ("allow", SSLMode.allow),
        ("prefer", SSLMode.prefer),
        ("require", SSLMode.require),
        ("verify-ca", SSLMode.verify_ca),
        ("verify-full", SSLMode.verify_full),
    ],
)
def test_engine_and_state_store_agree_on_every_ssl_mode(monkeypatch, dummy_ca_cert, mode, expected):
    """Every admitted `ssl` value produces the same `SSLMode` and no stray server settings
    in both the engine and the MCP OAuth state store (`asyncpg_dsn` maps `ssl` -> `sslmode`)."""
    monkeypatch.setenv("PGSSLROOTCERT", str(dummy_ca_cert))
    url = f"postgresql+asyncpg://u:p@db.example:5433/d?ssl={mode}"
    settings = Settings(_env_file=None, database_url=url)

    eng_addrs, eng_params, _ = _engine_reads(settings.database_url)
    st_addrs, st_params, _ = _store_reads(settings.database_url)

    assert eng_addrs == st_addrs == [("db.example", 5433)]
    assert eng_params.sslmode == st_params.sslmode == expected
    assert eng_params.server_settings is None
    assert st_params.server_settings is None
    assert "sslmode=" in asyncpg_dsn(settings.database_url)
    assert "ssl=" not in asyncpg_dsn(settings.database_url)


@pytest.mark.parametrize(
    ("attr", "expected"),
    [
        ("any", SessionAttribute.any),
        ("primary", SessionAttribute.primary),
        ("standby", SessionAttribute.standby),
        ("prefer-standby", SessionAttribute.prefer_standby),
        ("read-write", SessionAttribute.read_write),
        ("read-only", SessionAttribute.read_only),
    ],
)
def test_engine_and_state_store_agree_on_every_target_session_attrs(attr, expected):
    """Every admitted `target_session_attrs` value produces the same `SessionAttribute` and
    no server settings in both readers."""
    url = f"postgresql+asyncpg://u:p@db.example:5433/d?target_session_attrs={attr}"
    settings = Settings(_env_file=None, database_url=url)

    eng_addrs, eng_params, _ = _engine_reads(settings.database_url)
    st_addrs, st_params, _ = _store_reads(settings.database_url)

    assert eng_addrs == st_addrs == [("db.example", 5433)]
    assert eng_params.target_session_attrs == st_params.target_session_attrs == expected
    assert eng_params.server_settings is None
    assert st_params.server_settings is None


def test_engine_and_state_store_agree_on_combined_query_with_ipv6_zone_and_default_port():
    """Both admitted query parameters together, with a bracketed IPv6 zone and omitted port."""
    url = "postgresql+asyncpg://u:p@[fe80::1%eth0]/d?ssl=require&target_session_attrs=read-write"
    settings = Settings(_env_file=None, database_url=url)
    assert settings.database_url == (
        "postgresql+asyncpg://u:p@[fe80::1%eth0]:5432/d?ssl=require&target_session_attrs=read-write"
    )

    eng_addrs, eng_params, _ = _engine_reads(settings.database_url)
    st_addrs, st_params, _ = _store_reads(settings.database_url)

    assert eng_addrs == st_addrs == [("fe80::1%eth0", 5432)]
    assert eng_params.sslmode == st_params.sslmode == SSLMode.require
    assert (
        eng_params.target_session_attrs
        == st_params.target_session_attrs
        == (SessionAttribute.read_write)
    )
    assert eng_params.server_settings is None
    assert st_params.server_settings is None


@pytest.mark.parametrize(
    ("env_var", "env_val"),
    [
        ("PGPORT", "000080"),
        ("PGPORT", "placeholder-key"),
        ("PGPORT", "65536"),
        ("PGHOST", "other:000080"),
        ("PGHOST", "other:placeholder-key"),
    ],
)
@pytest.mark.parametrize(
    ("url", "expected_port"),
    [
        ("postgresql+asyncpg://u:p@db.example/d", 5432),
        ("postgresql+asyncpg://u:p@db.example:6543/d", 6543),
    ],
    ids=["omitted-port", "explicit-port"],
)
def test_neither_reader_falls_back_to_pghost_or_pgport(
    monkeypatch, env_var, env_val, url, expected_port
):
    """An omitted port defaults to 5432 in `Settings`, and the state store passes the URL's
    port to `asyncpg.create_pool`, so ambient `PGHOST` and `PGPORT` (padded or non-integer)
    neither override the port nor raise a `ValueError` quoting the value."""
    monkeypatch.setenv(env_var, env_val)
    settings = Settings(_env_file=None, database_url=url)

    eng_addrs, _, _ = _engine_reads(settings.database_url)
    st_addrs, _, _ = _store_reads(settings.database_url)

    assert eng_addrs == st_addrs == [("db.example", expected_port)]


def test_oauth_state_store_create_pool_passes_explicit_port(monkeypatch):
    """`OAuthStateStore._create_pool` passes `port=<url.port>` to `asyncpg.create_pool` so
    asyncpg's `_parse_hostlist` never evaluates `PGPORT` with `int()`."""
    captured: dict[str, object] = {}

    async def fake_create_pool(dsn, **kwargs):
        captured["dsn"] = dsn
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(asyncpg, "create_pool", fake_create_pool)
    monkeypatch.setenv("PGPORT", "placeholder-key")

    settings = Settings(
        _env_file=None, database_url="postgresql+asyncpg://u:p@db.example:6543/d?ssl=require"
    )
    store = OAuthStateStore(url=asyncpg_dsn(settings.database_url), table_name="mcp_oauth_state")
    asyncio.run(store._create_pool())

    assert captured["dsn"] == "postgresql://u:p@db.example:6543/d?sslmode=require"
    assert captured["kwargs"]["port"] == 6543


#: Database names whose characters SQLAlchemy's `make_url` and asyncpg's `urlparse`/`unquote`
#: read differently unless `asyncpg_dsn` encodes the database path (and clears empty `""`):
#: `#` turned the query into a fragment (silently dropping `ssl` and `target_session_attrs`),
#: `%XX` was percent-decoded, `\t`/`\r`/`\n` and edge C0 controls/spaces were stripped by
#: `urlparse`, and a trailing `/` (`""`) stayed `""` in asyncpg where SQLAlchemy fell back to
#: the user name.
SPECIAL_DATABASE_NAMES = [
    ("hash", "x#f"),
    ("hash-only", "#"),
    ("percent-20", "x%20y"),
    ("percent-25", "x%25y"),
    ("newline", "x\ny"),
    ("carriage-return", "x\ry"),
    ("tab", "x\ty"),
    ("trailing-newline", "x\n"),
    ("leading-space", " x"),
    ("trailing-space", "x "),
    ("edge-controls", "\x01x\x1f"),
    ("semicolon", "x;p"),
    ("slash", "a/b"),
    ("leading-slash", "/leading"),
    ("unicode", "café"),
    ("empty", ""),
]


@pytest.mark.parametrize(
    "db_name",
    [pytest.param(name, id=label) for label, name in SPECIAL_DATABASE_NAMES],
)
@pytest.mark.parametrize(
    ("query", "expected_ssl", "expected_tsa"),
    [
        pytest.param(
            "?ssl=require&target_session_attrs=primary",
            SSLMode.require,
            SessionAttribute.primary,
            id="ssl-require-and-primary",
        ),
        pytest.param(
            "?ssl=disable",
            SSLMode.disable,
            SessionAttribute.any,
            id="ssl-disable",
        ),
        pytest.param(
            "",
            SSLMode.prefer,
            SessionAttribute.any,
            id="no-query",
        ),
    ],
)
def test_engine_and_state_store_agree_on_special_database_names_in_database_url(
    monkeypatch, db_name, query, expected_ssl, expected_tsa
):
    """For every database name `Settings` accepts in `DATABASE_URL` (including `#`, `%XX`,
    `\\t`, `\\r`, `\\n`, edge controls/spaces, `/`, `;`, Unicode, and empty `""`), both
    readers resolve the exact same database name, TLS mode, and `target_session_attrs`."""
    monkeypatch.delenv("PGDATABASE", raising=False)
    url = f"postgresql+asyncpg://u:p@db.example:5433/{db_name}{query}"
    settings = Settings(_env_file=None, database_url=url)

    eng_addrs, eng_params, _ = _engine_reads(settings.database_url)
    st_addrs, st_params, _ = _store_reads(settings.database_url)

    expected_db = db_name if db_name else "u"
    assert eng_addrs == st_addrs == [("db.example", 5433)]
    assert eng_params.database == st_params.database == expected_db
    assert eng_params.sslmode == st_params.sslmode == expected_ssl
    assert eng_params.target_session_attrs == st_params.target_session_attrs == expected_tsa
    assert eng_params.server_settings is None
    assert st_params.server_settings is None


@pytest.mark.parametrize(
    "db_name",
    [pytest.param(name, id=label) for label, name in SPECIAL_DATABASE_NAMES],
)
def test_engine_and_state_store_agree_on_special_database_names_in_postgres_db(
    monkeypatch, db_name
):
    """The same special database names assembled from `POSTGRES_DB` resolve to the exact
    same database name, TLS mode, and `target_session_attrs` in both readers."""
    monkeypatch.delenv("PGDATABASE", raising=False)
    settings = Settings(
        _env_file=None,
        database_url="",
        postgres_host="127.0.0.1",
        postgres_port=PORT,
        postgres_user="serialbox",
        postgres_password="serialbox",
        postgres_db=db_name,
    )

    eng_addrs, eng_params, _ = _engine_reads(settings.database_url)
    st_addrs, st_params, _ = _store_reads(settings.database_url)

    expected_db = db_name if db_name else "serialbox"
    assert eng_addrs == st_addrs == [("127.0.0.1", PORT)]
    assert eng_params.database == st_params.database == expected_db
    assert eng_params.sslmode == st_params.sslmode == SSLMode.prefer
    assert eng_params.target_session_attrs == st_params.target_session_attrs == SessionAttribute.any
    assert eng_params.server_settings is None
    assert st_params.server_settings is None
