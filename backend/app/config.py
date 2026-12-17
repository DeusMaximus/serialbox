import re
import sys
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from ipaddress import IPv6Address, IPv6Network, ip_network
from pathlib import Path
from urllib.parse import SplitResult, urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.hostnames import (
    LOOPBACK_HOSTS,
    PORT_RULE,
    database_host_error,
    is_loopback_host,
    is_port,
    is_unspecified_host,
    normalize_host,
    validate_host_pattern,
)
from app.models.enums import AuthMode

#: The two authentication modes (upstream §5.4): a password held here, or an identity a
#: configured OpenID Connect provider asserts. Never a third, "off" one (upstream §5.6).
AUTH_MODES = tuple(mode.value for mode in AuthMode)

#: The hosts the MCP SDK admits as a plain-http OAuth issuer (RFC 8414 wants
#: https; `mcp.server.auth.routes.validate_issuer_url` excepts exactly these).
#: Mirrored here so the settings validator refuses at start what the SDK would
#: refuse at app build, naming the setting.
MCP_OAUTH_PLAIN_HTTP_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1"})

#: The port the stack publishes when WEB_PORT is unset or blank: Compose's own
#: default (`${WEB_PORT:-8080}` in docker-compose.yml), which a test holds equal.
DEFAULT_WEB_PORT = 8080


#: The whitespace a TRUSTED_PROXIES entry is trimmed of: ASCII's six, which the web
#: image's startup script names byte by byte whatever its locale (#111). `str.strip()`
#: would also take a no-break space or a separator control, which the script cannot
#: see as whitespace, and the two would judge and number the entries apart. Every
#: setting that trims its text trims this set: a count of days (#211), WEB_PORT and
#: POSTGRES_PORT (#221), and AUTH_MODE, OIDC_ISSUER, MCP_OAUTH_SIGNING_KEY and every
#: list `split_csv` reads (#227) among them.
_ASCII_SPACE = " \t\n\r\x0b\x0c"


def split_csv(value: str) -> list[str]:
    """A comma-separated setting as its non-empty entries, each trimmed of ASCII's six
    whitespace characters (`_ASCII_SPACE`) and nothing else (#227). An entry that is empty
    once trimmed is skipped and not counted. ALLOWED_ORIGINS' and
    MCP_OAUTH_ALLOWED_REDIRECT_URIS' validators judge the entries this returns and every
    reader of the two uses them, so what was judged is what is matched; an entry with
    any other space at an edge is refused (`_space_at_an_edge`)."""
    texts = (text.strip(_ASCII_SPACE) for text in value.split(","))
    return [text for text in texts if text]


def _space_at_an_edge(text: str) -> bool:
    """Whether `text`, already trimmed of ASCII's six, still begins or ends with a
    character `str.strip()` removes: a no-break space, Unicode's spaces, NEL or a
    `\\x1c`–`\\x1f` separator (#227). A setting refuses such a text in its own sentence
    rather than read it as the text without it, as no other setting does."""
    return text != text.strip()


#: A TRUSTED_PROXIES entry's spelling (#111): an address in the characters addresses
#: are written in, then optionally `/` and a prefix length in decimal with no leading
#: zero. `ip_network` judges the address and the prefix's range. It also reads a
#: netmask or a host mask after the slash, which nginx takes for a host name and quotes
#: in its own error, and a zone after `%`, which nginx reads only when the interface
#: exists in its container and otherwise quotes the same way: a zone is refused
#: whatever the interface. Both read a prefix with leading zeros (`/08`); it is
#: refused so that the script's grammar stays one decimal spelling per prefix. The web
#: image's startup script (`frontend/nginx/15-serialbox-server-names.envsh`) judges
#: each entry by this grammar before it renders it, and `tests/test_ingress.py` holds
#: the two equal over one corpus.
_TRUSTED_PROXY_SHAPE = re.compile(r"[0-9A-Fa-f.:]+(?:/(?:0|[1-9][0-9]*))?")

#: The limited broadcast address in its dotted spelling, refused as a TRUSTED_PROXIES
#: entry or as an IPv6 address's tail, with or without a prefix (#111): nginx's IPv4
#: parser returns it for a failure, so with a prefix nginx reads it as a host name, and
#: no proxy sends from it. A hex spelling (`::ffff:ffff:ffff`) is read by both.
_LIMITED_BROADCAST = "255.255.255.255"

#: IPv4-mapped IPv6 space (#117). nginx and the API read a mapped address
#: (`::ffff:a.b.c.d`, in any spelling) as its IPv4 address and test it against the IPv4
#: networks alone, so an IPv6 network inside this space would trust no proxy at all: the
#: operator meant the IPv4 network. Such an entry is refused at start, by `Settings` and
#: by the web image's startup script, in one sentence. A wider IPv6 network that holds
#: this space (`::/0`) is accepted, and trusts only native IPv6 proxies.
IPV4_MAPPED_SPACE = IPv6Network("::ffff:0:0/96")

#: AUDIT_RETENTION_DAYS's rule (#154): a count `counts_back_from_now` accepts. Each
#: retention pass prunes what is older than `days` ago (`prune_retained`), so a count the
#: calendar cannot go back would fail every pass and prune nothing, with the API up. The
#: bound is the calendar's on the day of the start, as the host-side `prune-audit
#: --older-than-days` takes it (#119), judged by the same predicate (#201).
#:
#: The check holds at every pass only on a clock that does not go back, and a wall clock
#: can be corrected backward. A count accepted at the start, no further from the
#: calendar's bound than the clock is then moved back, is one the clock no longer counts
#: back at the next pass: that pass fails, prunes nothing, writes no row and is logged as
#: "audit retention pass failed", which names no count. The pass after it, a day on, runs
#: again, and prunes once the clock counts back that far again. Nothing at runtime
#: handles a clock stepped back: only a count near the calendar's first day meets it.
_RETENTION_REFUSAL = (
    "AUDIT_RETENTION_DAYS must be a whole number of days, at least 1, "
    "and no more days than the calendar goes back"
)
#: AUDIT_RETENTION_DAYS's spelling (#211): a text `days_written` cannot read.
_RETENTION_SPELLING = "AUDIT_RETENTION_DAYS must be a whole number of days in the digits 0 to 9"

#: A count of days as it is written (#211): the ASCII decimal digits and nothing else.
_DAY_DIGITS = re.compile(r"[0-9]+")
#: The most digits, leading zeros aside, `days_written` hands `int()`: the length `int()`
#: converts whatever limit the interpreter is given (`PYTHONINTMAXSTRDIGITS` cannot be set
#: below it), and far past every count `counts_back_from_now` accepts.
_MOST_DAY_DIGITS = sys.int_info.str_digits_check_threshold
_MAPPED_REFUSAL = (
    "TRUSTED_PROXIES entry {n} is an IPv4-mapped IPv6 network, which trusts no proxy: "
    "write the IPv4 network it maps"
)


def counts_back_from_now(days: int) -> bool:
    """Whether `days` is a count of days the clock can count back from now: at least 1,
    and no more days than the calendar goes back from today in UTC, the clock every
    prune counts back on (`prune_retained`, `prune-audit`). The one predicate both
    `AUDIT_RETENTION_DAYS` and `prune-audit --older-than-days` judge a count by (#201),
    once `days_written` has read it (#211): each keeps its own sentence. `timedelta`'s
    refusal quotes the number and `datetime`'s says what it could not reach, so neither
    leaves here."""
    if days < 1:
        return False
    try:
        datetime.now(UTC) - timedelta(days=days)
    except OverflowError:
        return False
    return True


def days_written(text: str) -> int | None:
    """The count of days `text` writes, or None when it writes none: ASCII decimal digits
    alone, leading zeros counted as written, between optional ASCII whitespace (the six
    `_ASCII_SPACE` names). The one grammar `AUDIT_RETENTION_DAYS` and `prune-audit
    --older-than-days` read a count in (#211), each refusing in its own sentence, before
    either judges it by `counts_back_from_now`. `int()` would also read a sign, an
    underscore, any script's digits and Unicode's whitespace, and pydantic `30.0`.

    The digits are converted here, never by `int()` on the text, and every count of up to
    `_MOST_DAY_DIGITS` digits, leading zeros aside, is read exactly. A longer one is read
    as the first count past what `timedelta` holds, which the predicate refuses as it
    refuses any such count, so `int()` never reads a length past its own limit and never
    says what it could not read."""
    digits = text.strip(_ASCII_SPACE)
    if not _DAY_DIGITS.fullmatch(digits):
        return None
    significant = digits.lstrip("0") or "0"
    if len(significant) > _MOST_DAY_DIGITS:
        return timedelta.max.days + 1
    return int(significant)


def trusted_proxy_entries(value: str) -> list[str]:
    """TRUSTED_PROXIES as its non-empty entries, each trimmed of ASCII whitespace. An
    entry that is empty once trimmed is skipped and not counted, by the script too."""
    trimmed = (entry.strip(_ASCII_SPACE) for entry in value.split(","))
    return [entry for entry in trimmed if entry]


def allowed_host_entries(value: str) -> list[str]:
    """ALLOWED_HOSTS as its entries, split and trimmed as TRUSTED_PROXIES' are (#110): the
    web image's startup script splits it on commas alone and trims ASCII's whitespace,
    so the two number the entries alike and see the same text in each."""
    return trusted_proxy_entries(value)


#: The one database driver the image ships (#110): the async engine needs an async
#: driver, and asyncpg is the only one installed. The suite, Alembic and CI all use it.
#: Any other name reaches SQLAlchemy's plugin loader, whose refusal quotes it whole.
DATABASE_DRIVER = "postgresql+asyncpg"

#: The standard Postgres TCP port, supplied when DATABASE_URL omits one so neither
#: SQLAlchemy nor asyncpg falls back to ambient PGPORT (#132).
DEFAULT_POSTGRES_PORT = 5432

#: The query parameters DATABASE_URL admits, each with its exact allowed values (#132).
#: Every admitted parameter means the same thing to SQLAlchemy's asyncpg dialect (the
#: engine and Alembic) and to the MCP OAuth state store (`asyncpg_dsn` maps `ssl` to
#: `sslmode`, and `target_session_attrs` is native to both).
DATABASE_URL_QUERY_PARAMS: dict[str, tuple[str, ...]] = {
    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),
    "target_session_attrs": (
        "any",
        "primary",
        "standby",
        "prefer-standby",
        "read-write",
        "read-only",
    ),
}


def _origin_authority(value: str) -> str | None:
    """The text between an http(s) origin's `scheme://` and its end, as it was written,
    or None when the value does not start with one (#110). `urlsplit` drops a tab, a
    carriage return and a newline anywhere and C0 controls in front before it parses,
    so the host it reports is not always the text the operator wrote, nor the text the
    web image's startup script reads: the host grammar judges the authority as written."""
    scheme, separator, rest = value.partition("://")
    if not separator or not scheme.isascii() or scheme.lower() not in ("http", "https"):
        return None
    return rest.rstrip("/")


def _url_authority(value: str) -> str | None:
    """An http(s) URL's authority as it was written (#128): `_origin_authority`'s text up
    to the first `/`, `?` or `#`, where a path, a query or a fragment begins, or None when
    the value does not start with `http://` or `https://`. An issuer may have a path, so
    the host grammar is handed the authority alone, never `urlsplit`'s reading of it."""
    rest = _origin_authority(value)
    return None if rest is None else re.split(r"[/?#]", rest, maxsplit=1)[0]


#: What no URL the server fetches may hold (#128): ASCII's controls, a tab, a carriage
#: return and a newline among them, and DEL. httpx refuses each in any part of a URL, so
#: an issuer whose path held one was accepted at start and its discovery document could
#: never be fetched; and `urlsplit` drops a tab, a carriage return and a newline anywhere.
_URL_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


#: WEB_PORT's one refusal, for every way its value fails (#61), and POSTGRES_PORT's (#127).
_WEB_PORT_RULE = f"WEB_PORT is a port {PORT_RULE}"
_POSTGRES_PORT_RULE = f"POSTGRES_PORT is a port {PORT_RULE}"


def _port_number(text: str, rule: str) -> int:
    """A port setting's number, or a `ValueError` stating `rule` (#127): the setting holds
    a port as the host grammar spells one (`is_port`), so Compose, which reads the same
    key, and the API read one number. Checked before `int()` reads the digits, so its own
    refusal past 4,300 digits, which quotes their count, is never reached."""
    if not is_port(text):
        raise ValueError(rule)
    return int(text)


def _url(value: str, where: str) -> SplitResult:
    """`urlsplit`, its own refusal translated (#61). Its message can hold the text it
    was given (`'…' does not appear to be an IPv4 or IPv6 address`, a netloc that NFKC
    changes), so the refusal names the setting and the rule, nothing of the value, and
    is not chained to the parser's: a traceback prints a cause's message."""
    try:
        return urlsplit(value)
    except ValueError:
        raise ValueError(f"{where} is not a URL that can be read") from None


def _url_port(parsed: SplitResult) -> str:
    """A URL's port as written, the text `.port` converts: after the last `@`, after a
    closing bracket when the authority has an opening one, after the first colon of
    what is left. Empty when there is none. `urlsplit`'s own reading, spelled out:
    `.port` gives only the number, and its message quotes a port it cannot read."""
    _, _, hostinfo = parsed.netloc.rpartition("@")
    _, bracket, bracketed = hostinfo.partition("[")
    _, _, port = (bracketed.partition("]")[2] if bracket else hostinfo).partition(":")
    return port


def _port_is_valid(parsed: SplitResult) -> bool:
    """Whether a URL's port is absent or a port as every setting spells one (#127): at
    most five digits as written, valued 1 to 65535, so every reader that calls `.port`
    on it can read it. `.port` itself is never called: its message quotes the port."""
    port = _url_port(parsed)
    return not port or is_port(port)


#: SQLAlchemy's own pattern for a URL's authority (`sqlalchemy.engine.url._parse_url`),
#: as far as the port: the host text (with brackets when bracketed, #129) and the port
#: text `make_url` hands to `int()`, which reads a sign, an underscore, a space and any
#: script's digits, and any count of leading zeros (#127).
_DATABASE_URL_PORT = re.compile(
    r"""
        [\w\+]+://
        (?:[^:/]*(?::[^@]*)?@)?
        (?:
            (?P<host>\[[^/\?]+\]|[^/:\?]+)?
            (?::(?P<port>[^/\?]*))?
        )?
    """,
    re.X,
)


def _redirect_pattern_port(netloc: str) -> str | None:
    """A redirect pattern's port as FastMCP's matcher reads it
    (`fastmcp.server.auth.redirect_validation._parse_host_port`): after the last `@`,
    after the closing bracket of a bracketed host, else after the last colon. None when
    there is none. FastMCP compares it as text, `*` alone matching any port."""
    hostinfo = netloc.split("@")[-1]
    if hostinfo.startswith("["):
        end = hostinfo.find("]")
        if end == -1:
            return None
        rest = hostinfo[end + 1 :]
        return rest[1:] if rest.startswith(":") else None
    return hostinfo.rsplit(":", 1)[1] if ":" in hostinfo else None


def _database_host(value: str) -> str:
    """POSTGRES_HOST as the bare host `URL.create` takes (upstream #299).

    The renderer brackets an IPv6 literal itself, so one written the URL way,
    `[::1]`, is unwrapped first or it would come out `[[::1]]`. A zone id
    (`fe80::1%eth0`) stays raw: SQLAlchemy never percent-decodes a host, and its
    asyncpg dialect hands the text to the resolver as it stands, so RFC 6874's
    `%25` would parse and then fail to resolve. A colon anywhere else is refused:
    the port is POSTGRES_PORT, and `db:5433` would otherwise be bracketed as an
    address and fail at the resolver, far from the setting that caused it."""
    bracketed = value.startswith("[") and value.endswith("]")
    host = value[1:-1] if bracketed else value
    # Brackets hold an IPv6 address and nothing else (#110): `[999]` named no address,
    # and went to the resolver as the name `999`.
    if bracketed or "[" in host or "]" in host:
        try:
            IPv6Address(host)
        except ValueError:
            raise ValueError(
                "POSTGRES_HOST holds brackets around something other than an IPv6 address"
            ) from None
    if ":" in host:
        try:
            IPv6Address(host)
        except ValueError:
            raise ValueError(
                "POSTGRES_HOST is a host name or an IP address, without a port — the "
                "port is POSTGRES_PORT"
            ) from None
    if error := database_host_error(value):
        raise ValueError(f"POSTGRES_HOST {error}. Fix POSTGRES_HOST in .env.")
    return host


def _database_name(value: str) -> str:
    """POSTGRES_DB as a database name that cannot inject a query string into the
    assembled URL (#132). SQLAlchemy's `URL.render_as_string` does not percent-encode
    the database path, so a `?` in POSTGRES_DB reaches `make_url` as a query string
    and bypasses `_validate_database_url`."""
    if "?" in value:
        raise ValueError(
            "POSTGRES_DB may not contain '?' — query options belong in DATABASE_URL, "
            "not POSTGRES_DB. Fix POSTGRES_DB in .env."
        )
    return value


def _validate_database_url_query(rest: str) -> None:
    """Judge DATABASE_URL's raw query string against `DATABASE_URL_QUERY_PARAMS` (#132).

    Judged on the raw substring after `?` rather than SQLAlchemy's `url.query`:
    `make_url` drops empty/valueless fields (`?ssl=`, `?placeholder-key`), percent-decodes
    names and values, and stops at a newline. An unlisted or malformed parameter is refused
    by its 1-based position (never by its name, which is operator text); a repeated or
    invalid listed parameter is refused by its declared name, quoting nothing (rule 20)."""
    _, has_query, raw_query = rest.partition("?")
    if not has_query:
        return
    seen: set[str] = set()
    for position, part in enumerate(raw_query.split("&"), start=1):
        name, has_eq, param_value = part.partition("=")
        if not has_eq or not name:
            raise ValueError(
                f"DATABASE_URL query parameter {position} is not a name=value pair. "
                "Fix DATABASE_URL in .env."
            )
        allowed_values = DATABASE_URL_QUERY_PARAMS.get(name)
        if allowed_values is None:
            allowed_names = ", ".join(DATABASE_URL_QUERY_PARAMS)
            raise ValueError(
                f"DATABASE_URL query parameter {position} is not supported — "
                f"allowed query parameters are {allowed_names}. Fix DATABASE_URL in .env."
            )
        if name in seen:
            raise ValueError(
                f"DATABASE_URL query parameter {name} may only appear once. "
                "Fix DATABASE_URL in .env."
            )
        seen.add(name)
        if param_value not in allowed_values:
            choices = ", ".join(allowed_values)
            raise ValueError(
                f"DATABASE_URL query parameter {name} must be one of {choices}. "
                "Fix DATABASE_URL in .env."
            )


# Anchored on this file, not the working directory: `uv run uvicorn` from
# backend/ and `pytest` from the repo root must resolve the same config.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent

# The repo-root .env is the one file to edit — docker compose reads it too, so
# the database credentials are stated once. backend/.env is an optional
# override for anything backend-specific; later files win. Missing files are
# ignored, which is what happens in a container where config arrives as real
# environment variables.
_ENV_FILES = (_REPO_ROOT / ".env", _BACKEND_DIR / ".env")


class Settings(BaseSettings):
    # hide_input_in_errors: a refusal's text is the container log, and pydantic's
    # `input_value=` echoed the whole input (secrets from .env included) for a
    # model validator, and the value itself for a field one (upstream #301, rule 14).
    # Every message below names its setting, its rule and, in a list, the entry's
    # position, and quotes nothing of the value: text cannot tell a key pasted onto
    # the wrong line from a typo (#61). A parser's own message is never kept.
    # It covers str() and repr() only: a Settings ValidationError's `.errors()`
    # still carries `input`, so never log one without `include_input=False`. str() is
    # what `migrate` prints and what the api's own start writes (#149).
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES, extra="ignore", hide_input_in_errors=True
    )

    # Shared with the docker-compose db service (upstream §8).
    postgres_user: str = "serialbox"
    postgres_password: str = "serialbox"
    postgres_db: str = "serialbox"
    # Where the API reaches Postgres: the host port mapped by compose in dev,
    # the service name inside the compose network once the API is containerised.
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432

    # Left empty, this is assembled from the POSTGRES_* values above so the
    # password lives in exactly one place. Set DATABASE_URL explicitly to point
    # at an external Postgres or to override the assembled DSN wholesale.
    database_url: str = ""

    # "null" disables connection pooling; used by the test suite where each test
    # runs in its own event loop and pooled connections would cross loops.
    database_pool: str = "default"

    # --- Ingress identity (upstream §5.6, M6-1 / upstream #186) ----------------------------------
    # The instance's own address, as a browser reaches it: scheme, host and port,
    # nothing after. It is never derived from Host or X-Forwarded-* (upstream §5.6, proxy
    # trust). Its host joins the Host allowlist and its origin the Origin
    # allowlist — behind TLS the app sees plain http on the socket while the
    # browser sends https://…, and this entry is what lets that match. Empty
    # means the loopback install: http://localhost:<WEB_PORT>, which the loopback
    # rules already cover, so nothing extra is listed. (Or WEB_BIND's address when
    # the stack is bound to one that names something: see `published_base_url`.)
    public_base_url: str = ""
    # Comma-separated host names the instance may be reached by, on top of the
    # loopback names, PUBLIC_BASE_URL's host and WEB_BIND. Ports are ignored
    # (the Host header's port is not identity). `*.example.home.arpa` wildcards are
    # accepted; a bare `*` is not — an allowlist of everything is the DNS-
    # rebinding hole the setting exists to close. A Host outside the list is 421.
    allowed_hosts: str = ""
    # Comma-separated browser origins (scheme://host[:port]) trusted on unsafe
    # methods beyond the three-way rule (listed, loopback-to-loopback, or equal
    # to the request's own origin). Only needed for a non-canonical alias
    # reached over a scheme the app does not see. A miss is 403.
    allowed_origins: str = ""
    # Comma-separated IPs or CIDRs whose X-Forwarded-For is believed for the
    # *client address* (rate limiting and audit). Never for the
    # app's identity, never for the raw peer `/readyz` reads. Empty: ignored.
    trusted_proxies: str = ""
    # Audit rows older than this many days are pruned automatically, once at
    # start and daily after (upstream #221 item 3). Unset: kept until the host-side
    # `prune-audit` command runs — the pre-#221 behaviour. At least 1, and no more days
    # than the calendar goes back on the day of the start (#154), written in ASCII digits
    # (#211).
    audit_retention_days: int | None = None
    # Internal compose contract: the API port is unpublished and the bundled
    # nginx overwrites X-Serialbox-Client-Address with the client address it
    # resolved. Every peer on that private Compose network is inside this trust
    # boundary; never set by users, and source-run deployments leave it false.
    serialbox_bundled_ingress: bool = False
    # The interface the published port binds to (compose reads the same key).
    # A non-loopback bind address is a name the instance answers to, so it joins
    # the Host allowlist; 0.0.0.0 and :: are unspecified and add nothing.
    web_bind: str = "127.0.0.1"
    # The published port (compose reads the same key, defaulting to the same 8080).
    # Read for one thing: the address the setup-token log line names when
    # PUBLIC_BASE_URL is unset (#75). It is never identity: the Host guard ignores
    # ports, and nothing here is derived from a request.
    web_port: int = DEFAULT_WEB_PORT

    # --- Authentication mode (upstream §5.4–upstream §5.6, M6-6 / upstream #191)
    # ---------------------------
    # `local` (the default): the first administrator claims the instance with the
    # setup token and a password. `oidc`: principals sign in at an OpenID Connect
    # provider and are bound to the stable (issuer, subject) it asserts; no
    # password exists. The two are mutually exclusive and the switch is this
    # setting — an explicit operator action, never a fallback. Env-only, never
    # a settings row (upstream §5.6, route bypass): the Settings page cannot change it.
    auth_mode: str = "local"
    # OIDC mode only. The issuer URL exactly as the provider's discovery document
    # states it (`https://id.example.com`, `https://keycloak.example/realms/x`);
    # the document is fetched from `<issuer>/.well-known/openid-configuration`
    # and refused if its `issuer` differs. https, unless the host is loopback.
    oidc_issuer: str = ""
    # The client registered with the provider. Its authorised redirect URI must
    # be `<PUBLIC_BASE_URL>/api/auth/oidc/callback`, so PUBLIC_BASE_URL is
    # required in this mode — the callback is built from it, never from Host.
    oidc_client_id: str = ""
    oidc_client_secret: str = ""

    # --- MCP OAuth (upstream §5.5 family 8, upstream §5.6; M6-7 / upstream #192)
    # ------------------------------
    # OIDC mode only, and required there: the key that signs the access and
    # refresh tokens the MCP OAuth proxy issues to clients, and from which the
    # key encrypting the proxy's state rows (`mcp_oauth_state`) is derived.
    # 32 random bytes as 64 hex characters (`openssl rand -hex 32`). Installation
    # identity beside PUBLIC_BASE_URL: rotating it invalidates every MCP link
    # (clients re-authorise; data, sessions and access tokens are untouched).
    # Explicit rather than derived from OIDC_CLIENT_SECRET, so rotating the
    # provider's secret does not silently start an empty state store.
    mcp_oauth_signing_key: str = ""
    # Optional, OIDC mode. Comma-separated redirect-URI patterns a dynamically
    # registered MCP client may register (`http://localhost:*`,
    # `https://*.example.com/*`). It NARROWS registration and never replaces the
    # registration binding: a client is still sent only to a URI it registered.
    # When set it applies to EVERY client kind (FastMCP re-checks it at the
    # callback, where the kind is no longer known), so it must also admit the
    # callbacks of the CIMD clients in use — Claude web, ChatGPT web — whose
    # binding is otherwise their published metadata document. Empty: any safe
    # URI may be registered, and the registration is the binding.
    mcp_oauth_allowed_redirect_uris: str = ""

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: str) -> str:
        # ASCII's whitespace alone, as the web image's startup script trims it (#110).
        value = value.strip(_ASCII_SPACE).rstrip("/")
        if not value:
            return ""
        parsed = _url(value, "PUBLIC_BASE_URL")
        authority = _origin_authority(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or authority is None:
            raise ValueError(
                "PUBLIC_BASE_URL must be an absolute http:// or https:// URL with a host"
            )
        # Any `@` in the authority is credentials: `parsed.username` is "" for a password
        # alone (`https://:secret@host`), which let one through (#61).
        if parsed.path or parsed.query or parsed.fragment or "@" in parsed.netloc:
            raise ValueError(
                "PUBLIC_BASE_URL is scheme, host and port only — no path, query, "
                "fragment or credentials"
            )
        if not _port_is_valid(parsed):
            raise ValueError("PUBLIC_BASE_URL has an invalid port")
        # The host joins the allowlist, so it obeys the allowlist grammar — a
        # `*` here would otherwise admit every Host (upstream PR #196 review, P3-1). The
        # authority as written is judged, port and all, not `parsed.hostname` (#110).
        validate_host_pattern(
            authority, where="PUBLIC_BASE_URL's host", allow_wildcard=False, in_url=True
        )
        return value

    @field_validator("allowed_hosts")
    @classmethod
    def _validate_allowed_hosts(cls, value: str) -> str:
        # Judged whole, and then on the normalised form the guard matches: `*:8080` loses
        # its port on the way to matching and becomes `*` (PR upstream #196 review, P3-1),
        # and `u:pw@x.home.arpa` became `u` (#110). `*.example.home.arpa` is the one
        # accepted wildcard.
        for n, entry in enumerate(allowed_host_entries(value), start=1):
            validate_host_pattern(entry, where=f"ALLOWED_HOSTS entry {n}", allow_wildcard=True)
        return value

    @field_validator("web_bind")
    @classmethod
    def _validate_web_bind(cls, value: str) -> str:
        # Also a name the instance answers to, so the same grammar; the
        # unspecified addresses are the exception — they bind everything and
        # name nothing. ASCII's whitespace alone, as the startup script trims it (#110).
        value = value.strip(_ASCII_SPACE)
        if value in ("", "0.0.0.0", "::", "[::]"):
            return value
        validate_host_pattern(value, where="WEB_BIND", allow_wildcard=False)
        return value

    @field_validator("web_port", mode="before")
    @classmethod
    def _validate_web_port(cls, value: object) -> int:
        # Compose reads `WEB_PORT=` (blank) as unset and publishes its default,
        # so the API does too rather than refusing a line Compose accepts. Blank is
        # ASCII's whitespace alone (#221): a value of Unicode space reaches the API
        # only where `.env` quotes it or the environment holds it, and Compose refuses
        # it there as a port, so the API refuses it too, in the port's sentence.
        text = str(value).strip(_ASCII_SPACE) if value is not None else ""
        if not text:
            return DEFAULT_WEB_PORT
        return _port_number(text, _WEB_PORT_RULE)

    @field_validator("postgres_port", mode="before")
    @classmethod
    def _validate_postgres_port(cls, value: object) -> int:
        # A port as every other setting spells one (#127): pydantic's own conversion
        # read any count of leading zeros and any number at all. Trimmed of ASCII's
        # whitespace alone, as every setting is (#221).
        text = str(value).strip(_ASCII_SPACE) if value is not None else ""
        return _port_number(text, _POSTGRES_PORT_RULE)

    @field_validator("auth_mode")
    @classmethod
    def _validate_auth_mode(cls, value: str) -> str:
        # ASCII's whitespace alone, as every setting is trimmed (#227): any other space
        # leaves a text that is no mode.
        mode = value.strip(_ASCII_SPACE).lower()
        if mode not in AUTH_MODES:
            raise ValueError(f"AUTH_MODE must be one of {', '.join(AUTH_MODES)}")
        return mode

    @field_validator("oidc_issuer")
    @classmethod
    def _validate_oidc_issuer(cls, value: str) -> str:
        # ASCII's whitespace alone, as every setting is trimmed (#227). Any other space
        # at an edge is refused, not dropped: alone it is no blank.
        value = value.strip(_ASCII_SPACE)
        if not value:
            return value
        refusal = "OIDC_ISSUER must be an absolute http:// or https:// URL"
        if _space_at_an_edge(value):
            raise ValueError(refusal)
        parsed = _url(value, "OIDC_ISSUER")
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError(refusal)
        # An issuer is scheme, host, port and path (OpenID Connect Discovery §4.3), and
        # a path may hold an `@` (RFC 3986 §3.3). Credentials in the authority would be
        # fetched with and printed in the setup line (#61). A password with an unencoded
        # `/` reads as a host and a port (`https://u:pa/ss@…` is host `u`, port `pa`),
        # which the port check refuses; `?` and `#` read as a query and a fragment.
        if "@" in parsed.netloc:
            raise ValueError("OIDC_ISSUER carries no credentials")
        if not _port_is_valid(parsed):
            raise ValueError("OIDC_ISSUER has an invalid port")
        # An empty one too (#128): `https://id.example.com?` has no query to `urlsplit`,
        # and the discovery URL built from it (`…?/.well-known/…`) puts the document's
        # path in a query.
        if "?" in value or "#" in value:
            raise ValueError("OIDC_ISSUER carries no query or fragment")
        if parsed.scheme == "http" and not is_loopback_host(parsed.hostname):
            raise ValueError("OIDC_ISSUER must be https unless the provider is on loopback")
        # The value as written is what is kept, compared by string with every stored
        # binding and the provider's own document (#101), and fetched: so the scheme, the
        # host and the path are judged as written, after #61's refusals, whose sentences
        # and order are unchanged (#128). `urlsplit` drops a tab, a carriage return and a
        # newline anywhere and the controls in front of the scheme before it reads, so
        # the host it reports, and the scheme, are not always the text that was written.
        authority = _url_authority(value)
        if authority is None:
            raise ValueError(refusal)
        validate_host_pattern(
            authority, where="OIDC_ISSUER's host", allow_wildcard=False, in_url=True
        )
        # What is left of a control is in the path, which is otherwise free (#128).
        if _URL_CONTROL.search(value):
            raise ValueError(
                "OIDC_ISSUER's path holds a control character (a tab or a line break among "
                "them), which no URL carries"
            )
        return value

    @field_validator("mcp_oauth_signing_key")
    @classmethod
    def _validate_mcp_oauth_signing_key(cls, value: str) -> str:
        # ASCII's whitespace alone, as every setting is trimmed (#227): any other space
        # leaves a text that is no key, and a pasted stray character is never dropped.
        value = value.strip(_ASCII_SPACE).lower()
        if not value:
            return ""
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError(
                "MCP_OAUTH_SIGNING_KEY must be 32 random bytes as 64 hex characters "
                "(`openssl rand -hex 32`)"
            )
        return value

    @field_validator("mcp_oauth_allowed_redirect_uris")
    @classmethod
    def _validate_mcp_oauth_allowed_redirect_uris(cls, value: str) -> str:
        for n, entry in enumerate(split_csv(value), start=1):
            where = f"MCP_OAUTH_ALLOWED_REDIRECT_URIS entry {n}"
            refusal = f"{where} is not an http(s) URI pattern"
            # Any space but ASCII's at an edge is refused, not dropped (#227).
            if _space_at_an_edge(entry):
                raise ValueError(refusal)
            parsed = _url(entry, where)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(refusal)
            # Any `@` in the authority is credentials, as in ALLOWED_ORIGINS (#110). The
            # pattern is never sent anywhere, but it is the operator's configuration, and
            # a password in it is a password kept in the open.
            if "@" in parsed.netloc:
                raise ValueError(f"{where} carries no credentials")
            # A literal port is a port as every setting spells one (#127); `*` is any.
            port = _redirect_pattern_port(parsed.netloc)
            if port and port != "*" and not is_port(port):
                raise ValueError(f"{where} has a port that is not * or a {PORT_RULE}")
        return value

    @property
    def published_base_url(self) -> str:
        """Where a browser reaches the instance, from configuration alone (rule 22):
        PUBLIC_BASE_URL when set, else the address the stack is published on (#75).

        That address is WEB_PORT on `localhost` while WEB_BIND is a loopback name or
        unspecified (0.0.0.0 or ::, which include loopback), and on WEB_BIND's own
        address otherwise: a stack bound to a LAN address or to `127.0.0.2` does not
        answer on `localhost` at all. Both are names the Host guard admits
        (`IngressPolicy.from_settings` lists a bind address that names something)."""
        if self.public_base_url:
            return self.public_base_url
        bind = normalize_host(self.web_bind)
        if is_unspecified_host(bind) or bind in LOOPBACK_HOSTS:
            host = "localhost"
        elif ":" in bind:
            host = f"[{bind}]"
        else:
            host = bind
        return f"http://{host}:{self.web_port}"

    @property
    def mcp_oauth_signing_key_bytes(self) -> bytes:
        """The signing key as the 32 bytes the proxy takes; empty when unset."""
        return bytes.fromhex(self.mcp_oauth_signing_key) if self.mcp_oauth_signing_key else b""

    @property
    def mcp_oauth_allowed_redirect_uri_patterns(self) -> list[str] | None:
        """The allowlist as the proxy takes it: None when unset (registration is
        the binding), else the patterns."""
        entries = split_csv(self.mcp_oauth_allowed_redirect_uris)
        return entries or None

    @field_validator("allowed_origins")
    @classmethod
    def _validate_allowed_origins(cls, value: str) -> str:
        for n, entry in enumerate(split_csv(value), start=1):
            where = f"ALLOWED_ORIGINS entry {n}"
            refusal = f"{where} is not an origin — scheme://host[:port]"
            # Any space but ASCII's at an edge is refused, not dropped (#227).
            if _space_at_an_edge(entry):
                raise ValueError(refusal)
            parsed = _url(entry, where)
            authority = _origin_authority(entry)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or authority is None:
                raise ValueError(refusal)
            # Any `@` in the authority: `parsed.username` missed a password alone (#61).
            if parsed.path.strip("/") or parsed.query or parsed.fragment or "@" in parsed.netloc:
                raise ValueError(
                    f"{where} is not a bare origin — no path, query, fragment or credentials"
                )
            # Origins are exact: `http://*:8080` would be a wildcard pattern to
            # the guard's fnmatch (upstream PR #196 review, the P3-1 sweep). The
            # authority as written is judged, port and all (#110).
            validate_host_pattern(
                authority, where=f"{where}'s host", allow_wildcard=False, in_url=True
            )
        return value

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        # Refused here rather than at the engine: SQLAlchemy's own message can quote
        # the text it could not read (`invalid literal for int() … 'notaport'`), and
        # migrate and the recovery command print it whole (#61).
        if not value:
            return value
        try:
            url = make_url(value)
        except (ArgumentError, ValueError):
            raise ValueError(
                "DATABASE_URL is not a URL SQLAlchemy can read — "
                "driver://user:password@host:port/database"
            ) from None
        # A driver the image does not ship reaches SQLAlchemy's plugin loader at the
        # engine, whose refusal quotes the name: a key written where the driver goes
        # was printed by `migrate` (#110).
        if url.drivername != DATABASE_DRIVER:
            raise ValueError(
                f"DATABASE_URL names a driver this image does not ship — "
                f"{DATABASE_DRIVER}://user:password@host:port/database"
            )
        # A port as every setting spells one (#127), and the host by the database host
        # grammar (#129), both judged on the raw authority text SQLAlchemy parsed.
        matched = _DATABASE_URL_PORT.match(value)
        port = matched["port"] if matched else None
        if port and not is_port(port):
            raise ValueError(f"DATABASE_URL has a port that is not a {PORT_RULE}")
        host = matched["host"] if matched else None
        rest = value[matched.end() :] if matched else ""
        if rest and not rest.startswith(("/", "?")):
            raise ValueError(
                "DATABASE_URL's host has unexpected text after a bracketed IPv6 address. "
                "Fix DATABASE_URL in .env."
            )
        if error := database_host_error(host or "", allow_bare_ipv6=False):
            raise ValueError(f"DATABASE_URL's host {error}. Fix DATABASE_URL in .env.")
        _validate_database_url_query(rest)
        if not port and matched is not None:
            at = matched.end("host")
            value = f"{value[:at]}:{DEFAULT_POSTGRES_PORT}{value[at:]}"
        return value

    @field_validator("audit_retention_days", mode="before")
    @classmethod
    def _read_audit_retention_days(cls, value: object) -> int | None:
        # A count of days as `prune-audit --older-than-days` reads one (#211), read here,
        # before pydantic's own integer parsing, which reads `+30`, `3_0`, `30.0` and
        # Unicode's whitespace. A count handed over as a number (an int, never a bool) is
        # no spelling, and is judged by the rule below like any other.
        if value is None or (isinstance(value, int) and not isinstance(value, bool)):
            return value
        days = days_written(value) if isinstance(value, str) else None
        if days is None:
            raise ValueError(_RETENTION_SPELLING)
        return days

    @field_validator("audit_retention_days")
    @classmethod
    def _validate_audit_retention_days(cls, value: int | None) -> int | None:
        if value is None:
            return value
        # The server's sentence, chained to nothing: `from None` keeps it so should the
        # raise ever move inside an `except` (rule 20, #61).
        if not counts_back_from_now(value):
            raise ValueError(_RETENTION_REFUSAL) from None
        return value

    @field_validator("trusted_proxies")
    @classmethod
    def _validate_trusted_proxies(cls, value: str) -> str:
        for n, entry in enumerate(trusted_proxy_entries(value), start=1):
            refusal = f"TRUSTED_PROXIES entry {n} is not an IP address or a CIDR range"
            if not _TRUSTED_PROXY_SHAPE.fullmatch(entry):
                raise ValueError(refusal)
            if entry.partition("/")[0].endswith(_LIMITED_BROADCAST):
                raise ValueError(refusal)
            try:
                network = ip_network(entry, strict=False)
            except ValueError:
                raise ValueError(refusal) from None
            if network.version == 6 and network.subnet_of(IPV4_MAPPED_SPACE):
                raise ValueError(_MAPPED_REFUSAL.format(n=n))
        return value

    @model_validator(mode="after")
    def _require_oidc_settings(self) -> "Settings":
        if self.auth_mode != "oidc":
            return self
        missing = [
            name
            for name, value in (
                ("OIDC_ISSUER", self.oidc_issuer),
                ("OIDC_CLIENT_ID", self.oidc_client_id),
                ("OIDC_CLIENT_SECRET", self.oidc_client_secret),
                ("PUBLIC_BASE_URL", self.public_base_url),
                ("MCP_OAUTH_SIGNING_KEY", self.mcp_oauth_signing_key),
            )
            if not value
        ]
        if missing:
            raise ValueError(
                "AUTH_MODE=oidc needs " + ", ".join(missing) + " — the callback URL is built "
                "from PUBLIC_BASE_URL, the provider from OIDC_ISSUER, and the MCP OAuth "
                "tokens are signed with MCP_OAUTH_SIGNING_KEY. Set what is missing in .env."
            )
        # The MCP OAuth authorization server is `<PUBLIC_BASE_URL>/mcp` (upstream §5.5
        # family 8, upstream #192). RFC 8414 requires an https issuer and the MCP SDK
        # enforces it, with the developer's loopback as the one exception — and
        # an authorization server on plain http would hand bearer tokens to
        # clients in the clear. OIDC mode therefore needs TLS in front (upstream §5.4 mode
        # R) or a loopback address (mode L / Dev); the private-network plain-http
        # deployment (mode P) stays on local mode.
        parsed = urlsplit(self.public_base_url)
        if parsed.scheme != "https" and parsed.hostname not in MCP_OAUTH_PLAIN_HTTP_HOSTS:
            raise ValueError(
                "AUTH_MODE=oidc needs an https PUBLIC_BASE_URL (or localhost / 127.0.0.1 for "
                "development): the MCP OAuth authorization server at <PUBLIC_BASE_URL>/mcp "
                "must be https (RFC 8414). Put TLS in front, or set AUTH_MODE=local in .env."
            )
        return self

    @model_validator(mode="after")
    def _assemble_database_url(self) -> "Settings":
        if not self.database_url:
            # SQLAlchemy renders what its own `make_url` parses: the credentials
            # quoted (a password containing @ or / would otherwise parse into the
            # wrong host) and an IPv6 host bracketed (upstream #299).
            self.database_url = URL.create(
                "postgresql+asyncpg",
                username=self.postgres_user,
                password=self.postgres_password,
                host=_database_host(self.postgres_host),
                port=self.postgres_port,
                database=_database_name(self.postgres_db),
            ).render_as_string(hide_password=False)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
