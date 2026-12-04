"""The setup token's log line names the address the stack is published on (#75).

An unclaimed instance logs a URL to open. It was `http://localhost:8080/setup` whatever
WEB_PORT said, so a stack published on 8081 pointed its first-run instruction at another
port. The URL is built from configuration alone (rule 22): PUBLIC_BASE_URL when set,
else WEB_PORT on `localhost`, or on WEB_BIND's address when the stack is bound to one
that `localhost` does not reach.

Every case is built from settings the test names: the three keys are cleared from the
environment and no `.env` is read, so a developer's `.env` (or a lane's WEB_PORT) cannot
decide a row. The log line itself is driven through the lifespan in
`test_auth_local.py`, and Compose's half (the api sees the port `web` publishes) in
`test_release_artifacts.py`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.main import _setup_url

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"

#: The settings the URL is built from.
KEYS = ("PUBLIC_BASE_URL", "WEB_PORT", "WEB_BIND")


@pytest.fixture
def settings(monkeypatch):
    """`Settings` from the given values alone: no `.env`, and none of the three keys
    in the environment (pydantic-settings matches names case-insensitively)."""
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)

    def build(**values) -> Settings:
        return Settings(_env_file=None, **values)

    return build


# --- the acceptance list: neither, WEB_PORT, PUBLIC_BASE_URL -------------------------


def test_with_neither_set_the_line_names_port_8080(settings):
    assert _setup_url(settings()) == "http://localhost:8080/setup"


@pytest.mark.parametrize("web_port", [8081, "8081", " 8081 "], ids=["int", "env", "padded"])
def test_with_web_port_8081_the_line_names_8081(settings, web_port):
    assert _setup_url(settings(web_port=web_port)) == "http://localhost:8081/setup"


@pytest.mark.parametrize(
    ("public_base_url", "expected"),
    [
        ("https://serialbox.example", "https://serialbox.example/setup"),
        ("https://serialbox.example/", "https://serialbox.example/setup"),
        # Its own port wins over WEB_PORT: a proxy may publish another one.
        ("http://nas.home.arpa:8080", "http://nas.home.arpa:8080/setup"),
    ],
)
@pytest.mark.parametrize("web_bind", ["127.0.0.1", "192.0.2.10"])
def test_with_public_base_url_set_the_line_names_it(settings, public_base_url, expected, web_bind):
    built = settings(public_base_url=public_base_url, web_port="8081", web_bind=web_bind)
    assert _setup_url(built) == expected


# --- WEB_BIND: which host the line names ----------------------------------------------

#: (WEB_BIND, the host the line names). `localhost` reaches a loopback bind and an
#: unspecified one, which includes loopback; any other bind is the only address the
#: published port answers on, so the line names it.
BIND_HOSTS = [
    ("127.0.0.1", "localhost"),
    ("", "localhost"),
    ("0.0.0.0", "localhost"),
    ("::", "localhost"),
    ("[::]", "localhost"),
    ("::1", "localhost"),
    ("[::1]", "localhost"),
    ("localhost", "localhost"),
    ("192.0.2.10", "192.0.2.10"),
    ("127.0.0.2", "127.0.0.2"),
    ("nas.home.arpa", "nas.home.arpa"),
    ("NAS.home.arpa.", "nas.home.arpa"),
    ("2001:db8::5", "[2001:db8::5]"),
    ("[2001:db8::5]", "[2001:db8::5]"),
]


@pytest.mark.parametrize(
    ("web_bind", "host"), BIND_HOSTS, ids=[bind or "blank" for bind, _ in BIND_HOSTS]
)
@pytest.mark.parametrize("web_port", ["8080", "8081"])
def test_the_line_names_the_bind_address_localhost_cannot_reach(settings, web_bind, host, web_port):
    built = settings(web_bind=web_bind, web_port=web_port)
    assert _setup_url(built) == f"http://{host}:{web_port}/setup"


# --- WEB_PORT's values ----------------------------------------------------------------


@pytest.mark.parametrize("blank", ["", "   ", None], ids=["empty", "whitespace", "none"])
def test_a_blank_web_port_is_compose_s_default(settings, blank):
    # Compose reads `WEB_PORT=` as unset and publishes 8080; the API must not refuse
    # to start on a line Compose accepts.
    assert settings(web_port=blank).web_port == 8080


@pytest.mark.parametrize("port", ["1", "65535"])
def test_web_port_accepts_the_whole_port_range(settings, port):
    assert settings(web_port=port).web_port == int(port)


@pytest.mark.parametrize("port", ["0", "65536", "-1", "80a", "8080.0", "0x1f90", "٨٠٨٠"])
def test_a_web_port_that_is_not_a_port_is_refused_naming_it(settings, port):
    with pytest.raises(ValidationError) as refused:
        settings(web_port=port)
    [error] = refused.value.errors(include_input=False)
    assert error["loc"] == ("web_port",)
    assert "WEB_PORT is a port number from 1 to 65535" in error["msg"]


# --- one default, stated twice ---------------------------------------------------------


def test_the_defaults_are_compose_s():
    """Compose publishes `${WEB_BIND:-127.0.0.1}:${WEB_PORT:-8080}` and hands the api the
    same two: a WEB_PORT left out of `.env` must mean the same port to both."""
    text = COMPOSE.read_text()
    port_defaults = re.findall(r"\$\{WEB_PORT:-([^}]*)\}", text)
    bind_defaults = re.findall(r"\$\{WEB_BIND:-([^}]*)\}", text)
    # The published port and the api's environment, and for WEB_BIND also web's.
    assert port_defaults == ["8080", "8080"]
    assert bind_defaults == ["127.0.0.1", "127.0.0.1", "127.0.0.1"]
    built = Settings.model_fields
    assert built["web_port"].default == 8080
    assert built["web_bind"].default == "127.0.0.1"
