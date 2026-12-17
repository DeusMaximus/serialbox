"""A settings refusal names the setting, and never echoes a secret (upstream #301, rule 14).

pydantic's `ValidationError` text carries `input_value=`: for a model-level
validator the whole settings input, truncated to its head and tail, so whichever
secrets sat at either end were printed, and for a field validator that field's own
value. `Settings` is built by the API, `alembic` and the recovery commands, so that
text is the container log. Each refusal is driven with every secret the instance
holds set in the environment, as `.env` sets them.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import io
import logging
import os
import re
import subprocess
import sys
import tomllib
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select

import release_artifacts as release
from app import config
from app.auth import recovery
from app.config import Settings
from app.db import get_sessionmaker
from app.ingress import IngressPolicy
from app.models import SecurityEvent
from app.services import audit
from tests.child_database import CHOSEN, reaches_the_configured

DB_PASSWORD = "pw-4e1b-9c77-db"
CLIENT_SECRET = "cs-8d20-a5f3-oidc"
SIGNING_KEY = "5f3a" * 16
#: A credential, placed in each part of a value that can carry one.
WORD = "pw-61c0-a9e4-secret"

#: Every secret a refusal could echo, set the way `.env` sets it. DATABASE_URL is
#: blanked so the assembled URL, which carries the password, is in play.
SECRETS = {
    "DATABASE_URL": "",
    "POSTGRES_PASSWORD": DB_PASSWORD,
    "OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY,
}

#: (label, settings that make it refuse, the setting its message must name). Two
#: model-level refusals, whose echo was the whole input dict, and the field-level
#: one on a secret, whose echo was the malformed value itself.
REFUSALS = [
    (
        "oidc-missing",
        {"AUTH_MODE": "oidc", "PUBLIC_BASE_URL": "https://serialbox.example"},
        "OIDC_ISSUER",
    ),
    (
        "oidc-plain-http",
        {
            "AUTH_MODE": "oidc",
            "OIDC_ISSUER": "https://id.example.com",
            "OIDC_CLIENT_ID": "serialbox",
            "PUBLIC_BASE_URL": "http://nas.home.arpa:8080",
        },
        "PUBLIC_BASE_URL",
    ),
    ("postgres-host-port", {"POSTGRES_HOST": "db:5433"}, "POSTGRES_HOST"),
    (
        "signing-key-malformed",
        {"MCP_OAUTH_SIGNING_KEY": SIGNING_KEY[:-1]},
        "MCP_OAUTH_SIGNING_KEY",
    ),
]


@pytest.mark.parametrize(("label", "overrides", "named"), REFUSALS, ids=[r[0] for r in REFUSALS])
def test_a_refusal_names_its_setting_and_echoes_no_secret(monkeypatch, label, overrides, named):
    for key, value in {**SECRETS, **overrides}.items():
        monkeypatch.setenv(key, value)

    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=None)
    text = str(refused.value)

    assert named in text  # the refusal under test spoke, not some other one
    assert "input_value" not in text
    for secret in (DB_PASSWORD, CLIENT_SECRET, SIGNING_KEY, SIGNING_KEY[:-1]):
        # pydantic truncates what it echoes, so any stretch of a secret counts.
        assert secret[:2] + "..." not in text
        assert secret[-8:] not in text


# --- #61: what a startup refusal points at, and that it quotes nothing -----------------
#
# A startup refusal is read in `docker compose logs` by an operator whose instance will
# not start, and that operator may have installed from a release bundle, which ships
# `release.env.example` as `env.example` and has no `.env.example`. So a file a refusal
# names is one a bundle ships, or the one its template says to make. And a refusal
# names the setting, its rule and, in a list, the entry's position, and quotes nothing
# of the value (rule 20): text cannot tell a key pasted onto the wrong line from a typo
# (the briefed round at `da6b10b`, which overruled quoting what looked safe).

ROOT = Path(__file__).resolve().parents[2]

#: Every startup refusal, as the settings that reach it. Literal, so that nothing the
#: code under test computes decides what is driven; `test_every_startup_refusal_is_driven`
#: holds the list to the raise sites in `app/config.py` and the host grammar.
OIDC = {
    "AUTH_MODE": "oidc",
    "OIDC_ISSUER": "https://id.example.com",
    "OIDC_CLIENT_ID": "serialbox",
    "OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY,
}
STARTUP_REFUSALS = {
    "postgres-host-port": {"POSTGRES_HOST": "db:5433"},
    "public-base-url-not-a-url": {"PUBLIC_BASE_URL": "app.example"},
    "public-base-url-path": {"PUBLIC_BASE_URL": "https://app.example/serialbox"},
    "public-base-url-port": {"PUBLIC_BASE_URL": "https://app.example:99999"},
    # urlsplit's own refusal, translated: one raise site, the helper every URL shares.
    "url-unreadable": {"PUBLIC_BASE_URL": "https://[app.example"},
    "host-names-nothing": {"ALLOWED_HOSTS": ":8080"},
    "host-unspecified": {"ALLOWED_HOSTS": "0.0.0.0"},
    "host-not-a-name": {"ALLOWED_HOSTS": "*"},
    "host-wildcard": {"WEB_BIND": "*.home.arpa"},
    "web-port": {"WEB_PORT": "http"},
    "web-port-range": {"WEB_PORT": "65536"},
    # Past `int()`'s own limit, which refuses in its own words (round 2 at `7328865`).
    "web-port-digits": {"WEB_PORT": "9" * 4301},
    "auth-mode": {"AUTH_MODE": "off"},
    "oidc-issuer-not-a-url": {"OIDC_ISSUER": "id.example.com"},
    "oidc-issuer-credentials": {"OIDC_ISSUER": "https://u:pw@id.example.com"},
    "oidc-issuer-port": {"OIDC_ISSUER": "https://id.example.com:port"},
    "oidc-issuer-query": {"OIDC_ISSUER": "https://id.example.com/?realm=x"},
    "oidc-issuer-plain-http": {"OIDC_ISSUER": "http://id.example.com"},
    "signing-key": {"MCP_OAUTH_SIGNING_KEY": SIGNING_KEY[:-1]},
    "redirect-uris": {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": "localhost:*"},
    "allowed-origins-not-an-origin": {"ALLOWED_ORIGINS": "app.example"},
    "allowed-origins-path": {"ALLOWED_ORIGINS": "https://app.example/x"},
    "audit-retention": {"AUDIT_RETENTION_DAYS": "0"},
    # #154: past the calendar's first day, and past what `timedelta` holds, each a count
    # every retention pass failed on, with the API up.
    "audit-retention-past-the-calendar": {"AUDIT_RETENTION_DAYS": "800000"},
    "audit-retention-past-timedelta": {"AUDIT_RETENTION_DAYS": "1500000000"},
    # #211: a count is ASCII digits, read before pydantic's own integer parsing, which
    # refused the word, the fraction and the digits past `int()`'s limit in its own words
    # (#174's rows before #211) and read a sign as written. Past the limit is a count the
    # grammar reads and the range refuses.
    "audit-retention-spelling": {"AUDIT_RETENTION_DAYS": "+3650"},
    "audit-retention-not-a-number": {"AUDIT_RETENTION_DAYS": WORD},
    "audit-retention-fractional": {"AUDIT_RETENTION_DAYS": "61049.4096"},
    "audit-retention-past-int-digits": {"AUDIT_RETENTION_DAYS": "9" * 4301},
    "database-url": {"DATABASE_URL": "postgresql+asyncpg://u:pw@db:notaport/x"},
    "trusted-proxies": {"TRUSTED_PROXIES": "proxy"},
    "trusted-proxies-broadcast": {"TRUSTED_PROXIES": "255.255.255.255/32"},
    "trusted-proxies-not-an-address": {"TRUSTED_PROXIES": "10.0.0.256"},
    # #117: an IPv6 network inside IPv4-mapped space trusts no proxy. One entry, so the
    # check below sees the refused entry itself if the refusal quotes it.
    "trusted-proxies-mapped": {"TRUSTED_PROXIES": "::ffff:192.0.2.0/120"},
    "oidc-missing": {"AUTH_MODE": "oidc"},
    "oidc-plain-http": {**OIDC, "PUBLIC_BASE_URL": "http://nas.home.arpa:8080"},
    # #110: the host grammar judges an entry whole before it reduces it.
    "host-character": {"ALLOWED_HOSTS": "u:pw@x.home.arpa"},
    "host-port": {"ALLOWED_HOSTS": "x.home.arpa:http"},
    "host-not-ipv6": {"ALLOWED_HOSTS": "[x.home.arpa]"},
    "host-length": {"ALLOWED_HOSTS": "a" * 64},
    # `urlsplit` read this as the host `fd00`; PUBLIC_BASE_URL's port check speaks first.
    "host-bare-ipv6-in-url": {"ALLOWED_ORIGINS": "http://fd00::1:80"},
    "postgres-host-brackets": {"POSTGRES_HOST": "[999]"},
    "redirect-uris-credentials": {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": "https://u:pw@h.example/cb"},
    "database-url-driver": {"DATABASE_URL": "placeholder://u:pw@db/x"},
    # #127: a port is at most five digits as written, in every setting that holds one.
    "postgres-port": {"POSTGRES_PORT": "000080"},
    "redirect-uris-port": {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": "http://localhost:000080/cb"},
    "database-url-port": {"DATABASE_URL": "postgresql+asyncpg://u:pw@db:000080/x"},
    # #227: a space but ASCII's at an edge is refused in the setting's sentence, before
    # the URL is parsed.
    "oidc-issuer-space": {"OIDC_ISSUER": "https://id.example.com\u00a0"},
    "redirect-uris-space": {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": "https://cb.example/*\u3000"},
    "allowed-origins-space": {"ALLOWED_ORIGINS": "\u00a0https://app.example"},
    # #129: an unbracketed POSTGRES_HOST and DATABASE_URL's host obey the host grammar.
    "postgres-host-grammar": {"POSTGRES_HOST": "db!host"},
    "database-url-host-grammar": {"DATABASE_URL": "postgresql+asyncpg://u:pw@db!host:5432/x"},
    "database-url-host-trailing": {"DATABASE_URL": "postgresql+asyncpg://u:pw@[::1]extra/x"},
    # #132: DATABASE_URL query allowlist, malformed/repeated parameters, and POSTGRES_DB `?`.
    "database-url-query-malformed": {
        "DATABASE_URL": "postgresql+asyncpg://u:pw@db:5432/x?placeholder-key"
    },
    "database-url-query-unsupported": {
        "DATABASE_URL": "postgresql+asyncpg://u:pw@db:5432/x?port=placeholder-key"
    },
    "database-url-query-repeated": {
        "DATABASE_URL": "postgresql+asyncpg://u:pw@db:5432/x?ssl=require&ssl=disable"
    },
    "database-url-query-value": {
        "DATABASE_URL": "postgresql+asyncpg://u:pw@db:5432/x?ssl=placeholder-key"
    },
    "postgres-db-query": {"POSTGRES_DB": "x?port=placeholder-key"},
    # #128: the issuer's scheme, host and path are judged as written, after #61's
    # refusals. The host is the issue's own reproduction.
    "oidc-issuer-scheme-as-written": {"OIDC_ISSUER": "\x01https://id.example.com"},
    "oidc-issuer-host-grammar": {"OIDC_ISSUER": "https://x.home\t.arpa"},
    "oidc-issuer-path-control": {"OIDC_ISSUER": "https://id.example.com/re\talm"},
}

#: A file named in prose: the whole path token around a configuration file's suffix,
#: `.env` itself included, so `.env.nonexistent` or `config/.env` is read whole, not as
#: the `.env` it starts or ends with (round 2 at `7328865`). A refusal quotes no value,
#: so a quoted name is a pointer too.
FILE_NAME = re.compile(
    r"(?<![\w./-])[\w./-]*\.(?:env|example|ya?ml|conf|template|envsh|toml|ini|cfg|json|md|txt)"
    r"\b[\w./-]*"
)


def _files_named(text: str) -> set[str]:
    # A sentence's full stop is not part of the name.
    return {name.rstrip(".") for name in FILE_NAME.findall(text)}


def _refused(monkeypatch, overrides: dict[str, str]) -> ValidationError:
    for key, value in {**SECRETS, **overrides}.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=None)
    return refused.value


@pytest.fixture(scope="module")
def operator_files(tmp_path_factory) -> set[str]:
    """What an operator who installed from a release bundle has beside the stack: the
    files the bundle ships, and the one its template's first line says to make."""
    version = (
        "v" + tomllib.loads((ROOT / "backend/pyproject.toml").read_text())["project"]["version"]
    )
    out = tmp_path_factory.mktemp("release") / "bundle"
    release.bundle(
        out,
        version + "-alpha",
        "a" * 40,
        {
            "api": release.IMAGE_PREFIX + "api@sha256:" + "1" * 64,
            "web": release.IMAGE_PREFIX + "web@sha256:" + "2" * 64,
            "db": "postgres@sha256:" + "3" * 64,
        },
    )
    shipped = {path.name for path in out.iterdir()}
    made = re.search(r"cp env\.example ([^\s)]+)", (out / "env.example").read_text())
    assert made, "the bundle's template no longer says which file to make from it"
    assert "env.example" in shipped and ".env.example" not in shipped
    return shipped | {made[1]}


@pytest.mark.parametrize("label", list(STARTUP_REFUSALS))
def test_a_startup_refusal_names_only_a_file_a_bundle_operator_has(
    monkeypatch, operator_files, label
):
    text = str(_refused(monkeypatch, STARTUP_REFUSALS[label]))
    named = _files_named(text)
    assert named <= operator_files, f"{label} names {sorted(named - operator_files)}"


def test_the_oidc_refusals_say_where_the_setting_goes(monkeypatch, operator_files):
    """The two refusals #61 found pointing at `.env.example` name the operator's file."""
    for label in ("oidc-missing", "oidc-plain-http"):
        text = str(_refused(monkeypatch, STARTUP_REFUSALS[label]))
        assert "AUTH_MODE=oidc" in text  # the refusal under test spoke
        assert _files_named(text) == {".env"}


def _raise_sites() -> set[tuple[str, int, int]]:
    """Every `raise` in `app/config.py` and in the host grammar, as (file, first line,
    last line)."""
    import app.config
    import app.hostnames

    sites = set()
    for module, scope in ((app.config, None), (app.hostnames, "validate_host_pattern")):
        tree = ast.parse(Path(module.__file__).read_text())
        if scope:
            tree = next(n for n in ast.walk(tree) if getattr(n, "name", None) == scope)
        sites |= {
            (module.__file__, node.lineno, node.end_lineno)
            for node in ast.walk(tree)
            if isinstance(node, ast.Raise)
        }
    return sites


def test_every_startup_refusal_is_driven(monkeypatch):
    """A refusal added later needs a row above, or the file check never reads it."""
    sites = _raise_sites()
    reached = set()
    for overrides in STARTUP_REFUSALS.values():
        with monkeypatch.context() as patch:
            refused = _refused(patch, overrides)
        for error in refused.errors(include_input=False):
            tb = error["ctx"]["error"].__traceback__
            while tb is not None:
                file, line = tb.tb_frame.f_code.co_filename, tb.tb_lineno
                reached |= {s for s in sites if s[0] == file and s[1] <= line <= s[2]}
                tb = tb.tb_next
    assert sites, "no raise sites found: the walk is broken"
    assert reached == sites, f"not driven: {sorted(sites - reached)}"


def test_the_file_check_reads_a_whole_path_token():
    """The check itself, so a name that only starts or ends with `.env` is not let by."""
    assert _files_named("Set what is missing in .env.") == {".env"}
    assert _files_named("see .env.nonexistent.") == {".env.nonexistent"}
    assert _files_named("see config/.env and docs/x.md") == {"config/.env", "docs/x.md"}
    assert _files_named("a *.domain wildcard, 127.0.0.1, <PUBLIC_BASE_URL>/mcp") == set()


#: (label, settings that make it refuse). Each setting a refusal reads, with the
#: credential in its userinfo (a user and a password, a password alone, a user alone),
#: its query and its fragment, and in the shape a host refusal sees (`user:pass@host`,
#: no `//`). Two states of OIDC mode: the issuer refused on its own, and a
#: PUBLIC_BASE_URL that would reach the https refusal.
CREDENTIALS = [
    ("public-base-url-user-password", {"PUBLIC_BASE_URL": f"https://u:{WORD}@app.example"}),
    ("public-base-url-password-alone", {"PUBLIC_BASE_URL": f"https://:{WORD}@app.example"}),
    ("public-base-url-user-alone", {"PUBLIC_BASE_URL": f"https://{WORD}@app.example"}),
    ("public-base-url-no-host", {"PUBLIC_BASE_URL": f"https://u:{WORD}@"}),
    ("public-base-url-bad-port", {"PUBLIC_BASE_URL": f"https://u:{WORD}@app.example:99999"}),
    ("public-base-url-query", {"PUBLIC_BASE_URL": f"https://app.example/?token={WORD}"}),
    ("public-base-url-fragment", {"PUBLIC_BASE_URL": f"https://app.example/#{WORD}"}),
    (
        "public-base-url-oidc-plain-http",
        {**OIDC, "PUBLIC_BASE_URL": f"http://:{WORD}@nas.home.arpa:8080"},
    ),
    ("oidc-issuer-userinfo", {"OIDC_ISSUER": f"https://u:{WORD}@id.example.com"}),
    ("oidc-issuer-password-alone", {"OIDC_ISSUER": f"https://:{WORD}@id.example.com"}),
    ("oidc-issuer-plain-http", {"OIDC_ISSUER": f"http://u:{WORD}@id.example.com"}),
    ("oidc-issuer-query", {"OIDC_ISSUER": f"https://id.example.com/?k={WORD}"}),
    ("oidc-issuer-fragment", {"OIDC_ISSUER": f"https://id.example.com/#{WORD}"}),
    ("oidc-issuer-no-host", {"OIDC_ISSUER": f"https://u:{WORD}@"}),
    ("allowed-origins-userinfo", {"ALLOWED_ORIGINS": f"https://u:{WORD}@app.example"}),
    ("allowed-origins-password-alone", {"ALLOWED_ORIGINS": f"https://:{WORD}@app.example"}),
    ("allowed-origins-no-host", {"ALLOWED_ORIGINS": f"https://u:{WORD}@"}),
    ("redirect-uris-userinfo", {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": f"u:{WORD}@localhost"}),
    ("allowed-hosts-userinfo", {"ALLOWED_HOSTS": f"u:{WORD}@app.example:1"}),
    # What follows `]` was dropped on the way to the comparable form, so these reached the
    # grammar's other three refusals; since #110 the whole entry is refused first.
    ("allowed-hosts-names-nothing", {"ALLOWED_HOSTS": f"[]u:{WORD}@app.example"}),
    ("allowed-hosts-unspecified", {"ALLOWED_HOSTS": f"[::]u:{WORD}@app.example"}),
    ("web-bind-bracketed-wildcard", {"WEB_BIND": f"[*.home.arpa]u:{WORD}@app.example"}),
    # #110: each refusal of the host grammar, reached with the credential in the entry.
    ("allowed-hosts-port", {"ALLOWED_HOSTS": f"a.example,app.example:{WORD}"}),
    ("allowed-hosts-brackets", {"ALLOWED_HOSTS": f"[{WORD}]"}),
    ("allowed-hosts-length", {"ALLOWED_HOSTS": f"{WORD}{'a' * 60}"}),
    ("allowed-hosts-not-a-name", {"ALLOWED_HOSTS": f"*{WORD}"}),
    ("web-bind-wildcard", {"WEB_BIND": f"*.{WORD}.home.arpa"}),
    ("allowed-origins-colons", {"ALLOWED_ORIGINS": f"https://{WORD}:1:2"}),
    ("public-base-url-port-zero", {"PUBLIC_BASE_URL": f"https://{WORD}.example:0"}),
    # #127: PUBLIC_BASE_URL's own port check speaks before the grammar's now, so the
    # grammar's port refusal is reached through a URL by ALLOWED_ORIGINS.
    ("allowed-origins-port-zero", {"ALLOWED_ORIGINS": f"https://{WORD}.example:0"}),
    ("postgres-host-brackets", {"POSTGRES_HOST": f"[{WORD}]"}),
    (
        "redirect-uris-credentials",
        {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": f"https://u:{WORD}@h.example/cb"},
    ),
    ("postgres-host-userinfo", {"POSTGRES_HOST": f"u:{WORD}@db"}),
    ("trusted-proxies-userinfo", {"TRUSTED_PROXIES": f"u:{WORD}@10.0.0.1"}),
    # A zone after `%` can hold any text: `ip_network` read one as an address until #111,
    # and the web image's startup script quoted it when it refused it.
    ("trusted-proxies-zone", {"TRUSTED_PROXIES": f"10.0.0.1,fe80::1%{WORD}"}),
    ("web-port-userinfo", {"WEB_PORT": f"u:{WORD}@8080"}),
    # #128: the issuer's own new refusals, each reached with the credential in the value.
    ("oidc-issuer-c0-before-scheme", {"OIDC_ISSUER": f"\x01https://{WORD}.example"}),
    ("oidc-issuer-tab-in-host", {"OIDC_ISSUER": f"https://{WORD}\t.example"}),
    ("oidc-issuer-wildcard-host", {"OIDC_ISSUER": f"https://*.{WORD}.example"}),
    ("oidc-issuer-tab-in-path", {"OIDC_ISSUER": f"https://id.example.com/{WORD}\t/x"}),
    ("oidc-issuer-empty-query", {"OIDC_ISSUER": f"https://id.example.com/{WORD}?"}),
    ("auth-mode-userinfo", {"AUTH_MODE": f"u:{WORD}@oidc"}),
]


#: The credential's own characters, and URLs that are not well formed (#61, the
#: orchestrator's finding at `f447857`). A password pasted unencoded is not bound by
#: RFC 3986: a `/`, `?` or `#` in it ends the RFC's userinfo before its `@`, a second
#: `@` makes two, and a URL typed with one slash or with backslashes has no authority to
#: the RFC at all. Each shape in front of a host, in every URL-shaped setting, and in
#: front of `db` (no scheme) in every setting that refuses one with an `@`. The marker
#: sits on both sides of each delimiter, so any stretch of the password shown is seen.
URL_SHAPES = {
    "slash": f"https://u:{WORD}/{WORD}@app.example",
    "question-mark": f"https://u:{WORD}?{WORD}@app.example",
    "hash": f"https://u:{WORD}#{WORD}@app.example",
    "second-at": f"https://u:{WORD}@{WORD}@app.example",
    "double-slash": f"https://u:{WORD}//{WORD}@app.example",
    "space": f"https://u:{WORD} {WORD}@app.example",
    "one-slash": f"https:/u:{WORD}@app.example",
    "backslashes": f"https:\\\\u:{WORD}@app.example",
    "no-scheme": f"u:{WORD}@app.example",
    "other-scheme": f"ftp://u:{WORD}@app.example",
    "path-token": f"https://app.example/realm;{WORD}",
    # No path before them, so only the query's and the fragment's own rule withholds them.
    "query-after-host": f"https://app.example?token={WORD}",
    "fragment-after-host": f"https://app.example#{WORD}",
    "backslash-path": f"https:\\\\app.example\\realm;{WORD}",
}
BARE_SHAPES = {
    "slash": f"u:{WORD}/{WORD}@db",
    "question-mark": f"u:{WORD}?{WORD}@db",
    "hash": f"u:{WORD}#{WORD}@db",
    "second-at": f"u:{WORD}@{WORD}@db",
    "double-slash": f"u:{WORD}//{WORD}@db",
    "space": f"u:{WORD} {WORD}@db",
    # What is before the colon reads as a scheme, and is the user name.
    "scheme-alone": f"{WORD}:/pa@db",
}
CREDENTIALS += (
    [
        (f"{setting.lower()}-{shape}", {setting: value})
        for setting in ("PUBLIC_BASE_URL", "ALLOWED_ORIGINS", "OIDC_ISSUER")
        for shape, value in URL_SHAPES.items()
        # An issuer may have a path (its realm): accepted, so no refusal to quote.
        if (setting, shape) != ("OIDC_ISSUER", "path-token")
    ]
    + [
        (f"{setting.lower()}-bare-{shape}", {setting: value + suffix})
        for setting, suffix in (
            ("POSTGRES_HOST", ""),
            ("TRUSTED_PROXIES", ""),
            ("WEB_PORT", ""),
            ("AUTH_MODE", ""),
            ("MCP_OAUTH_ALLOWED_REDIRECT_URIS", ""),
            # The host grammar drops what is before one colon; a second keeps it whole.
            ("ALLOWED_HOSTS", ":1"),
        )
        for shape, value in BARE_SHAPES.items()
    ]
    + [
        ("oidc-issuer-plain-http-path-token", {"OIDC_ISSUER": f"http://id.example.com/r;{WORD}"}),
        (
            "redirect-uris-path-token",
            {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": f"ftp://h.example/{WORD}"},
        ),
    ]
)

#: A key copied onto the wrong line, or into a value text cannot tell from a typo (the
#: briefed round at `da6b10b`): a hex key where a port, a mode or a second list entry
#: goes, a credential behind an encoded `@` (`%40`), a host the URL parser itself
#: refuses and names in its own message, leading whitespace before a URL, and a port
#: SQLAlchemy's parser quotes. None of these is a credential by its shape.
KEY = SIGNING_KEY
MISPLACED = [
    ("web-port-key", {"WEB_PORT": KEY}),
    ("auth-mode-key", {"AUTH_MODE": KEY}),
    ("trusted-proxies-second-entry-key", {"TRUSTED_PROXIES": f"127.0.0.1,{KEY}"}),
    ("allowed-hosts-second-entry-key", {"ALLOWED_HOSTS": f"app.example,{KEY}:1:2"}),
    ("postgres-host-encoded-dsn", {"POSTGRES_HOST": f"postgresql://u:{KEY}%40db"}),
    ("public-base-url-encoded-at", {"PUBLIC_BASE_URL": f"https://u:{KEY}%40serialbox.example"}),
    ("public-base-url-bracketed-key", {"PUBLIC_BASE_URL": f"https://[{KEY}]"}),
    ("oidc-issuer-bracketed-key", {"OIDC_ISSUER": f"https://[{KEY}]"}),
    ("oidc-issuer-encoded-at", {"OIDC_ISSUER": f"https://u:{KEY}%40id.example.com"}),
    ("allowed-origins-bracketed-key", {"ALLOWED_ORIGINS": f"https://a.example,https://[{KEY}]"}),
    ("redirect-uris-bracketed-key", {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": f"https://[{KEY}]"}),
    ("web-port-leading-space", {"WEB_PORT": f" https://app.example/{KEY}"}),
    ("auth-mode-leading-space", {"AUTH_MODE": f" https://app.example/{KEY}"}),
    ("database-url-port-key", {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:{KEY}/x"}),
    ("database-url-unreadable-key", {"DATABASE_URL": KEY}),
    # A key written where the driver goes: `make_url` reads it, and the engine's plugin
    # loader quoted it whole in `migrate`'s output (#110).
    ("database-url-driver-key", {"DATABASE_URL": f"{KEY}://u:pw@db/x"}),
    ("database-url-driver-key-dialect", {"DATABASE_URL": f"postgresql+{KEY}://u:pw@db/x"}),
    # #129: a key pasted into an unbracketed POSTGRES_HOST or DATABASE_URL's host.
    ("postgres-host-character-key", {"POSTGRES_HOST": f"{KEY}!db"}),
    (
        "database-url-host-character-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@{KEY}!db:5432/x"},
    ),
    # #132: a key as a query parameter's name, value, malformed entry, repeated value,
    # or injected through POSTGRES_DB `?`.
    (
        "database-url-query-port-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?port={KEY}"},
    ),
    (
        "database-url-query-name-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?{KEY}=1"},
    ),
    (
        "database-url-query-bare-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?{KEY}"},
    ),
    (
        "database-url-query-ssl-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?ssl={KEY}"},
    ),
    (
        "database-url-query-tsa-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs={KEY}"},
    ),
    (
        "database-url-query-repeated-key",
        {"DATABASE_URL": f"postgresql+asyncpg://u:pw@db:5432/x?ssl=require&ssl={KEY}"},
    ),
    ("postgres-db-query-key", {"POSTGRES_DB": f"x?port={KEY}"}),
]
CREDENTIALS += MISPLACED


#: The integer parser's own limit, 4,300 digits, on either side, and leading zeros past
#: it: past the limit `int()` refuses in its own words, the digit count included (round
#: 2 at `7328865`). (label, settings, the rule that must speak.) The typed fields are
#: pydantic's to convert, and speak in its template, which holds neither.
BOUNDARY = [
    ("web-port-4300-digits", {"WEB_PORT": "9" * 4300}, "WEB_PORT is a port number from 1 to 65535"),
    ("web-port-4301-digits", {"WEB_PORT": "9" * 4301}, "WEB_PORT is a port number from 1 to 65535"),
    (
        "web-port-zeros",
        {"WEB_PORT": "0" * 4301 + "80"},
        "WEB_PORT is a port number from 1 to 65535",
    ),
    # POSTGRES_PORT's own rule since #127, where pydantic's conversion spoke before.
    (
        "postgres-port-4301-digits",
        {"POSTGRES_PORT": "9" * 4301},
        "POSTGRES_PORT is a port number from 1 to 65535",
    ),
    (
        "postgres-port-zeros",
        {"POSTGRES_PORT": "0" * 4301 + "80"},
        "POSTGRES_PORT is a port number from 1 to 65535",
    ),
    # The retention rule's own since #211, where pydantic's conversion spoke before.
    (
        "audit-retention-4301-digits",
        {"AUDIT_RETENTION_DAYS": "9" * 4301},
        "AUDIT_RETENTION_DAYS must be a whole number of days, at least 1",
    ),
]


@pytest.mark.parametrize(("label", "overrides", "rule"), BOUNDARY, ids=[b[0] for b in BOUNDARY])
def test_a_number_past_the_parser_limit_is_refused_by_the_rule(monkeypatch, label, overrides, rule):
    text = str(_refused(monkeypatch, overrides))
    assert rule in text
    for said in _PARSER_WORDS + ("4303",):
        assert said not in text


#: Every row that reaches a refusal of ours, as a value error.
VALUE_ERRORS = list(STARTUP_REFUSALS.items()) + [
    (label, overrides)
    for label, overrides, rule in BOUNDARY
    if {"WEB_PORT", "POSTGRES_PORT", "AUDIT_RETENTION_DAYS"} & set(overrides)
]


@pytest.mark.parametrize(("label", "overrides"), VALUE_ERRORS, ids=[v[0] for v in VALUE_ERRORS])
def test_every_refusal_is_raised_by_a_raise_of_ours(monkeypatch, label, overrides):
    """The walk above holds the rows to the `raise` sites; this holds every refusal to
    them. An exception a conversion raises on its own (`int()`, a parser) is not raised
    at one, so it is caught here whether or not a `raise` site exists for it."""
    sites = _raise_sites()
    for error in _refused(monkeypatch, overrides).errors(include_input=False):
        assert error["type"] == "value_error", label
        tb = error["ctx"]["error"].__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        file, line = tb.tb_frame.f_code.co_filename, tb.tb_lineno
        assert any(s[0] == file and s[1] <= line <= s[2] for s in sites), (label, line)


def _marker(overrides: dict[str, str]) -> str:
    return WORD if any(WORD in value for value in overrides.values()) else KEY


@pytest.mark.parametrize(("label", "overrides"), CREDENTIALS, ids=[c[0] for c in CREDENTIALS])
def test_a_startup_refusal_never_quotes_a_credential(monkeypatch, label, overrides):
    refused = _refused(monkeypatch, overrides)
    text = str(refused)
    marker = _marker(overrides)
    (setting,) = (
        key
        for key, value in overrides.items()
        if marker in value and key != "MCP_OAUTH_SIGNING_KEY"
    )
    assert setting in text  # the refusal of that setting spoke, not some other one
    assert "Value error" in text  # one of ours, not pydantic's type error
    for stretch in (marker, marker[:8], marker[-8:]):
        assert stretch not in text
    for error in refused.errors(include_input=False):
        assert marker[:8] not in error["msg"]


@pytest.mark.parametrize(
    ("setting", "value", "rule"),
    [
        ("PUBLIC_BASE_URL", "https://:pw@app.example", "PUBLIC_BASE_URL is scheme, host and port"),
        ("OIDC_ISSUER", "https://u:pw@id.example.com", "OIDC_ISSUER carries no credentials"),
        ("OIDC_ISSUER", "https://:pw@id.example.com", "OIDC_ISSUER carries no credentials"),
        ("ALLOWED_ORIGINS", "https://:pw@app.example", "ALLOWED_ORIGINS entry 1 is not a bare"),
    ],
    # The ids the mutation harness names (#61's cases): the setting and the value.
    ids=[
        "PUBLIC_BASE_URL-https://:pw@app.example",
        "OIDC_ISSUER-https://u:pw@id.example.com",
        "OIDC_ISSUER-https://:pw@id.example.com",
        "ALLOWED_ORIGINS-https://:pw@app.example",
    ],
)
def test_a_url_setting_with_credentials_is_refused(monkeypatch, setting, value, rule):
    """Accepted, a credential in these is printed later: PUBLIC_BASE_URL in the setup
    line, OIDC_ISSUER in the setup line and the HTTP clients' records.
    `parsed.username` is "" for a password alone, which let one through. The setting's
    own rule must be the one that spoke: since #110 the host grammar refuses an `@` in
    PUBLIC_BASE_URL's and ALLOWED_ORIGINS' authority too, in a sentence of its own that
    also says "credentials", and that second refusal must not hide the first one's loss."""
    (error,) = _refused(monkeypatch, {setting: value}).errors(include_input=False)
    assert error["msg"].startswith(f"Value error, {rule}")


#: An issuer whose password holds a delimiter, or that is typed with one slash: the
#: authority the URL parser reads is no longer `user:password@host`, so it is refused by
#: another of the issuer's rules, and the refusal still holds nothing of the value.
@pytest.mark.parametrize(
    ("value", "rule"),
    [
        (f"https://u:{WORD}/{WORD}@id.example.com", "has an invalid port"),
        (f"https://u:{WORD}?{WORD}@id.example.com", "has an invalid port"),
        (f"https://u:{WORD}#{WORD}@id.example.com", "has an invalid port"),
        (f"https:/u:{WORD}@id.example.com", "must be an absolute"),
    ],
    ids=["slash", "question-mark", "hash", "one-slash"],
)
def test_an_issuer_with_a_malformed_password_is_refused_by_a_rule_of_its_own(
    monkeypatch, value, rule
):
    text = str(_refused(monkeypatch, {"OIDC_ISSUER": value}))
    assert f"OIDC_ISSUER {rule}" in text
    assert WORD[:8] not in text and WORD[-8:] not in text


def test_an_issuer_may_hold_an_at_in_its_path(monkeypatch):
    """OpenID Connect Discovery permits an issuer path, and RFC 3986 §3.3 an `@` in a
    path segment: accepted, and kept exactly (the briefed round's P3 at `da6b10b`)."""
    issuer = "https://id.example.com/realms/account@example.com"
    for key, value in {
        **SECRETS,
        **OIDC,
        "OIDC_ISSUER": issuer,
        "PUBLIC_BASE_URL": "https://serialbox.example",
    }.items():
        monkeypatch.setenv(key, value)
    assert Settings(_env_file=None).oidc_issuer == issuer


#: The values a refusal row sets that belong to a valid configuration around it, which a
#: refusal may name (`AUTH_MODE=oidc needs …`): everything else a row sets is the value
#: under refusal, and none of it may appear.
AROUND = set(OIDC.values())
FOOTER = re.compile(r"\n *For further information visit \S+")


@pytest.mark.parametrize("label", list(STARTUP_REFUSALS))
def test_a_startup_refusal_quotes_nothing_of_the_value(monkeypatch, label):
    overrides = STARTUP_REFUSALS[label]
    # pydantic's own footer (a link to its docs) is not the refusal's.
    text = FOOTER.sub("", str(_refused(monkeypatch, overrides)))
    assert "Value error" in text
    for value in overrides.values():
        if value in AROUND:
            continue
        stripped = value.strip()
        # Three characters or fewer can be a word of the rule's own (`off`, `0`, `*`).
        if len(stripped) > 3:
            assert stripped not in text, f"{label} quotes {stripped!r}"
    assert "(got " not in text


@pytest.mark.parametrize(
    ("setting", "value", "named"),
    [
        ("TRUSTED_PROXIES", "127.0.0.1,proxy", "TRUSTED_PROXIES entry 2 is not an IP address"),
        (
            "TRUSTED_PROXIES",
            "127.0.0.1,::ffff:c000:201",
            "TRUSTED_PROXIES entry 2 is an IPv4-mapped IPv6 network",
        ),
        ("ALLOWED_HOSTS", "app.example,*", "ALLOWED_HOSTS entry 2 is not a host name"),
        ("ALLOWED_ORIGINS", "https://a.example,app.example", "ALLOWED_ORIGINS entry 2 is not"),
        (
            "ALLOWED_ORIGINS",
            "https://a.example,https://*.example",
            "ALLOWED_ORIGINS entry 2's host may not be a wildcard",
        ),
        (
            "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
            "https://a.example/cb,localhost:*",
            "MCP_OAUTH_ALLOWED_REDIRECT_URIS entry 2 is not",
        ),
    ],
    ids=[
        "trusted-proxies",
        "trusted-proxies-mapped",
        "allowed-hosts",
        "allowed-origins",
        "origin-host",
        "redirect-uris",
    ],
)
def test_a_list_setting_names_the_entry_by_its_position(monkeypatch, setting, value, named):
    """With the value withheld, the operator still learns which entry to fix."""
    assert named in str(_refused(monkeypatch, {setting: value}))


def test_the_https_refusal_names_the_setting_and_quotes_nothing(monkeypatch):
    text = str(_refused(monkeypatch, STARTUP_REFUSALS["oidc-plain-http"]))
    assert "AUTH_MODE=oidc needs an https PUBLIC_BASE_URL" in text
    assert "nas.home.arpa" not in text


#: The api as the image starts it (`Dockerfile`'s command, uvicorn through `app.launch`:
#: #217), on a port the system hands out: a refusal stops it before it binds, and a start
#: that failed to refuse serves on no port another process uses.
SHIPPED = [
    sys.executable,
    "-m",
    "app.launch",
    "app.main:app",
    "--host",
    "127.0.0.1",
    "--port",
    "0",
    "--no-proxy-headers",
    "--workers",
    "1",
]

#: Each process that builds `Settings`, as `docker compose` runs it, read by its whole
#: output: `migrate` (`alembic upgrade head`), the recovery command and the api's start.
#: Migrate and recovery print an uncaught refusal through the interpreter (they install
#: no log hygiene), and the api writes the refusal of its settings as its own text
#: (#149): in each, the refusal's own text is what keeps a key out, and the operator
#: reads there which setting and which rule.
PROCESSES = {
    "migrate": [sys.executable, "-m", "alembic", "upgrade", "head"],
    "recovery": [sys.executable, "-m", "app.auth.recovery", "list-principals"],
    "api": SHIPPED,
}
_KEY_STRETCHES = (KEY, KEY[:8], KEY[-8:])
#: `int()`'s own words past its limit ("Exceeds the limit (4300 digits) for integer string
#: conversion: value has 4301 digits; use sys.set_int_max_str_digits() …"), and its counts.
#: Not "digits" alone: a port's rule says "five digits" (#127).
_PARSER_WORDS = (
    "Exceeds the limit",
    "digits)",
    "max_str_digits",
    "4300",
    "4301",
    "9" * 8,
)


def _child_env(overrides: dict[str, str]) -> dict[str, str]:
    """The settings a row runs a process that reads them with: every secret the instance
    holds, as `.env` sets it, and the row's. The suite's own database URL stays, so a
    process that failed to refuse reaches the test database and no other. POSTGRES_HOST
    and POSTGRES_DB are read only with no DATABASE_URL, and then the URL is assembled
    from POSTGRES_*: its database is the suite's own too, never the configured one's
    name (#178)."""
    env = {k: v for k, v in SECRETS.items() if k != "DATABASE_URL"}
    env |= {"POSTGRES_DB": CHOSEN} | overrides
    if "POSTGRES_HOST" in overrides or "POSTGRES_DB" in overrides:
        env["DATABASE_URL"] = ""
    return env


def _child_reaches_configured(env: dict[str, str]) -> bool:
    """Whether a child started with `env` may reach the configured database.

    Delegates to `tests.child_database.reaches_the_configured` for every row without
    a query option. For #132's query-refusal rows (whose `DATABASE_URL` carries a
    query, or whose `POSTGRES_DB` carries `?`), checks that neither the stripped path
    nor any database-steering query parameter (`database`, `dbname`, `user`, `service`,
    `servicefile`, `dsn`) names the configured database."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    from tests.child_database import CONFIGURED
    from tests.conftest import as_postgres_reads

    def _query_steers(query: dict[str, str | tuple[str, ...]]) -> bool:
        if any(key in query for key in ("service", "servicefile", "dsn")):
            return True
        for key in ("database", "dbname", "user"):
            val = query.get(key)
            values = (val,) if isinstance(val, str) else (val or ())
            if any(as_postgres_reads(v) in CONFIGURED for v in values):
                return True
        return False

    raw_url = env.get("DATABASE_URL")
    if raw_url:
        try:
            url = make_url(raw_url)
        except (ArgumentError, ValueError):
            return False
        if url.query:
            stripped = url.set(query={}).render_as_string(hide_password=False)
            if reaches_the_configured({**env, "DATABASE_URL": stripped}):
                return True
            return _query_steers(dict(url.query))
    elif raw_url == "" and "?" in env.get("POSTGRES_DB", ""):
        head, _, _ = env["POSTGRES_DB"].partition("?")
        if reaches_the_configured({**env, "POSTGRES_DB": head}):
            return True
        probe = make_url(f"postgresql+asyncpg://u:p@db:5432/{env['POSTGRES_DB']}")
        return _query_steers(dict(probe.query))
    return reaches_the_configured(env)


#: (label, settings, what the operator must read, what must be nowhere in the output).
WHOLE_PROCESS = (
    [
        (label, dict(MISPLACED)[label], named, _KEY_STRETCHES)
        for label, named in (
            ("web-port-key", "WEB_PORT"),
            ("trusted-proxies-second-entry-key", "TRUSTED_PROXIES entry 2"),
            ("postgres-host-encoded-dsn", "POSTGRES_HOST"),
            ("public-base-url-encoded-at", "PUBLIC_BASE_URL"),
            ("oidc-issuer-bracketed-key", "OIDC_ISSUER"),
            ("database-url-port-key", "DATABASE_URL"),
            # #127: a port `make_url` cannot read is refused by the port rule too; this one
            # only `make_url` refuses, so it is the row that shows the engine never sees it.
            ("database-url-unreadable-key", "DATABASE_URL"),
            ("database-url-driver-key", "DATABASE_URL names a driver this image does not ship"),
            (
                "database-url-driver-key-dialect",
                "DATABASE_URL names a driver this image does not ship",
            ),
            (
                "postgres-host-character-key",
                "POSTGRES_HOST holds a character no database host may carry",
            ),
            (
                "database-url-host-character-key",
                "DATABASE_URL's host holds a character no database host may carry",
            ),
            (
                "database-url-query-port-key",
                "DATABASE_URL query parameter 1 is not supported",
            ),
            (
                "database-url-query-name-key",
                "DATABASE_URL query parameter 1 is not supported",
            ),
            (
                "database-url-query-bare-key",
                "DATABASE_URL query parameter 1 is not a name=value pair",
            ),
            (
                "database-url-query-ssl-key",
                "DATABASE_URL query parameter ssl must be one of",
            ),
            (
                "database-url-query-tsa-key",
                "DATABASE_URL query parameter target_session_attrs must be one of",
            ),
            (
                "database-url-query-repeated-key",
                "DATABASE_URL query parameter ssl may only appear once",
            ),
            (
                "postgres-db-query-key",
                "POSTGRES_DB may not contain '?'",
            ),
        )
    ]
    + [
        (label, overrides, rule, _PARSER_WORDS)
        for label, overrides, rule in BOUNDARY
        if label in ("web-port-4300-digits", "web-port-4301-digits")
    ]
    + [
        # #154: each process that reads the settings refuses a count the clock cannot count
        # back, where `migrate` and the recovery command ran with it and the api served.
        # Nothing of the number, and nothing of `timedelta`'s or `datetime`'s own refusal.
        (
            f"audit-retention-{label}",
            {"AUDIT_RETENTION_DAYS": days},
            "AUDIT_RETENTION_DAYS must be a whole number of days, at least 1, "
            "and no more days than the calendar goes back",
            (days, "magnitude", "out of range", "OverflowError"),
        )
        for label, days in (("past-the-calendar", "800000"), ("past-timedelta", "1500000000"))
    ]
)


@pytest.mark.parametrize("process", list(PROCESSES))
@pytest.mark.parametrize(
    ("label", "overrides", "named", "absent"), WHOLE_PROCESS, ids=[w[0] for w in WHOLE_PROCESS]
)
def test_no_process_that_reads_settings_prints_the_key(process, label, overrides, named, absent):
    env = {**os.environ, **_child_env(overrides)}
    # Before the child runs: a refusal that failed to happen reaches no configured name.
    assert not _child_reaches_configured(env), label
    run = subprocess.run(
        PROCESSES[process],
        cwd=ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = run.stdout + run.stderr
    assert run.returncode != 0, output  # the refusal stopped it
    for stretch in absent:
        assert stretch not in output
    assert named in output  # the operator still reads which setting and which rule


#: Each translation of a parser's or a conversion's own refusal, called directly, as
#: (call, the value it is given). `from None` is what keeps the native exception out of
#: a traceback of the translation: Python prints a context's message (round 2 at
#: `7328865`, on Deliberate call 5). Through `Settings` it is equivalent, because a
#: `ValidationError` prints no cause of the error it wraps.
TRANSLATIONS = [
    ("url", lambda value: config._url(value, "X"), f"https://[{KEY}]"),
    ("postgres-host", config._database_host, f"postgresql://u:{KEY}%40db"),
    ("trusted-proxies", Settings._validate_trusted_proxies, f"127.0.0.1,{KEY}"),
    ("database-url", Settings._validate_database_url, f"postgresql+asyncpg://u:pw@db:{KEY}/x"),
    ("postgres-host-brackets", config._database_host, f"[{KEY}]"),
    # #154: `timedelta`'s refusal quotes the number, `datetime`'s says what it missed.
    ("audit-retention-past-timedelta", Settings._validate_audit_retention_days, 1500000000),
    ("audit-retention-past-the-calendar", Settings._validate_audit_retention_days, 800000),
]


@pytest.mark.parametrize(("label", "call", "value"), TRANSLATIONS, ids=[t[0] for t in TRANSLATIONS])
def test_a_translation_carries_nothing_of_the_native_refusal(label, call, value):
    with pytest.raises(ValueError) as refused:
        call(value)
    assert refused.value.__cause__ is None and refused.value.__suppress_context__
    printed = "".join(traceback.format_exception(refused.value))
    for said in (KEY[:8], "digits", "4301", str(value), "magnitude", "out of range"):
        assert said not in printed


# --- #149: the api's own start writes a refusal of its settings ---------------------
#
# The api started alone (or recreated with a changed environment while the rest stays up)
# does not go through `migrate`, so its own output is the only place the operator reads
# why it stopped. Its log hygiene keeps an uncaught exception's frames and type and no
# message (#84), which hid the refusal's sentence too. `app.main` builds the settings
# before the app and hands the hygiene that one `ValidationError`: the record is the
# server's sentence and the refusal's own text, as `migrate` prints it.

#: The record's first line, as a literal: a test naming the fix's constant fails to
#: import against a tree without it, and masks the whole file.
REFUSED_AT_START = "The settings were refused; the process stops\n"

#: The issue's rows, each with the sentence the operator must read: a refusal from before
#: #117, the mapped network in both spellings, and the position of a second entry.
ISSUE_ROWS = {
    "not-a-cidr": (
        {"TRUSTED_PROXIES": "192.0.2.0/33"},
        "TRUSTED_PROXIES entry 1 is not an IP address or a CIDR range",
    ),
    "mapped": (
        {"TRUSTED_PROXIES": "::ffff:c000:200/120"},
        "TRUSTED_PROXIES entry 1 is an IPv4-mapped IPv6 network, which trusts no proxy: "
        "write the IPv4 network it maps",
    ),
    "mapped-dotted": (
        {"TRUSTED_PROXIES": "::ffff:192.0.2.0/120"},
        "TRUSTED_PROXIES entry 1 is an IPv4-mapped IPv6 network, which trusts no proxy: "
        "write the IPv4 network it maps",
    ),
    "mapped-second-entry": (
        {"TRUSTED_PROXIES": "127.0.0.1,::ffff:c000:200/120"},
        "TRUSTED_PROXIES entry 2 is an IPv4-mapped IPv6 network",
    ),
    "not-a-cidr-second-entry": (
        {"TRUSTED_PROXIES": "127.0.0.1,192.0.2.0/33"},
        "TRUSTED_PROXIES entry 2 is not an IP address or a CIDR range",
    ),
}

#: A placeholder credential in each setting that can carry one, from `CREDENTIALS`.
START_CREDENTIALS = (
    "public-base-url-user-password",
    "public-base-url-oidc-plain-http",
    "oidc-issuer-userinfo",
    "allowed-origins-userinfo",
    "redirect-uris-userinfo",
    "allowed-hosts-userinfo",
    "web-bind-wildcard",
    "postgres-host-userinfo",
    "trusted-proxies-userinfo",
    "trusted-proxies-zone",
    "web-port-userinfo",
    "auth-mode-userinfo",
)

#: #174: refusals pydantic raises itself, of a setting of the wrong type, alone and beside
#: one of the validators' own, in either order (the record lists the errors in the order
#: of the fields). Each as (settings, every error the record holds, in order, as
#: (the field as pydantic names it, the line under it, the type), stretches of the value
#: that must be nowhere). pydantic names the field in lower case and says its own
#: sentence, never `Value error, `. A flag that is no boolean is the placeholder
#: credential, as a key pasted onto the wrong line would be. Since #211 the one setting
#: pydantic converts itself is SERIALBOX_BUNDLED_INGRESS: AUDIT_RETENTION_DAYS's word, its
#: fraction and its digits past `int()`'s limit, the three rows #174 drove here, are the
#: retention rules' (`STARTUP_REFUSALS`), and a count and a fraction stand in for them.
_BOOL_PARSING = "Input should be a valid boolean, unable to interpret input"
NATIVE_ROWS = {
    "bundled-ingress-a-count": (
        {"SERIALBOX_BUNDLED_INGRESS": "3650"},
        (("serialbox_bundled_ingress", _BOOL_PARSING, "bool_parsing"),),
        ("3650",),
    ),
    "bundled-ingress-fractional": (
        {"SERIALBOX_BUNDLED_INGRESS": "61049.4096"},
        (("serialbox_bundled_ingress", _BOOL_PARSING, "bool_parsing"),),
        ("61049", ".4096"),
    ),
    "bundled-ingress-not-a-boolean": (
        {"SERIALBOX_BUNDLED_INGRESS": WORD},
        (("serialbox_bundled_ingress", _BOOL_PARSING, "bool_parsing"),),
        (),
    ),
    # A validator's refusal first: TRUSTED_PROXIES is read before SERIALBOX_BUNDLED_INGRESS
    # (AUDIT_RETENTION_DAYS until #211, whose word is now a validator's).
    "mixed-validator-first": (
        {"TRUSTED_PROXIES": f"u:{WORD}@10.0.0.1", "SERIALBOX_BUNDLED_INGRESS": WORD},
        (
            (
                "trusted_proxies",
                "Value error, TRUSTED_PROXIES entry 1 is not an IP address or a CIDR range",
                "value_error",
            ),
            ("serialbox_bundled_ingress", _BOOL_PARSING, "bool_parsing"),
        ),
        ("10.0.0.1",),
    ),
    # pydantic's first: SERIALBOX_BUNDLED_INGRESS is read before WEB_BIND.
    "mixed-native-first": (
        {"SERIALBOX_BUNDLED_INGRESS": WORD, "WEB_BIND": f"*.{WORD}.home.arpa"},
        (
            ("serialbox_bundled_ingress", _BOOL_PARSING, "bool_parsing"),
            ("web_bind", "Value error, WEB_BIND may not be a wildcard", "value_error"),
        ),
        ("home.arpa",),
    ),
}

#: Every row the api's start is driven with: each of `STARTUP_REFUSALS`, the issue's,
#: the credentials' and pydantic's own. Literal rows, so nothing the code under test
#: computes decides what is driven.
START_ROWS = {
    **{f"refusal-{label}": overrides for label, overrides in STARTUP_REFUSALS.items()},
    **{f"issue-{label}": overrides for label, (overrides, _said) in ISSUE_ROWS.items()},
    **{f"credential-{label}": dict(CREDENTIALS)[label] for label in START_CREDENTIALS},
    **{f"native-{label}": overrides for label, (overrides, _e, _a) in NATIVE_ROWS.items()},
}


def _start(overrides: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **_child_env(overrides)}
    # Before the api starts: a start that failed to refuse reaches no configured name. A
    # row that would is every start test's error, never a start.
    assert not _child_reaches_configured(env), sorted(overrides)
    try:
        return subprocess.run(
            SHIPPED,
            cwd=ROOT / "backend",
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as hung:
        # A start that failed to refuse serves until it is stopped: a failed row, not a
        # failed fixture.
        return subprocess.CompletedProcess(SHIPPED, None, str(hung.stdout), str(hung.stderr))


@pytest.fixture(scope="module")
def api_starts() -> dict[str, subprocess.CompletedProcess[str]]:
    """Every row's start, run once, several at a time: each is a process of its own."""
    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        runs = {label: pool.submit(_start, overrides) for label, overrides in START_ROWS.items()}
    return {label: run.result() for label, run in runs.items()}


@pytest.mark.parametrize("label", list(START_ROWS))
def test_the_api_start_writes_the_refusal_migrate_prints(monkeypatch, api_starts, label):
    """One record, and nothing else: the server's sentence, then the refusal's own text,
    exactly as building `Settings` in the same environment raises it (what `migrate`
    prints after the frames). The process still stops, with the status the
    uncaught-exception hook leaves."""
    run = api_starts[label]
    for key, value in _child_env(START_ROWS[label]).items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError) as refused:
        Settings()
    assert run.returncode == 1, run.stderr
    assert run.stdout == ""
    assert run.stderr == REFUSED_AT_START + str(refused.value) + "\n"


@pytest.mark.parametrize("label", list(START_ROWS))
def test_the_api_start_names_the_setting_and_quotes_nothing(api_starts, label):
    """Read off literals alone: the refusal's sentence is there, it names a setting the
    row sets, and neither stream holds anything of the value, a secret the instance holds
    or a placeholder credential. A row of pydantic's own refusals (#174) names each field
    as pydantic does, in lower case, with pydantic's sentence and type, every error of
    the refusal in the one record; any other row is a validator's, `Value error, ` and
    the setting's own name."""
    run = api_starts[label]
    overrides = START_ROWS[label]
    output = run.stdout + run.stderr
    assert run.returncode == 1, run.stderr
    assert run.stdout == ""
    assert run.stderr.startswith(REFUSED_AT_START), run.stderr
    assert "<omitted>" not in output and "Uncaught exception" not in output
    if label.startswith("native-"):
        _settings, errors, absent = NATIVE_ROWS[label.removeprefix("native-")]
        count = f"{len(errors)} validation error{'s' if len(errors) > 1 else ''} for Settings"
        assert run.stderr.startswith(REFUSED_AT_START + count + "\n"), run.stderr
        assert run.stderr.count(REFUSED_AT_START) == 1, run.stderr
        assert run.stderr.count("[type=") == len(errors), run.stderr
        at = 0
        for field, said, kind in errors:  # each in turn, after the one before it
            error = f"\n{field}\n  {said} [type={kind}]\n"
            assert error in run.stderr[at:], (error, run.stderr)
            at = run.stderr.index(error, at) + 1
        if not any(kind == "value_error" for _f, _s, kind in errors):
            assert "Value error" not in output, run.stderr  # pydantic spoke, not a validator
        for stretch in absent:
            assert stretch not in output, f"{label} quotes {stretch!r}"
    else:
        assert "Value error, " in run.stderr, run.stderr  # one of ours, not pydantic's own
        assert any(setting in run.stderr for setting in overrides), run.stderr
    text = FOOTER.sub("", output)
    for value in overrides.values():
        stripped = value.strip()
        if value not in AROUND and len(stripped) > 3:
            assert stripped not in text, f"{label} quotes {stripped!r}"
    for secret in (DB_PASSWORD, CLIENT_SECRET, SIGNING_KEY, WORD):
        for stretch in (secret, secret[:8], secret[-8:]):
            assert stretch not in output
    assert "input_value" not in output and "(got " not in output


@pytest.mark.parametrize("row", list(ISSUE_ROWS))
def test_the_api_start_names_the_entry_and_its_rule(api_starts, row):
    """The issue's reproduction, through the shipped command: the setting, the rule and
    the entry's position, and nothing of the entry."""
    overrides, said = ISSUE_ROWS[row]
    run = api_starts[f"issue-{row}"]
    assert run.returncode == 1, run.stderr
    assert said in run.stderr, run.stderr
    for fragment in ("192.0.2", "c000", "/33", "/120"):
        assert fragment not in run.stdout + run.stderr


def test_every_credential_row_carries_the_credential():
    """The credential rows reach a refusal with the placeholder in the value."""
    for label in START_CREDENTIALS:
        assert any(WORD in value for value in START_ROWS[f"credential-{label}"].values()), label


# --- #178: a child reaches the suite's own database, never the configured one ---------
#
# A row that blanks DATABASE_URL has its child assemble the URL from POSTGRES_*, and
# POSTGRES_DB, unless the row's child is given another, is the configured database's
# name. Each row expects its child to refuse before it connects; if that refusal ever
# failed, `migrate` would run `alembic upgrade head` on whatever the URL reaches. So each
# child is given the suite's own database's name, and its environment is asserted before
# it runs (above) and here, row by row.

#: Every row a process that reads the settings is run with: `migrate`, the recovery
#: command and the api alike for `WHOLE_PROCESS`, the api's start for `START_ROWS`.
CHILD_ROWS = {
    **{f"process-{row[0]}": row[1] for row in WHOLE_PROCESS},
    **{f"start-{label}": overrides for label, overrides in START_ROWS.items()},
}

#: The rows that blank DATABASE_URL, named as literals: the class #178 is about.
ASSEMBLING = {
    "process-postgres-host-encoded-dsn",
    "process-postgres-host-character-key",
    "process-postgres-db-query-key",
    "start-refusal-postgres-host-port",
    "start-refusal-postgres-host-brackets",
    "start-refusal-postgres-host-grammar",
    "start-refusal-postgres-db-query",
    "start-credential-postgres-host-userinfo",
}


@pytest.mark.parametrize("label", list(CHILD_ROWS))
def test_a_child_is_handed_a_database_of_the_suites_own(label):
    """Whatever its host, the child reaches the suite's own database or none, never a name
    the configured database goes by, as Postgres reads a name; a child that assembles its
    URL is given the chosen database's name."""
    env = {**os.environ, **_child_env(CHILD_ROWS[label])}
    assert not _child_reaches_configured(env)
    if label in ASSEMBLING:
        assert env["DATABASE_URL"] == ""
        if "POSTGRES_DB" not in CHILD_ROWS[label]:
            assert env["POSTGRES_DB"] == CHOSEN


def test_the_rows_that_assemble_a_url_are_the_ones_named():
    """The rows the test above holds to the chosen name are every row that blanks
    DATABASE_URL, so a row added later that assembles its URL is held too."""
    assert {
        label
        for label, overrides in CHILD_ROWS.items()
        if _child_env(overrides).get("DATABASE_URL") == ""
    } == ASSEMBLING


# --- #110: a host setting is judged whole ------------------------------------------
#
# `validate_host_pattern` judged the normalised entry, and `normalize_host` drops
# everything after a single colon, so an entry holding userinfo lost its password and
# its host before the grammar saw it: `u:pw@x.home.arpa` was accepted as the host `u`.

#: (setting, what goes in front of the shape, what goes after it, what the refusal names).
#: A list setting has an accepted entry first, so the refusal must name entry 2.
HOST_SETTINGS = [
    ("ALLOWED_HOSTS", "a.home.arpa,", "", "ALLOWED_HOSTS entry 2"),
    ("WEB_BIND", "", "", "WEB_BIND"),
    ("PUBLIC_BASE_URL", "https://", "", "PUBLIC_BASE_URL"),
    ("ALLOWED_ORIGINS", "https://a.home.arpa,https://", "", "ALLOWED_ORIGINS entry 2"),
]
#: The acceptance's shapes, the credential in each part that can carry one.
HOST_SHAPES = {
    "user-password": f"u:{WORD}@x.home.arpa",
    "password-alone": f":{WORD}@x.home.arpa",
    "user-alone": f"{WORD}@x.home.arpa",
    "port-word": f"x.home.arpa:{WORD}",
    # Five characters or fewer, so the port's length does not refuse it before its digits
    # are checked: `int()` would refuse it in a sentence of its own, quoting it.
    "port-short-word": "x.home.arpa:k3y9",
    "port-zero": "x.home.arpa:0",
    "port-65536": "x.home.arpa:65536",
    "port-digits": "x.home.arpa:" + "9" * 5000,
    "path": f"x.home.arpa/{WORD}",
    "query": f"x.home.arpa?{WORD}",
    "fragment": f"x.home.arpa#{WORD}",
}
HOST_ROWS = [
    (f"{setting.lower()}-{shape}", setting, before + value + after, named)
    for setting, before, after, named in HOST_SETTINGS
    for shape, value in HOST_SHAPES.items()
]


@pytest.mark.parametrize(
    ("setting", "value", "named"), [r[1:] for r in HOST_ROWS], ids=[r[0] for r in HOST_ROWS]
)
def test_a_host_setting_is_refused_whole_and_quotes_nothing(monkeypatch, setting, value, named):
    refused = _refused(monkeypatch, {setting: value})
    (error,) = refused.errors(include_input=False)
    assert error["loc"] == (setting.lower(),) and error["type"] == "value_error"
    # The setting, and in a list the entry's position, then the rule (or `'s host`).
    assert re.match(rf"Value error, {re.escape(named)}(?: |'s host )", error["msg"])
    text = FOOTER.sub("", str(refused))
    for stretch in (WORD, WORD[:8], WORD[-8:], "x.home.arpa", "65536", "9" * 8):
        assert stretch not in text


#: A redirect pattern is the operator's configuration: a password in it is a password
#: kept in the open, so userinfo in its authority is refused, as in ALLOWED_ORIGINS.
@pytest.mark.parametrize(
    "value",
    [
        f"https://u:{WORD}@h.example/cb",
        f"https://:{WORD}@h.example/cb",
        f"https://{WORD}@h.example/cb",
        f"http://u:{WORD}@localhost:*",
    ],
    ids=["user-password", "password-alone", "user-alone", "loopback-any-port"],
)
def test_a_redirect_pattern_with_userinfo_is_refused(monkeypatch, value):
    refused = _refused(
        monkeypatch, {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": f"https://a.example/cb,{value}"}
    )
    (error,) = refused.errors(include_input=False)
    assert (
        error["msg"]
        == "Value error, MCP_OAUTH_ALLOWED_REDIRECT_URIS entry 2 carries no credentials"
    )
    for stretch in (WORD, WORD[:8], WORD[-8:]):
        assert stretch not in str(refused)


@pytest.mark.parametrize(
    "value", ["http://localhost:*", "https://*.example.com/*", "https://h.example/realm@x/cb"]
)
def test_a_redirect_pattern_without_userinfo_is_kept(monkeypatch, value):
    for key, setting in {**SECRETS, "MCP_OAUTH_ALLOWED_REDIRECT_URIS": value}.items():
        monkeypatch.setenv(key, setting)
    assert Settings(_env_file=None).mcp_oauth_allowed_redirect_uri_patterns == [value]


LABEL63 = "a" * 63
NAME253 = ".".join(["b" * 63, "c" * 63, "d" * 63, "e" * 61])


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("ALLOWED_HOSTS", "a" * 64),
        ("ALLOWED_HOSTS", f"{'a' * 64}.home.arpa"),
        ("ALLOWED_HOSTS", NAME253 + "f"),
        ("ALLOWED_HOSTS", "9" * 5000),
        ("WEB_BIND", "a" * 64),
        ("PUBLIC_BASE_URL", f"https://{NAME253}f"),
        ("ALLOWED_ORIGINS", f"https://{'a' * 64}.home.arpa"),
    ],
    ids=["label-64", "label-64-in-name", "name-254", "digits-5000", "bind", "base", "origins"],
)
def test_a_name_longer_than_dns_allows_is_refused(monkeypatch, setting, value):
    refused = _refused(monkeypatch, {setting: value})
    assert "is longer than a DNS name may be" in str(refused)
    assert value[-20:] not in str(refused)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("ALLOWED_HOSTS", LABEL63),
        ("ALLOWED_HOSTS", f"*.{LABEL63}.home.arpa"),
        ("ALLOWED_HOSTS", NAME253),
        ("ALLOWED_HOSTS", NAME253 + "."),
        ("WEB_BIND", NAME253),
        ("PUBLIC_BASE_URL", f"https://{NAME253}:8443"),
        ("ALLOWED_ORIGINS", f"https://{LABEL63}.home.arpa"),
    ],
    ids=["label-63", "wildcard-label-63", "name-253", "name-253-dotted", "bind", "base", "origins"],
)
def test_a_name_at_dns_limits_is_accepted(monkeypatch, setting, value):
    for key, kept in {**SECRETS, setting: value}.items():
        monkeypatch.setenv(key, kept)
    Settings(_env_file=None)


@pytest.mark.parametrize(
    "value",
    ["[999]", "[" + "9" * 5000 + "]", "[db]", "[192.0.2.1]", "[]", "db]", "[::1"],
    ids=["digits", "digits-5000", "name", "ipv4", "empty", "stray-close", "unclosed"],
)
def test_postgres_host_brackets_hold_an_ipv6_address_alone(monkeypatch, value):
    refused = _refused(monkeypatch, {"POSTGRES_HOST": value})
    (error,) = refused.errors(include_input=False)
    assert (
        str(error["ctx"]["error"])
        == "POSTGRES_HOST holds brackets around something other than an IPv6 address"
    )
    assert "999" not in str(refused)


@pytest.mark.parametrize(
    ("value", "host"),
    [
        ("db", "db"),
        ("[::1]", "[::1]"),
        ("::1", "[::1]"),
        ("[fd00::10]", "[fd00::10]"),
    ],
)
def test_postgres_host_keeps_what_it_accepted(monkeypatch, value, host):
    for key, kept in {**SECRETS, "POSTGRES_HOST": value}.items():
        monkeypatch.setenv(key, kept)
    url = Settings(_env_file=None).database_url
    assert f"@{host}:5432/" in url


@pytest.mark.parametrize(
    "value",
    [
        "placeholder://u:pw@db/x",
        "postgresql://u:pw@db/x",
        "postgresql+psycopg2://u:pw@db/x",
        "POSTGRESQL+ASYNCPG://u:pw@db/x",
        "sqlite+aiosqlite:///x.db",
    ],
)
def test_database_url_names_the_driver_the_image_ships(monkeypatch, value):
    refused = _refused(monkeypatch, {"DATABASE_URL": value})
    (error,) = refused.errors(include_input=False)
    assert error["msg"] == (
        "Value error, DATABASE_URL names a driver this image does not ship — "
        "postgresql+asyncpg://user:password@host:port/database"
    )
    driver = value.partition(":")[0]
    if driver.lower() != "postgresql":
        assert driver not in str(refused)


def test_database_url_accepts_the_shipped_driver(monkeypatch):
    value = "postgresql+asyncpg://u:pw@db:5432/x"
    for key, kept in {**SECRETS, "DATABASE_URL": value}.items():
        monkeypatch.setenv(key, kept)
    assert Settings(_env_file=None).database_url == value


# --- #127: a port is at most five digits as written, in every setting that holds one --
#
# The host grammar stripped a port's leading zeros before it counted its digits, so `:`,
# 5,000 zeros and `80` was port 80 to it and to the web image's startup script, while
# every reader that converts a URL's port with `int()` could not read it at all. Each
# setting that holds a port now takes one spelling: one to five digits as written,
# leading zeros counted, valued 1 to 65535 (`hostnames.is_port`).

#: (setting, the value with `{port}` where the port goes, the refusal's opening words).
#: A list setting has an accepted entry first, so its refusal must name entry 2.
PORT_SETTINGS = [
    (
        "ALLOWED_HOSTS",
        "a.home.arpa,x.home.arpa:{port}",
        "ALLOWED_HOSTS entry 2 has a port that is not a number from 1 to 65535 in at most "
        "five digits",
    ),
    (
        "ALLOWED_HOSTS",
        "a.home.arpa,[fd00::10]:{port}",
        "ALLOWED_HOSTS entry 2 has a port that is not a number from 1 to 65535 in at most "
        "five digits",
    ),
    (
        "WEB_BIND",
        "x.home.arpa:{port}",
        "WEB_BIND has a port that is not a number from 1 to 65535 in at most five digits",
    ),
    ("PUBLIC_BASE_URL", "https://x.home.arpa:{port}", "PUBLIC_BASE_URL has an invalid port"),
    ("PUBLIC_BASE_URL", "http://[fd00::10]:{port}", "PUBLIC_BASE_URL has an invalid port"),
    (
        "ALLOWED_ORIGINS",
        "https://a.home.arpa,https://x.home.arpa:{port}",
        "ALLOWED_ORIGINS entry 2's host has a port that is not a number from 1 to 65535 in "
        "at most five digits",
    ),
    ("OIDC_ISSUER", "https://id.example.com:{port}", "OIDC_ISSUER has an invalid port"),
    ("OIDC_ISSUER", "https://[fd00::10]:{port}/realm", "OIDC_ISSUER has an invalid port"),
    (
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
        "https://a.example/cb,https://h.example:{port}/cb",
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS entry 2 has a port that is not * or a number from 1 "
        "to 65535 in at most five digits",
    ),
    (
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
        "https://a.example/cb,http://[::1]:{port}/cb",
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS entry 2 has a port that is not * or a number from 1 "
        "to 65535 in at most five digits",
    ),
    (
        "POSTGRES_PORT",
        "{port}",
        "POSTGRES_PORT is a port number from 1 to 65535 in at most five digits",
    ),
    (
        "DATABASE_URL",
        "postgresql+asyncpg://u:pw@db:{port}/x",
        "DATABASE_URL has a port that is not a number from 1 to 65535 in at most five digits",
    ),
    (
        "DATABASE_URL",
        "postgresql+asyncpg://u:pw@[fd00::10]:{port}/x",
        "DATABASE_URL has a port that is not a number from 1 to 65535 in at most five digits",
    ),
    ("WEB_PORT", "{port}", "WEB_PORT is a port number from 1 to 65535 in at most five digits"),
]
_PORT_IDS = [f"{row[0].lower()}-{'v6' if '[' in row[1] else 'name'}" for row in PORT_SETTINGS]
#: Five digits as written, and the number each means.
FIVE_DIGITS = {"00080": 80, "65535": 65535, "00001": 1}
#: Six and seven, and the issue's padding: no reader takes them as a port.
PAST_FIVE = {
    "000080": "000080",
    "065535": "065535",
    "0065535": "0065535",
    "padded-80": "0" * 5000 + "80",
}


def _port_read(setting: str, settings: Settings, value: str) -> int | None:
    """The port each setting's readers read, from what `Settings` kept: a URL's by
    `.port` (the Origin guard's normaliser, the issuer's fetch, the callback built from
    PUBLIC_BASE_URL), a database URL's by SQLAlchemy's parser, a host entry's by the
    grammar's own reduction, a number as itself."""
    from urllib.parse import urlsplit

    from sqlalchemy.engine import make_url

    if setting in ("WEB_PORT", "POSTGRES_PORT"):
        return getattr(settings, setting.lower())
    if setting == "DATABASE_URL":
        return make_url(settings.database_url).port
    entry = getattr(settings, setting.lower()).split(",")[-1]
    if setting in ("ALLOWED_HOSTS", "WEB_BIND"):
        return urlsplit(f"//{entry}").port
    return urlsplit(entry).port


def _kept(monkeypatch, overrides: dict[str, str]) -> Settings:
    for key, value in {**SECRETS, **overrides}.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)


@pytest.mark.parametrize("port", list(FIVE_DIGITS))
@pytest.mark.parametrize(("setting", "value", "rule"), PORT_SETTINGS, ids=_PORT_IDS)
def test_a_port_of_five_digits_is_accepted_and_read_alike(monkeypatch, setting, value, rule, port):
    configured = value.format(port=port)
    settings = _kept(monkeypatch, {setting: configured})
    assert _port_read(setting, settings, configured) == FIVE_DIGITS[port]


@pytest.mark.parametrize("port", list(PAST_FIVE))
@pytest.mark.parametrize(("setting", "value", "rule"), PORT_SETTINGS, ids=_PORT_IDS)
def test_a_port_past_five_digits_is_refused_by_the_port_rule(
    monkeypatch, setting, value, rule, port
):
    refused = _refused(monkeypatch, {setting: value.format(port=PAST_FIVE[port])})
    (error,) = refused.errors(include_input=False)
    assert error["loc"] == (setting.lower(),) and error["type"] == "value_error"
    if (setting, port) == ("DATABASE_URL", "padded-80"):
        # SQLAlchemy's own parser cannot convert it, and speaks first (#61's translation).
        rule = "DATABASE_URL is not a URL SQLAlchemy can read"
    assert error["msg"].startswith(f"Value error, {rule}")
    text = FOOTER.sub("", str(refused))
    for said in ("000080", "065535", "0" * 8, "digits)", "4300", "4302"):
        assert said not in text


#: A redirect pattern's port that FastMCP's matcher compares as text: `*` matches any,
#: and an absent or empty one is the scheme's default. Kept as written.
@pytest.mark.parametrize(
    "value",
    ["http://localhost:*/cb", "http://[::1]:*/cb", "http://localhost:/cb", "https://h.example/cb"],
    ids=["any", "v6-any", "empty", "none"],
)
def test_a_redirect_pattern_port_that_is_any_or_none_is_kept(monkeypatch, value):
    settings = _kept(monkeypatch, {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": value})
    assert settings.mcp_oauth_allowed_redirect_uri_patterns == [value]


#: A literal port FastMCP compares as text matches only a redirect URI spelled the same,
#: and a client's registered URI is normalised by pydantic: one that is no port number
#: matches nothing, so it is refused like any other port that is not one.
@pytest.mark.parametrize("port", ["8*", "http", "0", "65536", "+80"])
def test_a_redirect_pattern_port_that_is_no_number_is_refused(monkeypatch, port):
    value = f"https://a.example/cb,http://localhost:{port}/cb"
    (error,) = _refused(monkeypatch, {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": value}).errors(
        include_input=False
    )
    assert error["msg"].startswith(
        "Value error, MCP_OAUTH_ALLOWED_REDIRECT_URIS entry 2 has a port that is not *"
    )


#: Values SQLAlchemy's `int()` read as a port and no other setting spells as one.
@pytest.mark.parametrize("port", ["0", "65536", "+5432", "54_32", "٥٤٣٢"])
def test_a_database_url_port_int_reads_but_no_setting_spells_is_refused(monkeypatch, port):
    from sqlalchemy.engine import make_url

    value = f"postgresql+asyncpg://u:pw@db:{port}/x"
    assert make_url(value).port is not None  # SQLAlchemy reads it
    (error,) = _refused(monkeypatch, {"DATABASE_URL": value}).errors(include_input=False)
    assert error["msg"] == (
        "Value error, DATABASE_URL has a port that is not a number from 1 to 65535 in at "
        "most five digits"
    )


#: (a URL, the port text the reader converts). Each helper spells out a reader's own
#: parse, so each is held to that reader over the shapes that parse distinguishes.
URL_PORTS = [
    ("https://h.example", ""),
    ("https://h.example:", ""),
    ("https://h.example:00080", "00080"),
    ("https://u:p@h.example:8443/x", "8443"),
    ("https://u:p:q@h.example:8443", "8443"),
    ("https://[fd00::10]:8080/realm", "8080"),
    ("https://[fd00::10]", ""),
    ("https://h.example:1:2", "1:2"),
]


@pytest.mark.parametrize(("url", "port"), URL_PORTS)
def test_the_url_port_is_the_text_urlsplit_converts(url, port):
    from urllib.parse import urlsplit

    parsed = urlsplit(url)
    assert config._url_port(parsed) == port
    assert (parsed._hostinfo[1] or "") == port  # the parser's own reading


@pytest.mark.parametrize(
    ("url", "port"),
    [
        ("postgresql+asyncpg://u:pw@db:5432/x", "5432"),
        ("postgresql+asyncpg://u:pw@db/x", None),
        ("postgresql+asyncpg://u:p:w@[fd00::10]:00080/x?ssl=require", "00080"),
        ("postgresql+asyncpg://db:6543", "6543"),
        ("postgresql+asyncpg://u@db:6543?x=1:2", "6543"),
    ],
)
def test_the_database_url_port_is_the_text_sqlalchemy_converts(url, port):
    from sqlalchemy.engine import make_url

    assert config._DATABASE_URL_PORT.match(url)["port"] == port
    assert make_url(url).port == (int(port) if port else None)


@pytest.mark.parametrize(
    "netloc",
    [
        "localhost",
        "localhost:*",
        "localhost:",
        "h.example:8443",
        "a:b:80",
        "[::1]:*",
        "[::1]",
        "[::1",
        "u:p@h.example:00080",
    ],
)
def test_the_redirect_pattern_port_is_the_text_fastmcp_compares(netloc):
    from fastmcp.server.auth.redirect_validation import _parse_host_port

    assert config._redirect_pattern_port(netloc) == _parse_host_port(netloc)[1]


# --- #154: AUDIT_RETENTION_DAYS is a count the clock can count back -------------------
#
# Each retention pass prunes what is older than AUDIT_RETENTION_DAYS ago
# (`prune_retained`). A count the calendar cannot go back from now was accepted, and every
# pass failed on it with the API up, logged as "audit retention pass failed" and nothing
# that named the setting. The bound is the calendar's on the day of the start, as #119
# took it for `prune-audit --older-than-days`.

#: The rule's sentence, written out: never read from the code under test.
RETENTION_RULE = (
    "AUDIT_RETENTION_DAYS must be a whole number of days, at least 1, "
    "and no more days than the calendar goes back"
)

#: (label, the instant the clock is pinned to, the most days the calendar goes back from
#: it), the days written out as `date.toordinal() - 1` gives them. The first and the last
#: microsecond of a day go back as far, to the calendar's first day; a year on goes a year
#: further, so the bound is the day's and never a fixed number.
RETENTION_CLOCKS = [
    ("midnight", datetime(2026, 12, 13, tzinfo=UTC), 739962),
    ("last-microsecond", datetime(2026, 12, 13, 23, 59, 59, 999999, tzinfo=UTC), 739962),
    ("a-year-on", datetime(2027, 12, 13, tzinfo=UTC), 740327),
]


def _pin_the_clock(monkeypatch, instant: datetime) -> None:
    """`app.config`'s clock reads `instant`: the bound is a rule about the day, so the
    day is pinned, never hoped for."""

    class Pinned(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant if tz is None else instant.astimezone(tz)

    # Not raising: a tree whose `app.config` reads no clock (unfixed `main`) still runs
    # the test, and fails on what it accepts, never on a missing name.
    monkeypatch.setattr(config, "datetime", Pinned, raising=False)


@pytest.mark.parametrize(
    ("label", "instant", "bound"), RETENTION_CLOCKS, ids=[c[0] for c in RETENTION_CLOCKS]
)
def test_the_retention_bound_is_the_calendars_on_the_day(monkeypatch, label, instant, bound):
    """The bound is accepted and the next day refused, by the rule's own raise, in its
    sentence and quoting nothing of the number."""
    _pin_the_clock(monkeypatch, instant)
    with monkeypatch.context() as patch:
        patch.setenv("AUDIT_RETENTION_DAYS", str(bound))
        assert Settings(_env_file=None).audit_retention_days == bound
    refused = _refused(monkeypatch, {"AUDIT_RETENTION_DAYS": str(bound + 1)})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("audit_retention_days",))
    assert str(error["ctx"]["error"]) == RETENTION_RULE
    text = str(refused)
    assert RETENTION_RULE in text
    for said in (str(bound + 1), str(bound), "input_value"):
        assert said not in text


async def _security_rows(*event_types: str) -> list[str]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(SecurityEvent.event_type)
            .where(SecurityEvent.event_type.in_(event_types))
            .order_by(SecurityEvent.occurred_at)
        )
        return list(rows)


async def test_the_bound_is_where_the_retention_pass_stops_running():
    """On today's clock: the calendar's bound is a pass that runs against the database
    and writes its row, and past it the setting and the pass both refuse. Two days past,
    so a day that turns during the test moves the bound one and no further."""
    bound = (datetime.now(UTC) - datetime(1, 1, 1, tzinfo=UTC)).days
    days = Settings(_env_file=None, audit_retention_days=bound).audit_retention_days
    assert days == bound
    assert await audit.prune_retained(days) == 0
    assert await _security_rows(audit.AUDIT_PRUNED) == [audit.AUDIT_PRUNED]
    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=None, audit_retention_days=bound + 2)
    assert RETENTION_RULE in str(refused.value)
    with pytest.raises(OverflowError):
        await audit.prune_retained(bound + 2)


@pytest.mark.parametrize("days", ["180", "3650"])
async def test_a_real_retention_period_is_accepted_and_prunes(monkeypatch, days):
    """The control: a period an operator sets is the number written, and its pass prunes
    what is older and keeps what is not."""
    monkeypatch.setenv("AUDIT_RETENTION_DAYS", days)
    configured = Settings(_env_file=None).audit_retention_days
    assert configured == int(days)
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session:
        session.add_all(
            (
                SecurityEvent(
                    event_type="test.old", occurred_at=now - timedelta(days=configured, hours=1)
                ),
                SecurityEvent(
                    event_type="test.kept", occurred_at=now - timedelta(days=configured - 1)
                ),
            )
        )
        await session.commit()
    assert await audit.prune_retained(configured) == 1
    assert await _security_rows("test.old", "test.kept", audit.AUDIT_PRUNED) == [
        "test.kept",
        audit.AUDIT_PRUNED,
    ]


# --- #201: both entry points judge a count of days by one predicate --------------------
#
# `AUDIT_RETENTION_DAYS` and `prune-audit --older-than-days` each held the calendar's
# bound with a copy of its own. Both now ask `config.counts_back_from_now`, and each keeps
# its own sentence (and, until #211, its own grammar). One table of counts, on a pinned
# clock in three states, drives both: each accepts and refuses the same counts. The clock
# is pinned with a local zone whose date is not UTC's, so a predicate that read the local
# wall time (`datetime.now()`) would move the bound a day.

#: `prune-audit`'s sentence for a count out of range, written out.
FLAG_RULE = (
    "argument --older-than-days: must be at least 1, and no more days than the calendar goes back"
)

#: (label, the instant `app.config`'s clock is pinned to, the hours its local zone is
#: ahead of UTC, the most days the calendar goes back from the instant in UTC), the days
#: written out as `date.toordinal() - 1` gives them. At midnight twelve hours west the
#: local date is a day behind (2026-12-12, which goes back 739961), and at the last
#: microsecond fourteen hours east a day ahead (2026-12-14, 739963): a bound counted on
#: the local date is a day off in each, one way and the other.
ONE_RULE_CLOCKS = [
    ("midnight-west", datetime(2026, 12, 13, tzinfo=UTC), -12, 739962),
    ("last-microsecond-east", datetime(2026, 12, 13, 23, 59, 59, 999999, tzinfo=UTC), 14, 739962),
    ("a-year-on", datetime(2027, 12, 13, tzinfo=UTC), 10, 740327),
]


def _one_rule_counts(bound: int) -> list[tuple[str, int, bool]]:
    """(row, a count, whether both entry points accept it), on a clock whose bound is
    `bound`: the floor, ordinary periods, the bound and either side of it, and the two
    overflows (`datetime`'s, then `timedelta`'s at its most days and past a C int). A
    negative count was a row until #211: its sign is no ASCII digit, so neither entry point
    reads it as a count, and `SPELLINGS` below drives it."""
    return [
        ("zero", 0, False),
        ("one", 1, True),
        ("the-default", 180, True),
        ("ten-years", 3650, True),
        ("a-day-short", bound - 1, True),
        ("the-bound", bound, True),
        ("a-day-past", bound + 1, False),
        ("timedeltas-most-days", 999999999, False),
        ("past-timedelta", 1000000000, False),
        ("past-a-c-int", 10**20, False),
    ]


class _NoClock:
    """A clock that must not be read: `prune-audit`'s count is judged on `app.config`'s
    clock, through the predicate, and never on one of `recovery`'s own."""

    @classmethod
    def now(cls, tz=None):
        raise AssertionError("the count was judged on another clock than app.config's")


def _pin_with_a_local_zone(monkeypatch, module, instant: datetime, hours_ahead: int) -> None:
    """`module`'s clock reads `instant`: in UTC, or in any zone asked for, and asked for
    none, as the local wall time of a zone `hours_ahead` of UTC, with no zone."""
    local = timezone(timedelta(hours=hours_ahead))

    class Pinned(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return instant.astimezone(local).replace(tzinfo=None)
            return instant.astimezone(tz)

    monkeypatch.setattr(module, "datetime", Pinned, raising=False)


def _the_setting_accepts(monkeypatch, count: int) -> bool:
    """Whether `Settings` accepts `count` as AUDIT_RETENTION_DAYS; a refusal is the rule's
    own, in its sentence."""
    with monkeypatch.context() as patch:
        patch.setenv("AUDIT_RETENTION_DAYS", str(count))
        try:
            configured = Settings(_env_file=None).audit_retention_days
        except ValidationError as refused:
            (error,) = refused.errors(include_input=False)
            assert (error["type"], error["loc"]) == ("value_error", ("audit_retention_days",))
            assert str(error["ctx"]["error"]) == RETENTION_RULE
            return False
    assert configured == count
    return True


def _the_flag_accepts(count: int) -> bool:
    """Whether `prune-audit --older-than-days` accepts `count`, parsed as the command
    parses it; a refusal is the parser's, exit 2, in the flag's sentence."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            parsed = recovery.build_parser().parse_args(
                ["prune-audit", f"--older-than-days={count}"]
            )
        except SystemExit as stopped:
            assert stopped.code == 2
            assert err.getvalue().endswith(f" prune-audit: error: {FLAG_RULE}\n"), err.getvalue()
            return False
    assert (parsed.older_than_days, err.getvalue()) == (count, "")
    return True


@pytest.mark.parametrize(
    ("instant", "hours_ahead", "count", "accepted"),
    [
        pytest.param(instant, hours, count, accepted, id=f"{label}-{row}")
        for label, instant, hours, bound in ONE_RULE_CLOCKS
        for row, count, accepted in _one_rule_counts(bound)
    ],
)
def test_both_entry_points_accept_and_refuse_the_same_counts(
    monkeypatch, instant, hours_ahead, count, accepted
):
    """The setting and the flag, on one pinned clock, each accept the counts the table
    accepts and refuse the rest, each in its own sentence."""
    _pin_with_a_local_zone(monkeypatch, config, instant, hours_ahead)
    monkeypatch.setattr(recovery, "datetime", _NoClock)
    assert (_the_setting_accepts(monkeypatch, count), _the_flag_accepts(count)) == (
        accepted,
        accepted,
    )


#: The limit the comment above `_RETENTION_REFUSAL` states: accepted with the clock a
#: year on, at that day's bound, then the clock moved back a year.
AT_THE_START, MOVED_BACK, BOUND_AT_THE_START = (
    datetime(2027, 12, 13, tzinfo=UTC),
    datetime(2026, 12, 13, tzinfo=UTC),
    740327,
)


async def test_a_clock_moved_back_fails_the_pass_and_writes_nothing_of_the_count(
    monkeypatch, caplog
):
    """The check assumes a clock that does not go back. A count accepted at the start, at
    the calendar's edge, with the clock then moved back a year: the retention pass fails,
    deletes nothing, writes no row and logs a record that names no count. With the clock
    on again, the next pass prunes."""
    _pin_with_a_local_zone(monkeypatch, config, AT_THE_START, 0)
    days = Settings(_env_file=None, audit_retention_days=BOUND_AT_THE_START).audit_retention_days
    assert days == BOUND_AT_THE_START
    async with get_sessionmaker()() as session:
        session.add(SecurityEvent(event_type="test.kept", occurred_at=MOVED_BACK))
        await session.commit()

    _pin_with_a_local_zone(monkeypatch, audit, MOVED_BACK, 0)
    # The suite's migrations run alembic's `fileConfig`, which disables every logger that
    # existed then; the process uvicorn runs never calls it.
    monkeypatch.setattr(audit.log, "disabled", False)
    caplog.set_level(logging.INFO, logger="serialbox.audit")
    task = asyncio.create_task(audit.retention_loop(days, interval=3600))
    for _ in range(500):
        if any(record.name == "serialbox.audit" for record in caplog.records):
            break
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (record,) = (record for record in caplog.records if record.name == "serialbox.audit")
    assert (record.levelno, record.getMessage()) == (
        logging.ERROR,
        "audit retention pass failed; next in 3600s",
    )
    # The exception is kept as its frames and type, never its message (rule 20).
    assert caplog.text.rstrip().endswith("\nbuiltins.OverflowError: <omitted>"), caplog.text
    assert str(days) not in caplog.text
    assert await _security_rows("test.kept", audit.AUDIT_PRUNED) == ["test.kept"]

    _pin_with_a_local_zone(monkeypatch, audit, AT_THE_START, 0)
    assert await audit.prune_retained(days) == 0
    assert await _security_rows("test.kept", audit.AUDIT_PRUNED) == [
        "test.kept",
        audit.AUDIT_PRUNED,
    ]


# --- #212: both prune cutoffs count back on the UTC clock ------------------------------
#
# #201 pinned the predicate's clock with a local zone whose date is not UTC's. The two
# cutoffs a count then reaches, `prune_retained` (the retention pass) and `_prune_audit`
# (`prune-audit`), read their own modules' clocks, and #153's and #154's pins return one
# instant whatever zone is asked for, so a naive read in either passed every test. Here
# each cutoff's clock is pinned with a local zone whose date is a day behind UTC's, and
# one a day ahead, and rows either side of the UTC cutoff say which instant the prune
# counted back from. A naive read (`datetime.now()`) is the local wall time with no zone,
# which asyncpg encodes as a time in the process's own zone (`astimezone`): the rows then
# move by the pinned zone's offset less the host's, and the prune's own row records a
# cutoff with no offset, on any host. `test_sign_in_changes.py` reads these clocks too.

#: (label, the instant a cutoff's clock is pinned to, the hours its local zone is ahead of
#: UTC): the two clocks of `ONE_RULE_CLOCKS` whose local date is not UTC's, written out. At
#: midnight twelve hours west the local date is 2026-12-12, and at the last microsecond
#: fourteen hours east it is 2026-12-14. No host is in both zones, so at least one of the
#: two moves the rows of a naive read wherever the suite runs.
LOCAL_DATE_CLOCKS = [
    ("midnight-west", datetime(2026, 12, 13, tzinfo=UTC), -12),
    ("last-microsecond-east", datetime(2026, 12, 13, 23, 59, 59, 999999, tzinfo=UTC), 14),
]
#: The rows a cutoff is held against: a microsecond before it, at it, a microsecond after.
BEFORE_CUTOFF, AT_THE_CUTOFF, AFTER_CUTOFF = "test.before", "test.at_cutoff", "test.after"


def _local_date_clocks():
    return pytest.mark.parametrize(
        ("instant", "hours_ahead"),
        [pytest.param(instant, hours, id=label) for label, instant, hours in LOCAL_DATE_CLOCKS],
    )


def _pin_a_local_date(monkeypatch, modules, instant: datetime, hours_ahead: int) -> None:
    """Each of `modules`' clocks pinned as `_pin_with_a_local_zone` pins one, and the
    premise checked: the local date each reads is not the instant's in UTC."""
    for module in modules:
        _pin_with_a_local_zone(monkeypatch, module, instant, hours_ahead)
        assert module.datetime.now().date() != module.datetime.now(UTC).date()


async def _prune_details() -> list[str | None]:
    async with get_sessionmaker()() as session:
        rows = await session.scalars(
            select(SecurityEvent.detail).where(SecurityEvent.event_type == audit.AUDIT_PRUNED)
        )
        return list(rows)


@_local_date_clocks()
@pytest.mark.parametrize("written", ["1", "180"])
async def test_the_retention_pass_counts_back_on_the_utc_clock(
    monkeypatch, written, instant, hours_ahead
):
    """The count the setting accepts, on a clock whose local date is a day behind UTC's or
    a day ahead: the pass deletes the row before the cutoff that many days back from the
    instant in UTC, keeps the row at it and the one after, and its own row records that
    cutoff, in UTC."""
    _pin_a_local_date(monkeypatch, (config, audit), instant, hours_ahead)
    monkeypatch.setenv("AUDIT_RETENTION_DAYS", written)
    days = Settings(_env_file=None).audit_retention_days
    assert days == int(written)
    cutoff = instant - timedelta(days=days)
    one = timedelta(microseconds=1)
    seeded = [(BEFORE_CUTOFF, cutoff - one), (AT_THE_CUTOFF, cutoff), (AFTER_CUTOFF, cutoff + one)]
    async with get_sessionmaker()() as session:
        session.add_all(SecurityEvent(event_type=kind, occurred_at=at) for kind, at in seeded)
        await session.commit()
    assert await audit.prune_retained(days) == 1
    assert await _security_rows(BEFORE_CUTOFF, AT_THE_CUTOFF, AFTER_CUTOFF) == [
        AT_THE_CUTOFF,
        AFTER_CUTOFF,
    ]
    assert await _prune_details() == [f"deleted=1 before={cutoff.isoformat()}"]


# --- #211: a count of days is ASCII digits, in the setting and the command alike ---------
#
# Each entry point read a count in a grammar of its own: pydantic's integer parsing for
# `AUDIT_RETENTION_DAYS` (which reads `30.0` and refuses other scripts' digits) and
# `int()` for `prune-audit --older-than-days` (which reads other scripts' digits and
# refuses `30.0`), and both read a sign, an underscore and Unicode's whitespace. Both now
# read the one grammar `config.days_written` holds: ASCII digits, leading zeros counted as
# written, between optional ASCII whitespace. One table of spellings drives both; each
# reads the same count or refuses in its own sentence, and quotes nothing of the text.

#: The setting's sentence for a text that is no count, written out.
SPELLING_RULE = "AUDIT_RETENTION_DAYS must be a whole number of days in the digits 0 to 9"
#: The flag's, `#119`'s, written out.
FLAG_SPELLING = "argument --older-than-days: not a whole number of days"
#: What a row expects of both: a count, or a refusal of its spelling or of its range.
SPELLING, RANGE = "spelling", "range"
#: ASCII's six whitespace characters, written out: what the grammar trims, and no more.
ASCII_SIX = " \t\n\x0b\x0c\r"

#: (row, the text, what both entry points make of it). The `.env` reader and Compose
#: trim an unquoted value before either reads it (measured: python-dotenv and `docker
#: compose config` alike), so whitespace around the digits reaches the setting quoted, or
#: from the process's environment, and the flag quoted on the shell's command line.
SPELLINGS = [
    ("digits", "30", 30),
    ("one", "1", 1),
    ("leading-zeros", "0030", 30),
    ("zeros-past-int-digits", "0" * 5000 + "30", 30),
    ("ascii-space-around", " 30\t", 30),
    ("each-ascii-space-around", ASCII_SIX + "30" + ASCII_SIX[::-1], 30),
    ("a-trailing-newline", "30\n", 30),
    ("plus", "+30", SPELLING),
    ("minus", "-30", SPELLING),
    ("minus-zero", "-0", SPELLING),
    ("underscore", "3_0", SPELLING),
    ("fullwidth", "３０", SPELLING),
    ("arabic-indic", "٣٠", SPELLING),
    ("devanagari", "३०", SPELLING),
    ("mixed-scripts", "3０", SPELLING),
    ("point-zero", "30.0", SPELLING),
    ("one-point-zero", "1.0", SPELLING),
    ("fraction", "30.5", SPELLING),
    ("exponent", "3e1", SPELLING),
    ("hex", "0x1e", SPELLING),
    ("boolean", "true", SPELLING),
    ("a-word", WORD, SPELLING),
    ("a-unit", "30 days", SPELLING),
    ("inner-space", "3 0", SPELLING),
    ("empty", "", SPELLING),
    ("a-space-alone", " ", SPELLING),
    ("each-ascii-space-alone", ASCII_SIX, SPELLING),
    ("no-break-space-before", " 30", SPELLING),
    ("no-break-space-after", "30 ", SPELLING),
    ("em-space", " 30", SPELLING),
    ("ideographic-space", "　30", SPELLING),
    ("next-line", "\x8530", SPELLING),
    ("file-separator", "\x1c30", SPELLING),
    ("zero", "0", RANGE),
    ("zeros", "000", RANGE),
    ("past-the-calendar", "800000", RANGE),
    ("past-timedelta", "1500000000", RANGE),
    ("past-int-digits", "9" * 4301, RANGE),
]


def _quoted(text: str, said: str) -> bool:
    """Whether `said` holds anything of `text` long enough to be told from a word of the
    sentence's own: the text, and the text trimmed, of two characters or more."""
    return any(len(t) > 1 and t in said for t in (text, text.strip(ASCII_SIX), text.strip()))


def _the_setting_reads(monkeypatch, text: str):
    """What `Settings` makes of `text` as AUDIT_RETENTION_DAYS: the count, or the sentence
    that refused it with its type and the field it names, after checking the refusal
    quotes nothing of the text."""
    with monkeypatch.context() as patch:
        patch.setenv("AUDIT_RETENTION_DAYS", text)
        try:
            return Settings(_env_file=None).audit_retention_days
        except ValidationError as refused:
            said = FOOTER.sub("", str(refused))
            assert not _quoted(text, said), said
            assert "input_value" not in said
            (error,) = refused.errors(include_input=False)
            return (error["type"], error["loc"], str(error.get("ctx", {}).get("error")))


def _the_flag_reads(text: str):
    """What `prune-audit --older-than-days=<text>` makes of it, parsed as the command
    parses it: the count, or the exit status and the sentence after the parser's prefix,
    after checking that standard error quotes nothing of the text."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            parsed = recovery.build_parser().parse_args(
                ["prune-audit", f"--older-than-days={text}"]
            )
        except SystemExit as stopped:
            said = err.getvalue()
            assert not _quoted(text, said), said
            return (stopped.code, said.rpartition(" prune-audit: error: ")[2])
    assert err.getvalue() == ""
    return parsed.older_than_days


def _expected(outcome):
    """The setting's and the flag's answer to a row, each in its own sentence."""
    if outcome == SPELLING:
        return (
            ("value_error", ("audit_retention_days",), SPELLING_RULE),
            (2, FLAG_SPELLING + "\n"),
        )
    if outcome == RANGE:
        return (("value_error", ("audit_retention_days",), RETENTION_RULE), (2, FLAG_RULE + "\n"))
    return (outcome, outcome)


@pytest.mark.parametrize(("text", "outcome"), [pytest.param(t, o, id=r) for r, t, o in SPELLINGS])
def test_both_entry_points_read_a_count_in_one_grammar(monkeypatch, text, outcome):
    """The setting and the flag each read the count the table reads, or refuse it, a
    spelling in each one's spelling sentence and a count out of range in each one's range
    sentence, by the setting's validator and the parser's `type=` conversion."""
    assert (_the_setting_reads(monkeypatch, text), _the_flag_reads(text)) == _expected(outcome)


@pytest.mark.parametrize(
    ("value", "outcome"),
    [
        pytest.param(30, 30, id="an-int"),
        pytest.param(0, RANGE, id="an-int-zero"),
        pytest.param(True, SPELLING, id="a-bool"),
        pytest.param(30.0, SPELLING, id="a-float"),
        pytest.param(b"30", SPELLING, id="bytes"),
    ],
)
def test_a_count_handed_over_as_a_number_is_judged_by_the_range(value, outcome):
    """A count `Settings` is handed as a number, not text, is no spelling: an int is judged
    by the range rule alone, and anything else, a bool among them, is no count."""
    try:
        read = Settings(_env_file=None, audit_retention_days=value).audit_retention_days
    except ValidationError as refused:
        (error,) = refused.errors(include_input=False)
        read = (error["type"], error["loc"], str(error["ctx"]["error"]))
    assert read == _expected(outcome)[0]


# --- #221: WEB_PORT and POSTGRES_PORT trim ASCII's six --------------------------------
# Both validators trimmed with `str.strip()`, whose set also holds the no-break space,
# Unicode's spaces, NEL and the `\x1c`–`\x1f` separators, so a no-break space beside a
# port was read where the same character beside a count of days or inside a list entry
# is refused. Both now trim `config._ASCII_SPACE`, the set #211's grammar trims, and
# hand the rest to `is_port` (#127), which refuses it in the setting's own sentence.
# Blank and absent keep their meaning: WEB_PORT blank is Compose's default, POSTGRES_PORT
# blank is refused, and absent is each field's default.

#: Each setting's one refusal, written out.
WEB_PORT_RULE = "WEB_PORT is a port number from 1 to 65535 in at most five digits"
POSTGRES_PORT_RULE = "POSTGRES_PORT is a port number from 1 to 65535 in at most five digits"
#: What a row expects of a setting: the port, or the setting's refusal.
REFUSED = "refused"
#: The characters `str.strip()` takes and ASCII's six do not, by name.
UNICODE_SPACES = [
    ("no-break-space", " "),
    ("ideographic-space", "　"),
    ("em-space", " "),
    ("next-line", "\x85"),
    ("file-separator", "\x1c"),
    ("unit-separator", "\x1f"),
    ("line-separator", " "),
]
#: ASCII's six, by name, in the order `ASCII_SIX` writes them.
ASCII_NAMES = ["space", "tab", "newline", "vertical-tab", "form-feed", "carriage-return"]

#: (row, the text, what WEB_PORT makes of it, what POSTGRES_PORT makes of it).
PORT_SPELLINGS = [
    ("digits", "8080", 8080, 8080),
    ("ascii-space-around", " 8080\t", 8080, 8080),
    ("each-ascii-space-around", ASCII_SIX + "8080" + ASCII_SIX[::-1], 8080, 8080),
    *(
        row
        for name, c in zip(ASCII_NAMES, ASCII_SIX, strict=True)
        for row in (
            (f"{name}-before", c + "8080", 8080, 8080),
            (f"{name}-after", "8080" + c, 8080, 8080),
        )
    ),
    *(
        row
        for name, c in UNICODE_SPACES
        for row in (
            (f"{name}-before", c + "8080", REFUSED, REFUSED),
            (f"{name}-after", "8080" + c, REFUSED, REFUSED),
            # Unicode space alone is no blank: Compose reads it, quoted or from the
            # environment, as a port it refuses.
            (f"{name}-alone", c, REFUSED, REFUSED),
        )
    ),
    ("ascii-then-no-break-space", "  8080 ", REFUSED, REFUSED),
    ("no-break-space-inside-ascii", "\t8080 \n", REFUSED, REFUSED),
    ("inner-space", "80 80", REFUSED, REFUSED),
    # Blank: WEB_PORT's is Compose's default (#75), POSTGRES_PORT's is refused (#127).
    ("empty", "", 8080, REFUSED),
    ("a-space-alone", " ", 8080, REFUSED),
    ("each-ascii-space-alone", ASCII_SIX, 8080, REFUSED),
]

#: Each setting's variable, its field and its sentence.
PORT_SETTINGS = {
    "web_port": ("WEB_PORT", WEB_PORT_RULE),
    "postgres_port": ("POSTGRES_PORT", POSTGRES_PORT_RULE),
}


def _the_port_reads(monkeypatch, field: str, text: str):
    """What `Settings` makes of `text` in the environment as the setting `field` names:
    the port, or the refusal's type, field and sentence, after checking it quotes nothing
    of the text and no input."""
    variable, _ = PORT_SETTINGS[field]
    with monkeypatch.context() as patch:
        patch.setenv(variable, text)
        try:
            return getattr(Settings(_env_file=None), field)
        except ValidationError as refused:
            said = FOOTER.sub("", str(refused))
            assert not _quoted(text, said), said
            assert "input_value" not in said
            (error,) = refused.errors(include_input=False)
            return (error["type"], error["loc"], str(error.get("ctx", {}).get("error")))


def _port_expected(field: str, outcome):
    if outcome == REFUSED:
        return ("value_error", (field,), PORT_SETTINGS[field][1])
    return outcome


@pytest.mark.parametrize("field", list(PORT_SETTINGS))
@pytest.mark.parametrize(
    ("text", "web", "postgres"), [pytest.param(t, w, p, id=r) for r, t, w, p in PORT_SPELLINGS]
)
def test_a_port_setting_trims_ascii_whitespace_alone(monkeypatch, field, text, web, postgres):
    """Each port setting reads the port between ASCII's whitespace, and refuses any other
    space beside it, or alone, in its own sentence by its own validator."""
    outcome = web if field == "web_port" else postgres
    assert _the_port_reads(monkeypatch, field, text) == _port_expected(field, outcome)


@pytest.mark.parametrize(("field", "default"), [("web_port", 8080), ("postgres_port", 5432)])
def test_an_absent_port_setting_is_its_default(monkeypatch, field, default):
    variable, _ = PORT_SETTINGS[field]
    monkeypatch.delenv(variable, raising=False)
    monkeypatch.delenv(variable.lower(), raising=False)
    assert getattr(Settings(_env_file=None), field) == default


#: (row, the `.env` line's value as written, what WEB_PORT makes of it, POSTGRES_PORT).
#: The `.env` reader trims an unquoted value of `str.strip()`'s set before the validator
#: sees it, as Compose's own reader trims Go's (measured: python-dotenv and `docker
#: compose config`), so a Unicode space reaches either validator only quoted, where
#: Compose refuses it as a port.
ENV_FILE_LINES = [
    ("unquoted-no-break-space-before", " 8080", 8080, 8080),
    ("unquoted-no-break-space-alone", " ", 8080, REFUSED),
    ("quoted-no-break-space-before", '" 8080"', REFUSED, REFUSED),
    ("quoted-ideographic-space-after", '"8080　"', REFUSED, REFUSED),
    ("quoted-no-break-space-alone", '" "', REFUSED, REFUSED),
    ("quoted-ascii-space-around", '" 8080\t"', 8080, 8080),
]


@pytest.mark.parametrize("field", list(PORT_SETTINGS))
@pytest.mark.parametrize(
    ("line", "web", "postgres"), [pytest.param(v, w, p, id=r) for r, v, w, p in ENV_FILE_LINES]
)
def test_a_port_setting_in_dot_env_is_read_as_the_validator_sees_it(
    monkeypatch, tmp_path, field, line, web, postgres
):
    """A port setting in `.env`: unquoted, the reader's own trim leaves the validator the
    port or a blank; quoted, the validator sees the text whole and trims ASCII's six."""
    variable, _ = PORT_SETTINGS[field]
    monkeypatch.delenv(variable, raising=False)
    monkeypatch.delenv(variable.lower(), raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"{variable}={line}\n", encoding="utf-8")
    try:
        read = getattr(Settings(_env_file=env_file), field)
    except ValidationError as refused:
        assert "input_value" not in FOOTER.sub("", str(refused))
        (error,) = refused.errors(include_input=False)
        read = (error["type"], error["loc"], str(error.get("ctx", {}).get("error")))
    outcome = web if field == "web_port" else postgres
    assert read == _port_expected(field, outcome)


# --- #227: five more settings trim ASCII's six ----------------------------------------
# AUTH_MODE, OIDC_ISSUER and MCP_OAUTH_SIGNING_KEY trimmed with `str.strip()`, and
# `split_csv`, which ALLOWED_ORIGINS and MCP_OAUTH_ALLOWED_REDIRECT_URIS are judged and
# read through, trimmed each entry with it. A no-break space beside a mode, an issuer, a
# key or an entry was read as the text without it, where the same character beside a port
# (#221) or a count of days (#211) is refused. Each now trims `config._ASCII_SPACE` and
# refuses any other space at an edge in its own sentence, a list by the entry's position.
# #221's 42 spellings are driven through each, with its port replaced by a value the
# setting reads, in two states of each: the two modes; an issuer with no path and one with
# a path; a key in either case; and a list's entry alone and after an entry it reads.

#: Each sentence, written out: `{n}` is the entry's position.
MODE_RULE = "AUTH_MODE must be one of local, oidc"
ISSUER_RULE = "OIDC_ISSUER must be an absolute http:// or https:// URL"
KEY_RULE = (
    "MCP_OAUTH_SIGNING_KEY must be 32 random bytes as 64 hex characters (`openssl rand -hex 32`)"
)
ORIGIN_RULE = "ALLOWED_ORIGINS entry {n} is not an origin — scheme://host[:port]"
PATTERN_RULE = "MCP_OAUTH_ALLOWED_REDIRECT_URIS entry {n} is not an http(s) URI pattern"

#: The settings OIDC mode needs beside AUTH_MODE, for the `oidc` state.
OIDC_AROUND = {
    "OIDC_ISSUER": "https://id.example.com",
    "OIDC_CLIENT_ID": "serialbox",
    "OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "MCP_OAUTH_SIGNING_KEY": SIGNING_KEY,
    "PUBLIC_BASE_URL": "https://serialbox.example.com",
}

#: A list entry the second-entry state puts first, which each list reads.
FIRST_ORIGIN = "https://first.example"
FIRST_PATTERN = "http://localhost:*"

#: (state, the setting's variable, the text before the spelled value, the value the
#: spellings are written around, what the setting reads it as, the settings around it,
#: its sentence). A list reads as the entries its readers use (`_read_as`).
TRIM_STATES = [
    ("mode-local", "AUTH_MODE", "", "local", "local", {}, MODE_RULE),
    ("mode-oidc", "AUTH_MODE", "", "oidc", "oidc", OIDC_AROUND, MODE_RULE),
    ("issuer", "OIDC_ISSUER", "", "https://id.example.com", None, {}, ISSUER_RULE),
    ("issuer-path", "OIDC_ISSUER", "", "https://id.example.com/realms/x", None, {}, ISSUER_RULE),
    ("key", "MCP_OAUTH_SIGNING_KEY", "", SIGNING_KEY, SIGNING_KEY, {}, KEY_RULE),
    ("key-upper", "MCP_OAUTH_SIGNING_KEY", "", SIGNING_KEY.upper(), SIGNING_KEY, {}, KEY_RULE),
    ("origin", "ALLOWED_ORIGINS", "", "https://alias.example.com", None, {}, ORIGIN_RULE),
    (
        "origin-second",
        "ALLOWED_ORIGINS",
        FIRST_ORIGIN + ",",
        "https://alias.example.com",
        None,
        {},
        ORIGIN_RULE,
    ),
    (
        "pattern",
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
        "",
        "https://cb.example/*",
        None,
        {},
        PATTERN_RULE,
    ),
    (
        "pattern-second",
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
        FIRST_PATTERN + ",",
        "https://cb.example/*",
        None,
        {},
        PATTERN_RULE,
    ),
]

#: Each variable's field.
TRIM_FIELDS = {
    "AUTH_MODE": "auth_mode",
    "OIDC_ISSUER": "oidc_issuer",
    "MCP_OAUTH_SIGNING_KEY": "mcp_oauth_signing_key",
    "ALLOWED_ORIGINS": "allowed_origins",
    "MCP_OAUTH_ALLOWED_REDIRECT_URIS": "mcp_oauth_allowed_redirect_uris",
}
#: What the setting reads when the spelled value is blank: AUTH_MODE refuses it, the issuer
#: and the key are unset, and a list has no entry but the first.
BLANK = "blank"
#: #221's rows that write the port, by name: every other row is a blank.
_WRITES_THE_PORT = {row for row, text, _, _ in PORT_SPELLINGS if "8080" in text}


def _spelled(row: str, text: str, value: str) -> str:
    """#221's spelling `row` written around `value` in place of its port: the port
    replaced, an inner space put after the value's second character as `80 80` puts it
    after the port's, and a blank left as it is."""
    if row == "inner-space":
        return value[:2] + " " + value[2:]
    return text.replace("8080", value)


#: (row, state, the text, what the setting makes of it: the value it reads, BLANK, or
#: REFUSED). #221's table, with its outcome for WEB_PORT: a row it reads as 8080 is read
#: here, and a row it refuses is refused. Its blanks (empty, ASCII's whitespace alone) are
#: BLANK, and a Unicode space alone is refused, as #221 refuses it.
TRIM_SPELLINGS = [
    (
        row,
        state,
        _spelled(row, text, value),
        REFUSED if web == REFUSED else (value if row in _WRITES_THE_PORT else BLANK),
    )
    for row, text, web, _ in PORT_SPELLINGS
    for state, _, _, value, _, _, _ in TRIM_STATES
]
_TRIM_STATE = {row[0]: row for row in TRIM_STATES}


def _read_as(settings: Settings, variable: str):
    """What a setting holds as its readers use it: a list as the entries the ingress
    (ALLOWED_ORIGINS, handed to FastMCP too) or the MCP OAuth proxy (the patterns) is
    built from, and any other as its field."""
    if variable == "ALLOWED_ORIGINS":
        return list(IngressPolicy.from_settings(settings).allowed_origins)
    if variable == "MCP_OAUTH_ALLOWED_REDIRECT_URIS":
        return settings.mcp_oauth_allowed_redirect_uri_patterns or []
    return getattr(settings, TRIM_FIELDS[variable])


def _the_setting_trims(monkeypatch, variable: str, text: str, around: dict[str, str]):
    """What `Settings` makes of `text` in the environment as `variable`, with `around`
    set beside it: what its readers use, or the refusal's type, field and sentence, after
    checking that the refusal is that one error, and that what it says beside its own
    sentence quotes nothing of the text and no input."""
    with monkeypatch.context() as patch:
        for key in TRIM_FIELDS:
            patch.delenv(key, raising=False)
        for key, value in {**around, variable: text}.items():
            patch.setenv(key, value)
        try:
            return _read_as(Settings(_env_file=None), variable)
        except ValidationError as refused:
            (error,) = refused.errors(include_input=False)
            sentence = str(error.get("ctx", {}).get("error"))
            said = FOOTER.sub("", str(refused)).replace(sentence, "")
            assert not _quoted(text, said), said
            assert "input_value" not in said
            return (error["type"], error["loc"], sentence)


def _trim_expected(state: str, outcome):
    """A row's outcome in `state` as `_the_setting_trims` reports it."""
    _, variable, before, _, reads, _, rule = _TRIM_STATE[state]
    field = TRIM_FIELDS[variable]
    first = before.rstrip(",")
    if outcome == REFUSED or (outcome == BLANK and variable == "AUTH_MODE"):
        return ("value_error", (field,), rule.format(n=2 if before else 1))
    if variable in ("ALLOWED_ORIGINS", "MCP_OAUTH_ALLOWED_REDIRECT_URIS"):
        entries = [first] if first else []
        return entries if outcome == BLANK else [*entries, outcome]
    if outcome == BLANK:
        return ""
    return reads or outcome


@pytest.mark.parametrize(
    ("state", "text", "outcome"),
    [pytest.param(st, t, o, id=f"{r}-{st}") for r, st, t, o in TRIM_SPELLINGS],
)
def test_five_settings_trim_ascii_whitespace_alone(monkeypatch, state, text, outcome):
    """Each of the five reads its value between ASCII's whitespace, and refuses any other
    space beside it, or alone, in its own sentence by its own validator: a list entry by
    its position, after an entry it reads as well as alone."""
    _, variable, before, _, _, around, _ = _TRIM_STATE[state]
    read = _the_setting_trims(monkeypatch, variable, before + text, around)
    assert read == _trim_expected(state, outcome)


@pytest.mark.parametrize("variable", list(TRIM_FIELDS))
def test_an_absent_trimmed_setting_is_its_default(monkeypatch, variable):
    for key in TRIM_FIELDS:
        monkeypatch.delenv(key, raising=False)
    defaults = {"AUTH_MODE": "local", "ALLOWED_ORIGINS": [], "MCP_OAUTH_ALLOWED_REDIRECT_URIS": []}
    assert _read_as(Settings(_env_file=None), variable) == defaults.get(variable, "")


#: A callback under each accepted pattern, as a client registers it to be matched.
CALLBACK_SENT = {
    "http://localhost:*": "http://localhost:3000/cb",
    "https://cb.example/*": "https://cb.example/cb",
}


@pytest.mark.parametrize(
    ("state", "text"),
    [
        pytest.param(st, t, id=f"{r}-{st}")
        for r, st, t, o in TRIM_SPELLINGS
        if st.startswith(("origin", "pattern")) and o not in (REFUSED, BLANK)
    ],
)
def test_an_accepted_list_entry_is_what_is_matched(monkeypatch, state, text):
    """Every entry an accepted ALLOWED_ORIGINS or MCP_OAUTH_ALLOWED_REDIRECT_URIS holds is
    the text the validator judged, trimmed of ASCII's whitespace and nothing else, and it
    admits what it names: the browser's origin by the ingress's guard, a callback by
    FastMCP's own matcher."""
    from fastmcp.server.auth.redirect_validation import matches_allowed_pattern

    _, variable, before, value, _, around, _ = _TRIM_STATE[state]
    with monkeypatch.context() as patch:
        for key in TRIM_FIELDS:
            patch.delenv(key, raising=False)
        patch.setenv(variable, before + text)
        settings = Settings(_env_file=None)
    judged = config.split_csv(getattr(settings, TRIM_FIELDS[variable]))
    assert judged == [*([before.rstrip(",")] if before else []), value]
    assert _read_as(settings, variable) == judged
    for entry in judged:
        if variable == "ALLOWED_ORIGINS":
            policy = IngressPolicy.from_settings(settings)
            assert policy.origin_allowed(entry, "http", "serialbox.invalid")
        else:
            assert matches_allowed_pattern(CALLBACK_SENT[entry], entry)


#: (row, the variable, the `.env` line's value as written, what the setting makes of it:
#: the value it reads, or the entry its refusal names). The `.env` reader trims an unquoted
#: value of `str.strip()`'s set before the validator sees it, as Compose's own reader
#: trims Go's (measured: python-dotenv and `docker compose config`), so a Unicode space
#: reaches a validator at the value's edges only quoted; inside a list it reaches the
#: validator unquoted too, beside the entry it pads.
TRIM_ENV_LINES = [
    *(
        row
        for variable, value, reads in (
            ("AUTH_MODE", "local", "local"),
            ("OIDC_ISSUER", "https://id.example.com", "https://id.example.com"),
            ("MCP_OAUTH_SIGNING_KEY", SIGNING_KEY, SIGNING_KEY),
            ("ALLOWED_ORIGINS", "https://alias.example.com", ["https://alias.example.com"]),
            ("MCP_OAUTH_ALLOWED_REDIRECT_URIS", "https://cb.example/*", ["https://cb.example/*"]),
        )
        for row in (
            ("unquoted-no-break-space-before", variable, "\u00a0" + value, reads),
            ("quoted-no-break-space-before", variable, f'"\u00a0{value}"', 1),
            ("quoted-ideographic-space-after", variable, f'"{value}\u3000"', 1),
            ("quoted-ascii-space-around", variable, f'" {value}\t"', reads),
        )
    ),
    (
        "unquoted-no-break-space-in-the-list",
        "ALLOWED_ORIGINS",
        FIRST_ORIGIN + ",\u00a0https://alias.example.com",
        2,
    ),
    (
        "unquoted-no-break-space-in-the-list",
        "MCP_OAUTH_ALLOWED_REDIRECT_URIS",
        # Inside the line, where the reader's trim of its ends does not reach.
        FIRST_PATTERN + ",https://cb.example/*\u00a0,https://third.example/*",
        2,
    ),
]
_TRIM_RULES = {
    "AUTH_MODE": MODE_RULE,
    "OIDC_ISSUER": ISSUER_RULE,
    "MCP_OAUTH_SIGNING_KEY": KEY_RULE,
    "ALLOWED_ORIGINS": ORIGIN_RULE,
    "MCP_OAUTH_ALLOWED_REDIRECT_URIS": PATTERN_RULE,
}


@pytest.mark.parametrize(
    ("variable", "line", "outcome"),
    [pytest.param(v, line, o, id=f"{r}-{v.lower()}") for r, v, line, o in TRIM_ENV_LINES],
)
def test_a_trimmed_setting_in_dot_env_is_read_as_the_validator_sees_it(
    monkeypatch, tmp_path, variable, line, outcome
):
    """One of the five in `.env`: unquoted, the reader's own trim leaves the validator the
    value; quoted, or inside a list, the validator sees the text whole and trims ASCII's
    six."""
    for key in TRIM_FIELDS:
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"{variable}={line}\n", encoding="utf-8")
    try:
        read = _read_as(Settings(_env_file=env_file), variable)
    except ValidationError as refused:
        assert "input_value" not in FOOTER.sub("", str(refused))
        (error,) = refused.errors(include_input=False)
        read = (error["type"], error["loc"], str(error.get("ctx", {}).get("error")))
    if isinstance(outcome, int):
        outcome = ("value_error", (TRIM_FIELDS[variable],), _TRIM_RULES[variable].format(n=outcome))
    assert read == outcome


# --- #129: an unbracketed POSTGRES_HOST and DATABASE_URL's host obey the host grammar --
#
# `#110` held `POSTGRES_HOST`'s brackets to an IPv6 address alone, leaving an unbracketed
# `POSTGRES_HOST` checked only for a colon, and `DATABASE_URL`'s host unchecked by the
# host grammar altogether. Both now share `hostnames.database_host_error`: a DNS name (labels
# up to 63 characters, name up to 253, no wildcard, underscores tolerated for container
# names), an IPv4 address, or an IPv6 address (with an optional `%zone` of up to 63 ASCII
# name characters; bracketed in `DATABASE_URL`), never unspecified (`0.0.0.0`, `::`), and
# never a Unix socket path (which `URL.create` + `make_url` cannot round-trip).

#: Each targeted refusal phrase, written out as a literal.
RULE_EMPTY = "is empty — set a DNS name, an IPv4 address or an IPv6 address"
RULE_BRACKETS = "holds brackets around something other than an IPv6 address"
RULE_TRAILING = "has unexpected text after a bracketed IPv6 address"
RULE_CHARACTER = (
    "holds a character no database host may carry: use only ASCII letters, "
    "digits, dots, hyphens and underscores (no wildcard, path, credentials or whitespace)"
)
RULE_LENGTH = (
    "is longer than a DNS name may be: a label of at most 63 characters, a name of at most 253"
)
RULE_DNS_SHAPE = "is not a valid DNS name: labels may not be empty or start or end with a hyphen"
RULE_UNSPECIFIED = "is an unspecified IP address, which is not accepted as a database host"
RULE_IPV4_DOT = "is an IPv4 address with a trailing dot, which is not accepted as a database host"
RULE_ZONE = (
    "has an invalid IPv6 zone identifier: a zone must be 1 to 63 ASCII letters, "
    "digits, dots, hyphens or underscores"
)


def _pg_rule(phrase: str) -> str:
    return f"POSTGRES_HOST {phrase}. Fix POSTGRES_HOST in .env."


def _url_rule(phrase: str) -> str:
    return f"DATABASE_URL's host {phrase}. Fix DATABASE_URL in .env."


#: (id, host as written, expected bare host from `make_url`, whether DATABASE_URL takes it).
#: Bare IPv6 is accepted in POSTGRES_HOST alone; in DATABASE_URL an IPv6 address must be
#: bracketed (RFC 3986, and SQLAlchemy's `make_url` refuses the unbracketed form).
DB_HOST_ACCEPTED = [
    ("compose-service", "db", "db", True),
    ("underscore-container", "my_db", "my_db", True),
    ("uppercase", "DB", "DB", True),
    ("fqdn", "db.example.com", "db.example.com", True),
    ("fqdn-trailing-dot", "db.example.com.", "db.example.com.", True),
    ("label-63", LABEL63, LABEL63, True),
    ("name-253", NAME253, NAME253, True),
    ("name-253-trailing-dot", NAME253 + ".", NAME253 + ".", True),
    ("ipv4-loopback", "127.0.0.1", "127.0.0.1", True),
    ("ipv4-doc", "192.0.2.10", "192.0.2.10", True),
    ("ipv6-bare-loopback", "::1", "::1", False),
    ("ipv6-bare-doc", "2001:db8::1", "2001:db8::1", False),
    ("ipv6-bare-upper", "2001:DB8::1", "2001:DB8::1", False),
    ("ipv6-bracketed-loopback", "[::1]", "::1", True),
    ("ipv6-bracketed-doc", "[2001:db8::1]", "2001:db8::1", True),
    ("ipv6-bare-zone", "fe80::1%eth0", "fe80::1%eth0", False),
    ("ipv6-bare-zone-numeric", "fe80::1%12", "fe80::1%12", False),
    ("ipv6-bare-zone-25", "fe80::1%25", "fe80::1%25", False),
    ("ipv6-bare-zone-63", "fe80::1%" + "z" * 63, "fe80::1%" + "z" * 63, False),
    ("ipv6-bracketed-zone", "[fe80::1%eth0]", "fe80::1%eth0", True),
    ("ipv6-bracketed-zone-25", "[fe80::1%25eth0]", "fe80::1%25eth0", True),
    ("ipv6-bracketed-zone-numeric", "[fe80::1%12]", "fe80::1%12", True),
    ("ipv6-bracketed-zone-dotted", "[fe80::1%eth0.100]", "fe80::1%eth0.100", True),
    ("ipv6-bracketed-zone-hyphen-under", "[fe80::1%br-0_1]", "fe80::1%br-0_1", True),
]

#: (id, host text, rule phrase it breaks, whether POSTGRES_HOST tests it, whether
#: DATABASE_URL tests it). Items where POSTGRES_HOST hits its own earlier bracket/colon
#: check, or where a literal `/` or `?` is a URL delimiter in DATABASE_URL, are marked
#: False on that side and tested by their dedicated rows below.
DB_HOST_REFUSED = [
    ("5000-chars", "x" * 5000, RULE_LENGTH, True, True),
    ("label-64", "a" * 64, RULE_LENGTH, True, True),
    ("label-64-in-name", f"{'a' * 64}.example.com", RULE_LENGTH, True, True),
    ("name-254", NAME253 + "f", RULE_LENGTH, True, True),
    ("bang", f"d!{WORD}", RULE_CHARACTER, True, True),
    ("inner-space", f"d {WORD}", RULE_CHARACTER, True, True),
    ("leading-space", " db.example", RULE_CHARACTER, True, True),
    ("trailing-space", "db.example ", RULE_CHARACTER, True, True),
    ("unicode-space", "\u00a0db.example", RULE_CHARACTER, True, True),
    ("trailing-newline", "db.example\n", RULE_CHARACTER, True, True),
    ("kelvin-sign", "\u212a.example", RULE_CHARACTER, True, True),
    ("wildcard", "*.example.com", RULE_CHARACTER, True, True),
    ("bare-wildcard", "*", RULE_CHARACTER, True, True),
    ("at-without-colon", f"u@{WORD}.example", RULE_CHARACTER, True, True),
    ("comma", "a.example,b.example", RULE_CHARACTER, True, True),
    ("percent-in-name", f"{WORD}%2Fx", RULE_CHARACTER, True, True),
    ("hash", f"db#{WORD}", RULE_CHARACTER, True, True),
    ("question-mark", f"db?{WORD}", RULE_CHARACTER, True, False),
    ("slash", f"db/{WORD}", RULE_CHARACTER, True, False),
    ("unix-socket-path", "/var/run/postgresql", RULE_CHARACTER, True, False),
    ("empty", "", RULE_EMPTY, True, False),
    ("bare-dot", ".", RULE_DNS_SHAPE, True, True),
    ("leading-dot", ".db.example", RULE_DNS_SHAPE, True, True),
    ("double-trailing-dot", "db.example..", RULE_DNS_SHAPE, True, True),
    ("empty-label", "db..example", RULE_DNS_SHAPE, True, True),
    ("leading-hyphen", "-db.example", RULE_DNS_SHAPE, True, True),
    ("trailing-hyphen", "db-.example", RULE_DNS_SHAPE, True, True),
    ("ipv4-unspecified", "0.0.0.0", RULE_UNSPECIFIED, True, True),
    ("ipv4-unspecified-dot", "0.0.0.0.", RULE_UNSPECIFIED, True, True),
    ("ipv4-trailing-dot", "127.0.0.1.", RULE_IPV4_DOT, True, True),
    ("ipv6-bare-unspecified", "::", RULE_UNSPECIFIED, True, False),
    ("ipv6-bare-unspecified-zone", "::%eth0", RULE_UNSPECIFIED, True, False),
    ("ipv6-bracketed-unspecified", "[::]", RULE_UNSPECIFIED, True, True),
    ("ipv6-bracketed-unspecified-long", "[0:0:0:0:0:0:0:0]", RULE_UNSPECIFIED, True, True),
    ("ipv6-bracketed-unspecified-tail", "[::0.0.0.0]", RULE_UNSPECIFIED, True, True),
    ("ipv6-bracketed-unspecified-mapped", "[::ffff:0.0.0.0]", RULE_UNSPECIFIED, True, True),
    ("ipv6-bracketed-unspecified-zone", "[::%eth0]", RULE_UNSPECIFIED, True, True),
    ("ipv6-bare-zone-space", "fe80::1%eth 0", RULE_ZONE, True, False),
    ("ipv6-bracketed-zone-space", "[fe80::1%eth 0]", RULE_ZONE, True, True),
    ("ipv6-bracketed-zone-bang", f"[fe80::1%eth!{WORD}]", RULE_ZONE, True, True),
    ("ipv6-bracketed-zone-64", "[fe80::1%" + "z" * 64 + "]", RULE_ZONE, True, True),
    ("ipv6-bracketed-zone-newline", "[fe80::1%eth0\n]", RULE_ZONE, True, True),
    # Bracketed non-IPv6 in DATABASE_URL (POSTGRES_HOST refuses these with its own
    # bracket sentence, pinned by `test_postgres_host_brackets_hold_an_ipv6_address_alone`).
    ("url-bracketed-name", "[db]", RULE_BRACKETS, False, True),
    ("url-bracketed-digits", "[999]", RULE_BRACKETS, False, True),
    ("url-bracketed-ipv4", "[127.0.0.1]", RULE_BRACKETS, False, True),
    ("url-empty-brackets", "[]", RULE_BRACKETS, False, True),
    ("url-stray-close-bracket", "db]", RULE_BRACKETS, False, True),
    ("url-unclosed-bracket", "[db", RULE_BRACKETS, False, True),
    ("url-double-brackets", "[[::1]]", RULE_BRACKETS, False, True),
]


def _no_host_quoted(value: str, text: str) -> None:
    """Neither the whole host nor its distinctive stretches appear in `text`."""
    assert "input_value" not in text
    assert "(got " not in text
    for stretch in (WORD, WORD[:8], WORD[-8:]):
        assert stretch not in text
    stripped = value.strip()
    if len(stripped) > 3:
        assert stripped not in text
    if len(stripped) >= 20:
        assert stripped[:20] not in text
        assert stripped[-20:] not in text


@pytest.mark.parametrize(
    ("value", "expected"),
    [pytest.param(v, e, id=label) for label, v, e, _ in DB_HOST_ACCEPTED],
)
def test_postgres_host_accepts_valid_database_hosts(monkeypatch, value, expected):
    """Valid DNS names at the limits, IPv4, bare and bracketed IPv6, zones and `db` are
    accepted by POSTGRES_HOST and round-trip through SQLAlchemy's `make_url`."""
    from sqlalchemy.engine import make_url

    settings = _kept(monkeypatch, {"POSTGRES_HOST": value})
    assert make_url(settings.database_url).host == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [pytest.param(v, e, id=label) for label, v, e, in_url in DB_HOST_ACCEPTED if in_url],
)
@pytest.mark.parametrize(
    "template",
    [
        pytest.param("postgresql+asyncpg://u:pw@{host}:5432/x", id="with-creds-and-port"),
        pytest.param("postgresql+asyncpg://{host}/x", id="bare-host"),
    ],
)
def test_database_url_accepts_valid_database_hosts(monkeypatch, value, expected, template):
    """The same valid hosts (with IPv6 bracketed) are accepted in DATABASE_URL, with or
    without credentials and port; an omitted port defaults to 5432 (#132)."""
    from sqlalchemy.engine import make_url

    url = template.format(host=value)
    expected_url = url if ":5432/" in url else f"postgresql+asyncpg://{value}:5432/x"
    settings = _kept(monkeypatch, {"DATABASE_URL": url})
    assert settings.database_url == expected_url
    assert make_url(settings.database_url).host == expected
    assert make_url(settings.database_url).port == 5432


@pytest.mark.parametrize(
    ("value", "phrase"),
    [pytest.param(v, phrase, id=label) for label, v, phrase, on_pg, _ in DB_HOST_REFUSED if on_pg],
)
def test_postgres_host_refuses_invalid_database_hosts(monkeypatch, value, phrase):
    """Each invalid POSTGRES_HOST is refused in words naming the rule it breaks, pointing
    at `.env` and quoting nothing."""
    expected = _pg_rule(phrase)
    refused = _refused(monkeypatch, {"POSTGRES_HOST": value})
    (error,) = refused.errors(include_input=False)
    assert error["type"] == "value_error"
    assert str(error["ctx"]["error"]) == expected
    text = FOOTER.sub("", str(refused))
    assert expected in text
    assert _files_named(text) == {".env"}
    _no_host_quoted(value, text)


@pytest.mark.parametrize(
    ("value", "phrase", "template"),
    [
        pytest.param(v, phrase, tpl, id=f"{tpl_id}-{label}")
        for label, v, phrase, _, on_url in DB_HOST_REFUSED
        if on_url
        for tpl_id, tpl in (
            ("with-creds-and-port", "postgresql+asyncpg://u:pw@{host}:5432/x"),
            ("bare-host", "postgresql+asyncpg://{host}/x"),
        )
        # In `postgresql+asyncpg://u@host/x`, `u@` is a valid username, not part of the host.
        if not (tpl_id == "bare-host" and label == "at-without-colon")
    ],
)
def test_database_url_refuses_invalid_database_hosts(monkeypatch, value, phrase, template):
    """Each invalid DATABASE_URL host (plus bracketed non-IPv6) is refused in words naming
    the rule it breaks, pointing at `.env` and quoting nothing."""
    expected = _url_rule(phrase)
    url = template.format(host=value)
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]) == expected
    text = FOOTER.sub("", str(refused))
    assert expected in text
    assert _files_named(text) == {".env"}
    _no_host_quoted(value, text)


@pytest.mark.parametrize(
    "url",
    [
        pytest.param(f"postgresql+asyncpg://u:pw@[::1]{WORD}/x", id="trailing-text"),
        pytest.param(f"postgresql+asyncpg://u:pw@[::1]#{WORD}", id="trailing-fragment"),
    ],
)
def test_database_url_refuses_trailing_text_after_bracketed_host(monkeypatch, url):
    """SQLAlchemy's `_parse_url` uses `.match()` and silently dropped text right after a
    closing bracket; DATABASE_URL refuses it in words naming that rule."""
    expected = _url_rule(RULE_TRAILING)
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]) == expected
    text = FOOTER.sub("", str(refused))
    assert _files_named(text) == {".env"}
    _no_host_quoted(url, text)


@pytest.mark.parametrize(
    ("url", "expected_url", "expected_host"),
    [
        pytest.param(
            "postgresql+asyncpg://db?ssl=require",
            "postgresql+asyncpg://db:5432?ssl=require",
            "db",
            id="bare-host-query",
        ),
        pytest.param(
            "postgresql+asyncpg://u:pw@db:5432?ssl=require",
            "postgresql+asyncpg://u:pw@db:5432?ssl=require",
            "db",
            id="creds-port-query",
        ),
        pytest.param(
            "postgresql+asyncpg://u:pw@[::1]?target_session_attrs=read-write",
            "postgresql+asyncpg://u:pw@[::1]:5432?target_session_attrs=read-write",
            "::1",
            id="bracketed-v6-query",
        ),
    ],
)
def test_database_url_accepts_query_directly_after_authority(
    monkeypatch, url, expected_url, expected_host
):
    """Round 1 P3-2: a query directly after the authority (no `/database` path) is valid
    SQLAlchemy syntax and must stay accepted (with admitted query parameters, #132)."""
    from sqlalchemy.engine import make_url

    settings = _kept(monkeypatch, {"DATABASE_URL": url})
    assert settings.database_url == expected_url
    assert make_url(settings.database_url).host == expected_host
    assert make_url(settings.database_url).port == 5432


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("postgresql+asyncpg://u:pw@db!host:000080/x", id="bad-host-and-padded-port"),
        pytest.param(
            "postgresql+asyncpg://u:pw@0.0.0.0:65536/x", id="unspecified-host-and-port-65536"
        ),
    ],
)
def test_database_url_port_rule_precedes_host_rule(monkeypatch, url):
    """Round 1 P3-2: a URL with both an invalid port and an invalid host gets the port's
    sentence rather than the host's."""
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert (
        str(error["ctx"]["error"])
        == "DATABASE_URL has a port that is not a number from 1 to 65535 in at most five digits"
    )
    text = FOOTER.sub("", str(refused))
    for stretch in ("db!host", "0.0.0.0", "000080", "65536"):
        assert stretch not in text


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("postgresql+asyncpg://u:pw@::1/x", id="bare-ipv6"),
        pytest.param("postgresql+asyncpg://u:pw@fe80::1%eth0/x", id="bare-ipv6-zone"),
    ],
)
def test_database_url_refuses_unbracketed_ipv6_as_unreadable_url(monkeypatch, url):
    """In DATABASE_URL, an unbracketed IPv6 address is refused by SQLAlchemy's parser
    translation, quoting nothing."""
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]).startswith("DATABASE_URL is not a URL SQLAlchemy can read")
    assert "fe80" not in FOOTER.sub("", str(refused))


@pytest.mark.parametrize("bad_host", ["x" * 5000, "d!b", "/var/run/postgresql"])
def test_postgres_host_is_inert_when_database_url_is_set(monkeypatch, bad_host):
    """State axis: POSTGRES_HOST is only judged when assembling DATABASE_URL; an explicit
    valid DATABASE_URL leaves a stale or invalid POSTGRES_HOST inert."""
    explicit = "postgresql+asyncpg://u:pw@db:5432/x"
    settings = _kept(monkeypatch, {"DATABASE_URL": explicit, "POSTGRES_HOST": bad_host})
    assert settings.database_url == explicit


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("postgresql+asyncpg:///x", id="empty-authority"),
        pytest.param("postgresql+asyncpg://u:pw@/x", id="creds-no-host"),
        pytest.param("postgresql+asyncpg://u:pw@:6000/x", id="port-no-host"),
        pytest.param("postgresql+asyncpg://u:pw@/x?host=/var/run/postgresql", id="query-socket"),
        pytest.param("postgresql+asyncpg://u:pw@?ssl=require", id="query-no-host"),
    ],
)
def test_database_url_with_no_authority_host_is_refused(monkeypatch, url):
    """#132: DATABASE_URL requires an authority host so neither reader falls back to PGHOST
    or diverges on `@:port/db`."""
    expected = _url_rule(RULE_EMPTY)
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]) == expected
    text = FOOTER.sub("", str(refused))
    assert _files_named(text) == {".env"}
    _no_host_quoted(url, text)


def test_unix_socket_path_cannot_round_trip_through_assembled_url_and_is_refused(monkeypatch):
    """Confirming against SQLAlchemy why a Unix socket path in POSTGRES_HOST is refused:
    `URL.create(..., host='/var/run/postgresql')` renders `@/var/run/postgresql:5432/x`,
    which `make_url` parses as `host=None, port=None, database='var/run/postgresql:5432/x'`."""
    from sqlalchemy.engine import URL, make_url

    rendered = URL.create(
        "postgresql+asyncpg",
        username="u",
        password="p",
        host="/var/run/postgresql",
        port=5432,
        database="x",
    ).render_as_string(hide_password=False)
    parsed = make_url(rendered)
    assert parsed.host is None
    assert parsed.port is None
    assert parsed.database == "var/run/postgresql:5432/x"

    refused = _refused(monkeypatch, {"POSTGRES_HOST": "/var/run/postgresql"})
    assert _pg_rule(RULE_CHARACTER) in str(refused)


def test_database_host_error_refuses_bare_ipv6_when_disallowed_and_stray_brackets():
    """Direct check of the helper's `allow_bare_ipv6=False` and malformed-bracket branches."""
    import app.hostnames as hostnames

    checker = getattr(hostnames, "database_host_error", None)
    assert checker is not None
    assert checker("::1", allow_bare_ipv6=True) is None
    assert checker("::1", allow_bare_ipv6=False) == "must put an IPv6 address in brackets"
    assert checker("[::1]", allow_bare_ipv6=False) is None
    assert checker("[::11", allow_bare_ipv6=True) == RULE_BRACKETS
    assert checker("2::1]", allow_bare_ipv6=True) == RULE_BRACKETS
    assert checker("[::11", allow_bare_ipv6=False) == RULE_BRACKETS


#: The four acceptance shapes driven through the real `migrate` process for both settings.
MIGRATE_BAD_HOSTS = [
    ("5000-chars", "x" * 5000, RULE_LENGTH),
    ("label-64", "a" * 64, RULE_LENGTH),
    ("name-254", NAME253 + "f", RULE_LENGTH),
    ("outside-alphabet", f"d!{WORD}", RULE_CHARACTER),
]


@pytest.mark.parametrize("setting", ["POSTGRES_HOST", "DATABASE_URL"])
@pytest.mark.parametrize(
    ("label", "bad_host", "phrase"),
    [pytest.param(lbl, val, phr, id=lbl) for lbl, val, phr in MIGRATE_BAD_HOSTS],
)
def test_migrate_refuses_bad_database_host_and_prints_nothing_of_it(
    setting, label, bad_host, phrase
):
    """Acceptance: `migrate`'s output refuses all four shapes, names the setting, the rule
    it breaks and `.env`, and holds no part of the value."""
    overrides = (
        {"POSTGRES_HOST": bad_host}
        if setting == "POSTGRES_HOST"
        else {"DATABASE_URL": f"postgresql+asyncpg://u:pw@{bad_host}:5432/x"}
    )
    env = {**os.environ, **_child_env(overrides)}
    assert not reaches_the_configured(env), (setting, label)
    run = subprocess.run(
        PROCESSES["migrate"],
        cwd=ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = run.stdout + run.stderr
    assert run.returncode != 0, output
    expected = _pg_rule(phrase) if setting == "POSTGRES_HOST" else _url_rule(phrase)
    assert expected in output
    _no_host_quoted(bad_host, FOOTER.sub("", output))


# --- #132: DATABASE_URL query allowlist, omitted port default, and POSTGRES_DB `?` ------
#
# `#132`: DATABASE_URL's raw query string is judged by an allowlist of parameters that mean
# the same thing in both SQLAlchemy's asyncpg dialect and the MCP OAuth state store (`ssl`
# and `target_session_attrs`), each at most once with its declared values. Unlisted or
# malformed parameters are refused by 1-based position (never by name); repeated or invalid
# listed parameters are refused by declared name, quoting nothing. An omitted authority
# port defaults to 5432 so neither reader falls back to ambient PGPORT. POSTGRES_DB refuses
# `?` when assembling DATABASE_URL so a database name cannot inject a query string.

QUERY_MALFORMED = (
    "DATABASE_URL query parameter {pos} is not a name=value pair. Fix DATABASE_URL in .env."
)
QUERY_UNSUPPORTED = (
    "DATABASE_URL query parameter {pos} is not supported — "
    "allowed query parameters are ssl, target_session_attrs. Fix DATABASE_URL in .env."
)
QUERY_REPEATED = (
    "DATABASE_URL query parameter {name} may only appear once. Fix DATABASE_URL in .env."
)
QUERY_SSL_RULE = (
    "DATABASE_URL query parameter ssl must be one of "
    "disable, allow, prefer, require, verify-ca, verify-full. Fix DATABASE_URL in .env."
)
QUERY_TSA_RULE = (
    "DATABASE_URL query parameter target_session_attrs must be one of "
    "any, primary, standby, prefer-standby, read-write, read-only. Fix DATABASE_URL in .env."
)
POSTGRES_DB_QUERY_RULE = (
    "POSTGRES_DB may not contain '?' — query options belong in DATABASE_URL, "
    "not POSTGRES_DB. Fix POSTGRES_DB in .env."
)


#: Accepted DATABASE_URL query shapes: no query, every value of each listed parameter,
#: both parameters together, omitted port defaulting to 5432, and `?` inside password.
DB_QUERY_ACCEPTED = [
    ("no-query", "postgresql+asyncpg://u:pw@db:5432/x", "postgresql+asyncpg://u:pw@db:5432/x"),
    ("ssl-disable", "postgresql+asyncpg://u:pw@db:5432/x?ssl=disable", None),
    ("ssl-allow", "postgresql+asyncpg://u:pw@db:5432/x?ssl=allow", None),
    ("ssl-prefer", "postgresql+asyncpg://u:pw@db:5432/x?ssl=prefer", None),
    ("ssl-require", "postgresql+asyncpg://u:pw@db:5432/x?ssl=require", None),
    ("ssl-verify-ca", "postgresql+asyncpg://u:pw@db:5432/x?ssl=verify-ca", None),
    ("ssl-verify-full", "postgresql+asyncpg://u:pw@db:5432/x?ssl=verify-full", None),
    ("tsa-any", "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=any", None),
    ("tsa-primary", "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=primary", None),
    ("tsa-standby", "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=standby", None),
    (
        "tsa-prefer-standby",
        "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=prefer-standby",
        None,
    ),
    ("tsa-read-write", "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=read-write", None),
    ("tsa-read-only", "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=read-only", None),
    (
        "both-ssl-first",
        "postgresql+asyncpg://u:pw@db:5432/x?ssl=require&target_session_attrs=read-write",
        None,
    ),
    (
        "both-tsa-first",
        "postgresql+asyncpg://u:pw@db:5432/x?target_session_attrs=primary&ssl=verify-full",
        None,
    ),
    (
        "omitted-port-no-query",
        "postgresql+asyncpg://u:pw@db/x",
        "postgresql+asyncpg://u:pw@db:5432/x",
    ),
    (
        "omitted-port-with-query",
        "postgresql+asyncpg://u:pw@db/x?ssl=require",
        "postgresql+asyncpg://u:pw@db:5432/x?ssl=require",
    ),
    (
        "omitted-port-ipv6-zone",
        "postgresql+asyncpg://u:pw@[fe80::1%eth0]/x?ssl=prefer",
        "postgresql+asyncpg://u:pw@[fe80::1%eth0]:5432/x?ssl=prefer",
    ),
    (
        "explicit-nondefault-port",
        "postgresql+asyncpg://u:pw@db:6543/x?ssl=require",
        "postgresql+asyncpg://u:pw@db:6543/x?ssl=require",
    ),
    (
        "explicit-padded-five-digit-port",
        "postgresql+asyncpg://u:pw@db:00080/x?ssl=require",
        "postgresql+asyncpg://u:pw@db:00080/x?ssl=require",
    ),
    (
        "question-mark-in-password",
        "postgresql+asyncpg://u:p?w@db:5432/x",
        "postgresql+asyncpg://u:p?w@db:5432/x",
    ),
    (
        "encoded-question-mark-in-password-with-query",
        "postgresql+asyncpg://u:p%3Fw@db:5432/x?ssl=require",
        "postgresql+asyncpg://u:p%3Fw@db:5432/x?ssl=require",
    ),
]


@pytest.mark.parametrize(
    ("url", "expected"),
    [pytest.param(u, exp or u, id=label) for label, u, exp in DB_QUERY_ACCEPTED],
)
def test_database_url_query_accepts_listed_parameters_and_defaults_port(monkeypatch, url, expected):
    settings = _kept(monkeypatch, {"DATABASE_URL": url})
    assert settings.database_url == expected


#: (id, query suffix, exact expected refusal, forbidden fragments that must never appear).
DB_QUERY_REFUSED = [
    # Unlisted parameters (refused by position, never naming the parameter or quoting its value).
    ("port-key", f"?port={WORD}", QUERY_UNSUPPORTED.format(pos=1), ("port=", WORD)),
    ("port-padded", "?port=000080", QUERY_UNSUPPORTED.format(pos=1), ("port=", "000080")),
    ("port-65536", "?port=65536", QUERY_UNSUPPORTED.format(pos=1), ("port=", "65536")),
    ("host-padded", "?host=x:000080", QUERY_UNSUPPORTED.format(pos=1), ("host", "000080")),
    ("host-65536", "?host=x:65536", QUERY_UNSUPPORTED.format(pos=1), ("host", "65536")),
    (
        "host-repeated",
        "?host=a:5432&host=b:5433",
        QUERY_UNSUPPORTED.format(pos=1),
        ("host", "5432", "5433"),
    ),
    ("sslmode", "?sslmode=require", QUERY_UNSUPPORTED.format(pos=1), ("sslmode", "require")),
    (
        "application-name",
        "?application_name=serialbox",
        QUERY_UNSUPPORTED.format(pos=1),
        ("application_name", "serialbox"),
    ),
    (
        "prepared-statement-cache-size",
        f"?prepared_statement_cache_size={WORD}",
        QUERY_UNSUPPORTED.format(pos=1),
        ("prepared_statement_cache_size", WORD),
    ),
    (
        "command-timeout",
        f"?command_timeout={WORD}",
        QUERY_UNSUPPORTED.format(pos=1),
        ("command_timeout", WORD),
    ),
    ("database", "?database=other", QUERY_UNSUPPORTED.format(pos=1), ("database=", "other")),
    ("dbname", "?dbname=other", QUERY_UNSUPPORTED.format(pos=1), ("dbname", "other")),
    ("user", "?user=other", QUERY_UNSUPPORTED.format(pos=1), ("user", "other")),
    ("password", f"?password={WORD}", QUERY_UNSUPPORTED.format(pos=1), ("password", WORD)),
    ("dsn", f"?dsn={WORD}", QUERY_UNSUPPORTED.format(pos=1), ("dsn", WORD)),
    ("direct-tls", "?direct_tls=true", QUERY_UNSUPPORTED.format(pos=1), ("direct_tls", "true")),
    ("timeout", "?timeout=5", QUERY_UNSUPPORTED.format(pos=1), ("timeout",)),
    (
        "statement-cache-size",
        "?statement_cache_size=0",
        QUERY_UNSUPPORTED.format(pos=1),
        ("cache",),
    ),
    ("passfile", "?passfile=/tmp/pgpass", QUERY_UNSUPPORTED.format(pos=1), ("passfile", "pgpass")),
    ("service", "?service=myservice", QUERY_UNSUPPORTED.format(pos=1), ("service", "myservice")),
    ("krbsrvname", "?krbsrvname=postgres", QUERY_UNSUPPORTED.format(pos=1), ("krbsrvname",)),
    ("gsslib", "?gsslib=gssapi", QUERY_UNSUPPORTED.format(pos=1), ("gsslib", "gssapi")),
    ("key-as-name", f"?{WORD}=1", QUERY_UNSUPPORTED.format(pos=1), (WORD,)),
    (
        "second-position-unsupported",
        f"?ssl=require&{WORD}=1",
        QUERY_UNSUPPORTED.format(pos=2),
        (WORD,),
    ),
    (
        "second-position-port",
        "?ssl=require&port=5432",
        QUERY_UNSUPPORTED.format(pos=2),
        ("port=", "5432"),
    ),
    ("encoded-name", "?%73%73%6c=require", QUERY_UNSUPPORTED.format(pos=1), ("%73",)),
    # Malformed query syntax (refused by position, quoting nothing).
    ("trailing-qmark", "?", QUERY_MALFORMED.format(pos=1), ()),
    ("leading-amp", "?&ssl=require", QUERY_MALFORMED.format(pos=1), ()),
    ("trailing-amp", "?ssl=require&", QUERY_MALFORMED.format(pos=2), ()),
    (
        "double-amp",
        "?ssl=require&&target_session_attrs=any",
        QUERY_MALFORMED.format(pos=2),
        (),
    ),
    ("bare-ssl", "?ssl", QUERY_MALFORMED.format(pos=1), ()),
    ("bare-key", f"?{WORD}", QUERY_MALFORMED.format(pos=1), (WORD,)),
    ("empty-name", f"?={WORD}", QUERY_MALFORMED.format(pos=1), (WORD,)),
    ("second-position-bare-key", f"?ssl=require&{WORD}", QUERY_MALFORMED.format(pos=2), (WORD,)),
    ("second-position-empty-name", f"?ssl=require&={WORD}", QUERY_MALFORMED.format(pos=2), (WORD,)),
    # Repeated listed parameters (refused by declared name, quoting nothing).
    ("repeated-ssl", "?ssl=require&ssl=disable", QUERY_REPEATED.format(name="ssl"), ("disable",)),
    ("repeated-ssl-same", "?ssl=require&ssl=require", QUERY_REPEATED.format(name="ssl"), ()),
    ("repeated-ssl-key", f"?ssl=require&ssl={WORD}", QUERY_REPEATED.format(name="ssl"), (WORD,)),
    ("repeated-ssl-empty", "?ssl=require&ssl=", QUERY_REPEATED.format(name="ssl"), ()),
    (
        "repeated-tsa",
        "?target_session_attrs=any&target_session_attrs=primary",
        QUERY_REPEATED.format(name="target_session_attrs"),
        ("primary",),
    ),
    (
        "repeated-tsa-key",
        f"?target_session_attrs=any&target_session_attrs={WORD}",
        QUERY_REPEATED.format(name="target_session_attrs"),
        (WORD,),
    ),
    # Invalid values for `ssl` (refused by declared name `ssl`, quoting nothing).
    ("ssl-empty", "?ssl=", QUERY_SSL_RULE, ()),
    ("ssl-uppercase", "?ssl=REQUIRE", QUERY_SSL_RULE, ("REQUIRE",)),
    ("ssl-underscore-ca", "?ssl=verify_ca", QUERY_SSL_RULE, ("verify_ca",)),
    ("ssl-underscore-full", "?ssl=verify_full", QUERY_SSL_RULE, ("verify_full",)),
    ("ssl-method-parse", "?ssl=parse", QUERY_SSL_RULE, ("parse",)),
    ("ssl-dunder", "?ssl=__class__", QUERY_SSL_RULE, ("__class__",)),
    ("ssl-bool-true", "?ssl=true", QUERY_SSL_RULE, ("true",)),
    ("ssl-fragment", "?ssl=require#frag", QUERY_SSL_RULE, ("frag",)),
    ("ssl-newline", "?ssl=require\n", QUERY_SSL_RULE, ()),
    ("ssl-newline-smuggle", f"?ssl=require\n&port={WORD}", QUERY_SSL_RULE, (WORD,)),
    ("ssl-semicolon", f"?ssl=require;port={WORD}", QUERY_SSL_RULE, (WORD,)),
    ("ssl-encoded-value", "?ssl=%72%65%71%75%69%72%65", QUERY_SSL_RULE, ("%72",)),
    ("ssl-leading-space", "?ssl= require", QUERY_SSL_RULE, ()),
    ("ssl-key", f"?ssl={WORD}", QUERY_SSL_RULE, (WORD,)),
    # Invalid values for `target_session_attrs` (refused by declared name, quoting nothing).
    ("tsa-empty", "?target_session_attrs=", QUERY_TSA_RULE, ()),
    ("tsa-uppercase", "?target_session_attrs=ANY", QUERY_TSA_RULE, ("ANY",)),
    ("tsa-underscore", "?target_session_attrs=read_write", QUERY_TSA_RULE, ("read_write",)),
    ("tsa-fragment", "?target_session_attrs=primary#frag", QUERY_TSA_RULE, ("frag",)),
    ("tsa-newline", "?target_session_attrs=primary\n", QUERY_TSA_RULE, ()),
    ("tsa-encoded-value", "?target_session_attrs=%61%6e%79", QUERY_TSA_RULE, ("%61",)),
    ("tsa-leading-space", "?target_session_attrs= any", QUERY_TSA_RULE, ()),
    ("tsa-key", f"?target_session_attrs={WORD}", QUERY_TSA_RULE, (WORD,)),
]


@pytest.mark.parametrize(
    ("query", "expected", "forbidden"),
    [pytest.param(q, exp, forb, id=label) for label, q, exp, forb in DB_QUERY_REFUSED],
)
def test_database_url_query_refuses_disallowed_parameters_and_values(
    monkeypatch, query, expected, forbidden
):
    url = f"postgresql+asyncpg://u:pw@db:5432/x{query}"
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]) == expected
    text = FOOTER.sub("", str(refused))
    assert expected in text
    assert _files_named(text) == {".env"}
    assert "input_value" not in text and "(got " not in text
    for fragment in forbidden:
        assert fragment not in text
    for stretch in (WORD, WORD[:8], WORD[-8:]):
        assert stretch not in text


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        pytest.param(
            "postgresql+asyncpg://u:pw@:000080/x?port=bad",
            "DATABASE_URL has a port that is not a number from 1 to 65535 in at most five digits",
            id="port-before-host-and-query",
        ),
        pytest.param(
            "postgresql+asyncpg://u:pw@/x?port=bad",
            _url_rule(RULE_EMPTY),
            id="empty-host-before-query",
        ),
        pytest.param(
            "postgresql+asyncpg://u:pw@db!host:5432/x?port=bad",
            _url_rule(RULE_CHARACTER),
            id="bad-host-before-query",
        ),
    ],
)
def test_database_url_authority_checks_precede_query_checks(monkeypatch, url, expected):
    """Port and host checks speak before the query check when both are invalid."""
    refused = _refused(monkeypatch, {"DATABASE_URL": url})
    (error,) = refused.errors(include_input=False)
    assert (error["type"], error["loc"]) == ("value_error", ("database_url",))
    assert str(error["ctx"]["error"]) == expected


@pytest.mark.parametrize(
    "bad_db",
    [
        pytest.param("x?port=placeholder-key", id="port-placeholder"),
        pytest.param(f"x?port={WORD}", id="port-word"),
        pytest.param("x?host=y:000080", id="host-padded-port"),
        pytest.param("?", id="bare-qmark"),
    ],
)
def test_postgres_db_refuses_question_mark_when_assembling_url(monkeypatch, bad_db):
    """#132 sweep: SQLAlchemy's `URL.render_as_string` does not percent-encode `database`,
    so `?` in POSTGRES_DB injected a query string into the assembled URL."""
    refused = _refused(monkeypatch, {"POSTGRES_DB": bad_db})
    (error,) = refused.errors(include_input=False)
    assert error["type"] == "value_error"
    assert str(error["ctx"]["error"]) == POSTGRES_DB_QUERY_RULE
    text = FOOTER.sub("", str(refused))
    assert _files_named(text) == {".env"}
    assert "input_value" not in text
    assert "placeholder-key" not in text
    assert "000080" not in text
    for stretch in (WORD, WORD[:8], WORD[-8:]):
        assert stretch not in text


def test_postgres_db_question_mark_is_inert_when_database_url_is_set(monkeypatch):
    """State axis: POSTGRES_DB is only checked when assembling DATABASE_URL."""
    explicit = "postgresql+asyncpg://u:pw@db:5432/x"
    settings = _kept(monkeypatch, {"DATABASE_URL": explicit, "POSTGRES_DB": "x?port=bad"})
    assert settings.database_url == explicit


async def test_live_engine_and_oauth_state_store_connect_with_admitted_query_and_bad_pgport(
    monkeypatch,
):
    """End-to-end against real Postgres 16: with `?ssl=disable&target_session_attrs=read-write`
    and a malformed `PGPORT` in the environment, both SQLAlchemy's engine and
    `OAuthStateStore` connect cleanly and run a read-only query."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.auth.mcp_oauth_state import OAuthStateStore, asyncpg_dsn

    base = os.environ["DATABASE_URL"]
    url_with_query = f"{base}?ssl=disable&target_session_attrs=read-write"
    monkeypatch.setenv("PGPORT", "placeholder-key")
    settings = Settings(_env_file=None, database_url=url_with_query)

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT 1")) == 1
    finally:
        await engine.dispose()

    store = OAuthStateStore(url=asyncpg_dsn(settings.database_url), table_name="mcp_oauth_state")
    try:
        assert await store.count_live("mcp-oauth-proxy-clients") == 0
    finally:
        await store.close()


# --- #132 round-1 P3: direct matrix holding `_child_reaches_configured` ----------------
#
# `_child_reaches_configured` lets `#132`'s query-refusal rows run their child processes
# without relaxing `tests/child_database.py`'s conservative contract (#178). These rows
# assert the helper's boolean directly — no subprocess, no connection, and independent of
# `Settings` refusing any query so the guard holds on unfixed `main` too.

from tests.child_database import CONFIGURED as _CHILD_CONFIGURED  # noqa: E402
from tests.conftest import _configured_url as _CHILD_CONFIGURED_URL  # noqa: E402
from tests.conftest import as_postgres_reads as _CHILD_AS_PG  # noqa: E402

_GUARD_BASE = "postgresql+asyncpg://u:p@db.example:5432/"
_GUARD_CONFIGURED = _CHILD_CONFIGURED_URL.database
_GUARD_OTHER = "serialbox_132_child_guard_other"
_GUARD_ENCODED = f"%{ord(_GUARD_CONFIGURED[0]):02x}{_GUARD_CONFIGURED[1:]}"
assert _GUARD_CONFIGURED and _CHILD_AS_PG(_GUARD_CONFIGURED) in _CHILD_CONFIGURED
assert _CHILD_AS_PG(_GUARD_OTHER) not in _CHILD_CONFIGURED

CHILD_QUERY_GUARD_ROWS = [
    # Explicit DATABASE_URL carrying a query.
    (
        "url-safe-port-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?port=placeholder-key"},
        False,
    ),
    ("url-safe-ssl-query", {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?ssl=disable"}, False),
    (
        "url-safe-database-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?database={_GUARD_OTHER}"},
        False,
    ),
    (
        "url-safe-dbname-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?dbname={_GUARD_OTHER}"},
        False,
    ),
    (
        "url-safe-user-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?user={_GUARD_OTHER}"},
        False,
    ),
    (
        "url-configured-path-harmless-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_CONFIGURED}?ssl=disable"},
        True,
    ),
    (
        "url-configured-database-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?database={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "url-configured-dbname-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?dbname={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "url-configured-user-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?user={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "url-repeated-database-configured-second",
        {
            "DATABASE_URL": (
                f"{_GUARD_BASE}{_GUARD_OTHER}?database={_GUARD_OTHER}&database={_GUARD_CONFIGURED}"
            )
        },
        True,
    ),
    (
        "url-repeated-database-configured-first",
        {
            "DATABASE_URL": (
                f"{_GUARD_BASE}{_GUARD_OTHER}?database={_GUARD_CONFIGURED}&database={_GUARD_OTHER}"
            )
        },
        True,
    ),
    (
        "url-repeated-dbname-configured",
        {
            "DATABASE_URL": (
                f"{_GUARD_BASE}{_GUARD_OTHER}?dbname={_GUARD_OTHER}&dbname={_GUARD_CONFIGURED}"
            )
        },
        True,
    ),
    (
        "url-repeated-user-configured",
        {
            "DATABASE_URL": (
                f"{_GUARD_BASE}{_GUARD_OTHER}?user={_GUARD_OTHER}&user={_GUARD_CONFIGURED}"
            )
        },
        True,
    ),
    (
        "url-encoded-database-value",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?database={_GUARD_ENCODED}"},
        True,
    ),
    (
        "url-encoded-database-key",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?%64atabase={_GUARD_CONFIGURED}"},
        True,
    ),
    ("url-service-query", {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?service=prod"}, True),
    (
        "url-servicefile-query",
        {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?servicefile=/tmp/pg_service.conf"},
        True,
    ),
    (
        "url-dsn-query",
        {
            "DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}?dsn=postgresql://u:p@db:5432/{_GUARD_OTHER}"
        },
        True,
    ),
    ("url-unreadable", {"DATABASE_URL": "not a url"}, False),
    (
        "url-unreadable-port",
        {"DATABASE_URL": f"postgresql+asyncpg://u:p@db:port/{_GUARD_CONFIGURED}"},
        False,
    ),
    # Assembled POSTGRES_DB carrying `?` (DATABASE_URL blank).
    (
        "pgdb-safe-port-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?port=placeholder-key"},
        False,
    ),
    (
        "pgdb-safe-database-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?database={_GUARD_OTHER}"},
        False,
    ),
    (
        "pgdb-configured-head-harmless-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_CONFIGURED}?port=placeholder-key"},
        True,
    ),
    (
        "pgdb-empty-head-configured-user",
        {
            "DATABASE_URL": "",
            "POSTGRES_DB": "?port=placeholder-key",
            "POSTGRES_USER": _GUARD_CONFIGURED,
        },
        True,
    ),
    (
        "pgdb-configured-database-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?database={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "pgdb-configured-dbname-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?dbname={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "pgdb-configured-user-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?user={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "pgdb-repeated-database-configured",
        {
            "DATABASE_URL": "",
            "POSTGRES_DB": f"{_GUARD_OTHER}?database={_GUARD_OTHER}&database={_GUARD_CONFIGURED}",
        },
        True,
    ),
    (
        "pgdb-repeated-dbname-configured",
        {
            "DATABASE_URL": "",
            "POSTGRES_DB": f"{_GUARD_OTHER}?dbname={_GUARD_OTHER}&dbname={_GUARD_CONFIGURED}",
        },
        True,
    ),
    (
        "pgdb-encoded-database-value",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?database={_GUARD_ENCODED}"},
        True,
    ),
    (
        "pgdb-encoded-database-key",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?%64atabase={_GUARD_CONFIGURED}"},
        True,
    ),
    (
        "pgdb-service-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?service=prod"},
        True,
    ),
    (
        "pgdb-servicefile-query",
        {"DATABASE_URL": "", "POSTGRES_DB": f"{_GUARD_OTHER}?servicefile=/tmp/pg_service.conf"},
        True,
    ),
    (
        "pgdb-dsn-query",
        {
            "DATABASE_URL": "",
            "POSTGRES_DB": f"{_GUARD_OTHER}?dsn=postgresql://u:p@db:5432/{_GUARD_OTHER}",
        },
        True,
    ),
    # Non-query delegation to `tests/child_database.py`.
    ("plain-url-configured", {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_CONFIGURED}"}, True),
    ("plain-url-safe", {"DATABASE_URL": f"{_GUARD_BASE}{_GUARD_OTHER}"}, False),
    ("plain-pgdb-configured", {"DATABASE_URL": "", "POSTGRES_DB": _GUARD_CONFIGURED}, True),
    ("plain-pgdb-safe", {"DATABASE_URL": "", "POSTGRES_DB": _GUARD_OTHER}, False),
    ("no-database-url", {}, True),
]


@pytest.mark.parametrize(
    ("env", "reaches"),
    [pytest.param(env, reaches, id=label) for label, env, reaches in CHILD_QUERY_GUARD_ROWS],
)
def test_child_reaches_configured_catches_steering_queries(env, reaches):
    """Round-1 P3: `_child_reaches_configured` flags every configured-database path or
    steering query parameter (`database`, `dbname`, `user`, repeated, encoded, `service`,
    `servicefile`, `dsn`) across explicit `DATABASE_URL` and `POSTGRES_DB` without
    launching a child process or connecting."""
    assert _child_reaches_configured(env) is reaches


# --- #128: OIDC_ISSUER is judged as written ---------------------------------------------
#
# `urlsplit` drops a tab, a carriage return and a newline anywhere in a value, and the
# controls before its scheme, before it reads: so the host #61's checks approved was not
# always the text written, and the text written is what is kept, compared by string with
# every binding and with the provider's document (#101), and fetched. The issuer's scheme
# is judged as written, its authority by the host grammar (`in_url`, as PUBLIC_BASE_URL's
# since #110), its path for the controls httpx refuses, after #61's refusals, whose
# sentences and order are unchanged. ASCII's six whitespace characters at either edge are
# trimmed (#227), and the trimmed text is what is judged and kept.

_HOST128 = "OIDC_ISSUER's host"
_HOST_CHARACTER128 = f"{_HOST128} holds a character no host does"
_NOT_A_URL128 = "OIDC_ISSUER must be an absolute http:// or https:// URL"
_PATH128 = "OIDC_ISSUER's path holds a control character"
_QUERY128 = "OIDC_ISSUER carries no query or fragment"

#: (label, value, the sentence that must speak). Literal: nothing the code computes
#: decides a row. The dropped characters in each part, then the narrowings the host
#: grammar brings beyond them, each accepted by `main` before #128.
ISSUERS_REFUSED128 = [
    # A tab, a carriage return and a newline in the host, in the path, inside the scheme
    # and its separator, and behind another control at an edge, where no trim reaches it.
    ("tab-in-host", "https://x.home\t.arpa", _HOST_CHARACTER128),
    ("cr-in-host", "https://id.exa\rmple.com", _HOST_CHARACTER128),
    ("lf-in-host", "https://id.exa\nmple.com", _HOST_CHARACTER128),
    ("tab-ending-host", "https://id.example.com\t/realm", _HOST_CHARACTER128),
    ("tab-in-path", "https://id.example.com/re\talm", _PATH128),
    ("cr-in-path", "https://id.example.com/re\ralm", _PATH128),
    ("lf-in-path", "https://id.example.com/realm\n/x", _PATH128),
    ("tab-in-scheme", "ht\ttps://id.example.com", _NOT_A_URL128),
    ("tab-in-separator", "https:/\t/id.example.com", _NOT_A_URL128),
    ("c0-then-tab-before-scheme", "\x01\thttps://id.example.com", _NOT_A_URL128),
    ("c0-then-lf-before-scheme", "\x01\nhttps://id.example.com", _NOT_A_URL128),
    ("tab-after-c0-at-the-end", "https://id.example.com/realm\t\x01", _PATH128),
    # Another control: before the scheme, after the host, in the path.
    ("c0-before-scheme", "\x01https://id.example.com", _NOT_A_URL128),
    ("c0-after-host", "https://id.example.com\x01", _HOST_CHARACTER128),
    ("c0-in-path", "https://id.example.com/re\x01alm", _PATH128),
    ("del-in-path", "https://id.example.com/re\x7falm", _PATH128),
    # The grammar's narrowings.
    ("space-in-host", "https://id ex.example.com", _HOST_CHARACTER128),
    ("wildcard", "https://*.example.com", f"{_HOST128} may not be a wildcard"),
    ("bang", "https://d!b.example.com", _HOST_CHARACTER128),
    ("backslash", "https://id.example.com\\realm", _HOST_CHARACTER128),
    ("non-ascii", "https://id\u00e9.example.com", _HOST_CHARACTER128),
    ("ipv6-zone", "https://[fe80::1%25eth0]", _HOST_CHARACTER128),
    (
        "long-label",
        f"https://{'a' * 64}.example.com",
        f"{_HOST128} is longer than a DNS name may be",
    ),
    ("unspecified-v4", "https://0.0.0.0", f"{_HOST128} is an unspecified address"),
    ("unspecified-v6", "https://[::]", f"{_HOST128} is an unspecified address"),
    ("empty-port", "https://id.example.com:", f"{_HOST128} has a port that is not a"),
    ("two-dots", "https://id.example.com..", f"{_HOST128} is not a host name"),
    ("leading-dot", "https://.id.example.com", f"{_HOST128} is not a host name"),
    ("leading-hyphen", "https://-id.example.com", f"{_HOST128} is not a host name"),
    # An empty query or fragment: `urlsplit` reads none, and the discovery URL built
    # after it would put the document's path in a query.
    ("empty-query", "https://id.example.com?", _QUERY128),
    ("empty-fragment", "https://id.example.com#", _QUERY128),
    ("empty-query-after-path", "https://id.example.com/realm?", _QUERY128),
]


@pytest.mark.parametrize(
    ("value", "rule"),
    [pytest.param(value, rule, id=label) for label, value, rule in ISSUERS_REFUSED128],
)
def test_an_issuer_is_judged_as_written(monkeypatch, value, rule):
    """Each accepted by `main` (#128). The issuer's own rule speaks, alone, as a value
    error of the server's, and the refusal quotes nothing of the value: the host
    grammar's sentences name `OIDC_ISSUER's host`, never the host."""
    refused = _refused(monkeypatch, {"OIDC_ISSUER": value})
    (error,) = refused.errors(include_input=False)
    assert error["loc"] == ("oidc_issuer",)
    assert error["msg"].startswith(f"Value error, {rule}"), error["msg"]
    text = FOOTER.sub("", str(refused))
    for stretch in (value, value.strip(), value[:12], value[-8:]):
        if len(stretch.strip()) > 3 and stretch not in ("https://", "http://"):
            assert stretch not in text


#: (label, the value as an operator writes it, the issuer kept, the host httpx fetches
#: from). Ordinary issuers, each accepted before #128 and after it, kept exactly as
#: written, trimmed of ASCII's six whitespace characters at the edges and nothing else.
ISSUERS_KEPT128 = [
    ("bare", "https://id.example.com", "https://id.example.com", "id.example.com"),
    ("trailing-slash", "https://id.example.com/", "https://id.example.com/", "id.example.com"),
    (
        "realm",
        "https://id.example.com/realms/x",
        "https://id.example.com/realms/x",
        "id.example.com",
    ),
    ("upper-case", "HTTPS://ID.Example.COM", "HTTPS://ID.Example.COM", "id.example.com"),
    ("default-port", "https://id.example.com:443", "https://id.example.com:443", "id.example.com"),
    (
        "other-port",
        "https://id.example.com:8443/r",
        "https://id.example.com:8443/r",
        "id.example.com",
    ),
    ("root-dot", "https://id.example.com.", "https://id.example.com.", "id.example.com."),
    ("underscore", "https://my_idp", "https://my_idp", "my_idp"),
    (
        "punycode",
        "https://xn--bcher-kva.example",
        "https://xn--bcher-kva.example",
        "xn--bcher-kva.example",
    ),
    ("ipv4", "https://192.0.2.10/realm", "https://192.0.2.10/realm", "192.0.2.10"),
    ("ipv6", "https://[2001:db8::10]:8443", "https://[2001:db8::10]:8443", "2001:db8::10"),
    ("loopback-name", "http://localhost:8080", "http://localhost:8080", "localhost"),
    ("loopback-v4", "http://127.0.0.1:8080/r", "http://127.0.0.1:8080/r", "127.0.0.1"),
    ("loopback-v6", "http://[::1]:8080", "http://[::1]:8080", "::1"),
    (
        "at-in-path",
        "https://id.example.com/realms/a@example.com",
        "https://id.example.com/realms/a@example.com",
        "id.example.com",
    ),
    # The path is otherwise free: a space in it is the operator's to write (#128).
    (
        "space-in-path",
        "https://id.example.com/re alm",
        "https://id.example.com/re alm",
        "id.example.com",
    ),
    # ASCII's six at the edges are trimmed (#227), a tab, a carriage return and a
    # newline among them, and the trimmed text is what is judged and kept.
    ("tab-before", "\thttps://id.example.com", "https://id.example.com", "id.example.com"),
    (
        "lf-after",
        "https://id.example.com/realm\r\n",
        "https://id.example.com/realm",
        "id.example.com",
    ),
    ("tab-after-slash", "https://id.example.com/\t", "https://id.example.com/", "id.example.com"),
]
_KEPT128 = [
    pytest.param(value, kept, host, id=label) for label, value, kept, host in ISSUERS_KEPT128
]


def _issuer_settings(monkeypatch, value: str) -> Settings:
    for key, setting in {
        **SECRETS,
        **OIDC,
        "OIDC_ISSUER": value,
        "PUBLIC_BASE_URL": "https://serialbox.example",
    }.items():
        monkeypatch.setenv(key, setting)
    return Settings(_env_file=None)


@pytest.mark.parametrize(("value", "kept", "host"), _KEPT128)
def test_an_ordinary_issuer_is_accepted_and_kept_as_written(monkeypatch, value, kept, host):
    assert _issuer_settings(monkeypatch, value).oidc_issuer == kept


@pytest.mark.parametrize(("value", "kept", "host"), _KEPT128)
async def test_the_discovery_url_fetched_is_the_issuer_as_judged(monkeypatch, value, kept, host):
    """The discovery URL is built from exactly the text that was judged and kept (#128):
    the provider fetches `<issuer>/.well-known/openid-configuration` from the host the
    grammar judged, and the document naming that text as its issuer is believed. Read
    from httpx's own request, so the URL compared is the one the transport was handed."""
    import httpx

    from app.services.oidc import OidcProvider

    settings = _issuer_settings(monkeypatch, value)
    fetched: list[httpx.Request] = []

    def provider(request: httpx.Request) -> httpx.Response:
        fetched.append(request)
        endpoint = "https://id.example.com/endpoint"
        return httpx.Response(
            200,
            json={
                "issuer": kept,
                "authorization_endpoint": endpoint,
                "token_endpoint": endpoint,
                "jwks_uri": endpoint,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        oidc = OidcProvider.from_settings(settings, http_client=client)
        assert oidc is not None
        assert oidc.issuer == settings.oidc_issuer == kept
        assert oidc.discovery_url == kept.rstrip("/") + "/.well-known/openid-configuration"
        metadata = await oidc.metadata()
    (request,) = fetched
    assert request.url == httpx.URL(oidc.discovery_url)
    # `raw_host`, the bytes sent: `host` decodes an IDNA name back to Unicode.
    assert request.url.raw_host.decode("ascii") == host
    assert request.url.path.endswith("/.well-known/openid-configuration")
    assert metadata.issuer == kept


#: (label, a value two of the issuer's checks refuse, the sentence of the one that runs
#: first). The checks run in one order: credentials, the port, a query or fragment, plain
#: http off loopback, the host grammar, a control in the path. Each row pairs two checks,
#: so a swap of any two that are next to each other changes a row's sentence (briefed
#: round 1 of #250, finding 3: the swap of the first two changed none of the rows above).
ISSUERS_PRECEDENCE128 = [
    (
        "credentials-before-port",
        "https://user@id.example.com:bad?",
        "OIDC_ISSUER carries no credentials",
    ),
    (
        "credentials-before-query",
        "https://u@id.example.com?x",
        "OIDC_ISSUER carries no credentials",
    ),
    (
        "credentials-before-host",
        "https://u@id.exa\tmple.com",
        "OIDC_ISSUER carries no credentials",
    ),
    (
        "credentials-before-path",
        "https://u@id.example.com/a\x01",
        "OIDC_ISSUER carries no credentials",
    ),
    ("port-before-query", "https://id.example.com:bad?", "OIDC_ISSUER has an invalid port"),
    ("port-before-path", "https://id.example.com:0/a\x01", "OIDC_ISSUER has an invalid port"),
    ("query-before-loopback", "http://id.example.com?", _QUERY128),
    ("query-before-path", "https://id.example.com/re\x01alm?", _QUERY128),
    (
        "loopback-before-host",
        "http://*.example.com",
        "OIDC_ISSUER must be https unless the provider is on loopback",
    ),
    ("host-before-path", "https://id ex.example.com/re\talm", _HOST_CHARACTER128),
    ("wildcard-before-path", "https://*.example.com/a\x01", f"{_HOST128} may not be a wildcard"),
]


@pytest.mark.parametrize(
    ("value", "rule"),
    [pytest.param(value, rule, id=label) for label, value, rule in ISSUERS_PRECEDENCE128],
)
def test_an_issuer_with_two_faults_is_refused_by_the_first_check(monkeypatch, value, rule):
    refused = _refused(monkeypatch, {"OIDC_ISSUER": value})
    (error,) = refused.errors(include_input=False)
    assert error["loc"] == ("oidc_issuer",)
    assert error["msg"].startswith(f"Value error, {rule}"), error["msg"]


@pytest.mark.parametrize(
    "control",
    [pytest.param(chr(n), id=f"x{n:02x}") for n in [*range(0x20), 0x7F]],
)
def test_every_c0_control_and_del_in_the_path_is_refused(monkeypatch, control):
    """All 33, each alone inside a path (briefed round 1 of #250, finding 3: a check
    that missed `\\x1f` passed every row above). NUL cannot be put in the environment,
    so it alone is handed to `Settings` as an argument: the validator is the same."""
    value = f"https://id.example.com/re{control}alm"
    for key, setting in SECRETS.items():
        monkeypatch.setenv(key, setting)
    with pytest.raises(ValidationError) as refused:
        if control == "\x00":
            Settings(_env_file=None, oidc_issuer=value)
        else:
            monkeypatch.setenv("OIDC_ISSUER", value)
            Settings(_env_file=None)
    (error,) = refused.value.errors(include_input=False)
    assert error["loc"] == ("oidc_issuer",)
    assert error["msg"].startswith(f"Value error, {_PATH128}"), error["msg"]


async def _discover128(monkeypatch, configured: str, named: str):
    """The provider's metadata for `configured`, from a document naming `named` as its
    issuer, and the one request it sent."""
    import httpx

    from app.services.oidc import OidcProvider

    settings = _issuer_settings(monkeypatch, configured)
    fetched: list[httpx.Request] = []

    def provider(request: httpx.Request) -> httpx.Response:
        fetched.append(request)
        endpoint = "https://id.example.com/endpoint"
        return httpx.Response(
            200,
            json={
                "issuer": named,
                "authorization_endpoint": endpoint,
                "token_endpoint": endpoint,
                "jwks_uri": endpoint,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        oidc = OidcProvider.from_settings(settings, http_client=client)
        assert oidc is not None
        try:
            return await oidc.metadata(), fetched
        except Exception as exc:
            return exc, fetched


#: (label, the issuer configured, the issuer a document names). Each pair differs only
#: in a way a reader might call the same issuer, and the issuer is compared by string
#: (OpenID Connect Discovery §4.3; #101), so each document is refused.
NEAR_ISSUERS128 = [
    ("gains-a-slash", "https://id.example.com/realm", "https://id.example.com/realm/"),
    ("loses-a-slash", "https://id.example.com/", "https://id.example.com"),
    ("case", "https://id.example.com", "https://ID.example.com"),
    ("default-port", "https://id.example.com", "https://id.example.com:443"),
    ("dot-segments-resolved", "https://id.example.com/a/../b", "https://id.example.com/b"),
]


@pytest.mark.parametrize(
    ("configured", "named"),
    [pytest.param(configured, named, id=label) for label, configured, named in NEAR_ISSUERS128],
)
async def test_a_discovery_document_naming_a_near_issuer_is_refused(monkeypatch, configured, named):
    """Briefed round 1 of #250, finding 3: a comparison after `rstrip("/")` passed every
    test before this one."""
    from app import error_codes
    from app.exceptions import UnavailableError

    outcome, fetched = await _discover128(monkeypatch, configured, named)
    assert len(fetched) == 1
    assert isinstance(outcome, UnavailableError), outcome
    assert outcome.code == error_codes.AUTH_OIDC_PROVIDER_UNAVAILABLE
    assert "does not name OIDC_ISSUER as its issuer" in str(outcome)


async def test_a_dot_segment_is_fetched_resolved_and_compared_as_written(monkeypatch):
    """The issuer keeps a dot segment as written, httpx resolves it in the URL it sends,
    and the document is compared with the text as written: one naming that text is
    believed, one naming the resolved path is refused (the row above). Measured by
    briefed round 1 of #250, after the coverage record."""
    configured = "https://id.example.com/a/../b"
    metadata, (request,) = await _discover128(monkeypatch, configured, configured)
    assert request.url.raw_path == b"/b/.well-known/openid-configuration"
    assert metadata.issuer == configured
