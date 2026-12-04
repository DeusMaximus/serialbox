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
import re
import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

import release_artifacts as release
from app.config import Settings

DB_PASSWORD = "pw-4e1b-9c77-db"
CLIENT_SECRET = "cs-8d20-a5f3-oidc"
SIGNING_KEY = "5f3a" * 16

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


# --- #61: what a startup refusal points at, and what of a value it quotes -------------
#
# A startup refusal is read in `docker compose logs api` by an operator whose instance
# will not start, and that operator may have installed from a release bundle, which
# ships `release.env.example` as `env.example` and has no `.env.example`. So a file a
# refusal names is one a bundle ships, or the one its template says to make. And the
# value a refusal quotes is the operator's own, shown so a typo can be found, but never
# the parts of it that can carry a credential (rule 20).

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
    "host-names-nothing": {"ALLOWED_HOSTS": ":8080"},
    "host-unspecified": {"ALLOWED_HOSTS": "0.0.0.0"},
    "host-not-a-name": {"ALLOWED_HOSTS": "*"},
    "host-wildcard": {"WEB_BIND": "*.home.arpa"},
    "web-port": {"WEB_PORT": "http"},
    "auth-mode": {"AUTH_MODE": "off"},
    "oidc-issuer-not-a-url": {"OIDC_ISSUER": "id.example.com"},
    "oidc-issuer-query": {"OIDC_ISSUER": "https://id.example.com/?realm=x"},
    "oidc-issuer-plain-http": {"OIDC_ISSUER": "http://id.example.com"},
    "signing-key": {"MCP_OAUTH_SIGNING_KEY": SIGNING_KEY[:-1]},
    "redirect-uris": {"MCP_OAUTH_ALLOWED_REDIRECT_URIS": "localhost:*"},
    "allowed-origins-not-an-origin": {"ALLOWED_ORIGINS": "app.example"},
    "allowed-origins-path": {"ALLOWED_ORIGINS": "https://app.example/x"},
    "audit-retention": {"AUDIT_RETENTION_DAYS": "0"},
    "trusted-proxies": {"TRUSTED_PROXIES": "proxy"},
    "oidc-missing": {"AUTH_MODE": "oidc"},
    "oidc-plain-http": {**OIDC, "PUBLIC_BASE_URL": "http://nas.home.arpa:8080"},
}

#: A file named in prose: a dotted name with a configuration file's suffix, `.env`
#: itself included. A quoted value is the operator's, not a pointer, so quotes are
#: cut out before this looks.
FILE_NAME = re.compile(
    r"(?<![\w.-])[\w.-]*\.(?:env|example|ya?ml|conf|template|envsh|toml|ini|cfg|json|md|txt)\b"
)
QUOTED = re.compile(r"'[^']*'")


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
    named = set(FILE_NAME.findall(QUOTED.sub("", text)))
    assert named <= operator_files, f"{label} names {sorted(named - operator_files)}"


def test_the_oidc_refusals_say_where_the_setting_goes(monkeypatch, operator_files):
    """The two refusals #61 found pointing at `.env.example` name the operator's file."""
    for label in ("oidc-missing", "oidc-plain-http"):
        text = str(_refused(monkeypatch, STARTUP_REFUSALS[label]))
        assert "AUTH_MODE=oidc" in text  # the refusal under test spoke
        assert set(FILE_NAME.findall(QUOTED.sub("", text))) == {".env"}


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


#: A credential, placed in each part of a value that can carry one.
WORD = "pw-61c0-a9e4-secret"

#: (label, settings that make it refuse, the setting its message must name). Each
#: setting a refusal quotes, at each place it quotes one, with the credential in its
#: userinfo (a user and a password, a password alone, a user alone), its query and its
#: fragment, and in the shape a host refusal sees (`user:pass@host`, no `//`). Two
#: states of OIDC mode: the issuer refused on its own, and a PUBLIC_BASE_URL that would
#: reach the https refusal. Three places quote a value their setting's earlier checks
#: have already cleared of all three parts, so no row reaches them with one: the
#: PUBLIC_BASE_URL port, the plain-http issuer and the https refusal.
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
    # The host grammar's other three refusals, reached through a bracket: what follows
    # `]` is dropped on the way to the comparable form, and the refusal quotes the entry.
    ("allowed-hosts-names-nothing", {"ALLOWED_HOSTS": f"[]u:{WORD}@app.example"}),
    ("allowed-hosts-unspecified", {"ALLOWED_HOSTS": f"[::]u:{WORD}@app.example"}),
    ("web-bind-wildcard", {"WEB_BIND": f"[*.home.arpa]u:{WORD}@app.example"}),
    ("postgres-host-userinfo", {"POSTGRES_HOST": f"u:{WORD}@db"}),
    ("trusted-proxies-userinfo", {"TRUSTED_PROXIES": f"u:{WORD}@10.0.0.1"}),
    ("web-port-userinfo", {"WEB_PORT": f"u:{WORD}@8080"}),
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


@pytest.mark.parametrize(("label", "overrides"), CREDENTIALS, ids=[c[0] for c in CREDENTIALS])
def test_a_startup_refusal_never_quotes_a_credential(monkeypatch, label, overrides):
    refused = _refused(monkeypatch, overrides)
    text = str(refused)
    (setting,) = (key for key, value in overrides.items() if WORD in value)
    assert setting in text  # the refusal of that setting spoke, not some other one
    assert "Value error" in text  # one of ours, not pydantic's type error
    for stretch in (WORD, WORD[:8], WORD[-8:]):
        assert stretch not in text
    for error in refused.errors(include_input=False):
        assert WORD not in error["msg"]


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("PUBLIC_BASE_URL", "https://:pw@app.example"),
        ("OIDC_ISSUER", "https://u:pw@id.example.com"),
        ("OIDC_ISSUER", "https://:pw@id.example.com"),
        ("ALLOWED_ORIGINS", "https://:pw@app.example"),
        # urlsplit reads host `u` and a path: refused for the `@`, not for a path.
        ("OIDC_ISSUER", "https://u:pa/ss@id.example.com"),
    ],
)
def test_a_url_setting_with_credentials_is_refused(monkeypatch, setting, value):
    """Accepted, a credential in these is printed later: PUBLIC_BASE_URL in the https
    refusal and the setup line, OIDC_ISSUER in the setup line and the HTTP clients'
    records. `parsed.username` is "" for a password alone, which let one through."""
    refused = _refused(monkeypatch, {setting: value})
    assert setting in str(refused)
    assert "credentials" in str(refused) or "bare origin" in str(refused)


@pytest.mark.parametrize(
    ("setting", "value", "shown"),
    [
        ("PUBLIC_BASE_URL", "https://u:pw@App.example:8443", "'https://…@App.example:8443'"),
        ("OIDC_ISSUER", "https://id.example.com/realms/x?k=v#f", "'https://id.example.com/…?…#…'"),
        # A value with an `@` in its path shows only what follows its last `@`.
        ("PUBLIC_BASE_URL", "https://app.example/p@x?q", "'https://…@x?…'"),
        # No scheme: a CIDR keeps its prefix length, which is what its refusal is about.
        ("TRUSTED_PROXIES", "10.0.0.0/33", "(got '10.0.0.0/33')"),
        ("WEB_PORT", "80800", "(got '80800')"),
    ],
)
def test_a_quoted_value_still_shows_what_is_wrong(monkeypatch, setting, value, shown):
    """The operator sees the value: everything but the parts that can carry a credential."""
    assert shown in str(_refused(monkeypatch, {setting: value}))


def test_the_https_refusal_quotes_the_public_base_url_it_refused(monkeypatch):
    """It stands (#61): PUBLIC_BASE_URL reaches it only past its own validator, so it is
    scheme, host and port, the instance's public address, and no part of it a secret."""
    text = str(_refused(monkeypatch, STARTUP_REFUSALS["oidc-plain-http"]))
    assert "must be https (RFC 8414); got 'http://nas.home.arpa:8080'" in text
