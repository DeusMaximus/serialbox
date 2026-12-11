"""Ingress identity: the Host/Origin guard, the forwarded-client resolver and the
`internal` peer test (design notes upstream §5.5–upstream §5.6; M6-1, upstream #186, absorbing
upstream #39).

The app's own identity — which names it answers to, which browser origins may
write to it — comes from configuration (`PUBLIC_BASE_URL`, `ALLOWED_HOSTS`,
`ALLOWED_ORIGINS`) and never from a request header. Three things live here:

- `IngressPolicy`: the lists, derived once from `Settings`. The same lists are
  handed to FastMCP's own guard (`host_origin_protection=True`) on the `/mcp`
  mount, so REST and MCP apply one rule from one source.
- `HostOriginGuardMiddleware`: every request's `Host` must be on the allowlist
  (421 otherwise, the body naming the setting); every *unsafe* request's
  `Origin` — `Referer` as the fallback — must satisfy the three-way rule FastMCP's
  guard applies: listed, loopback-to-loopback, or equal to the request's own
  origin (403 otherwise). A request with neither header passes this outer guard
  because scripts and MCP clients legitimately omit both; the authorization
  dependency separately refuses the missing-Origin case when a session cookie
  makes an unsafe request browser-borne (upstream §5.6's CSRF row).
- `ForwardedClientMiddleware`: resolves the client address from
  `X-Forwarded-For` only when the raw TCP peer is in `TRUSTED_PROXIES`, into
  `scope["state"]["client_address"]`, and leaves `scope["client"]` alone. That
  is why uvicorn runs with `--no-proxy-headers`: its own middleware would
  overwrite the raw peer, and the raw peer is what `is_internal_peer` — the
  `/readyz` gate — reads. In the bundled stack nginx performs that trust walk,
  overwrites a private address header on every proxied path, and the unpublished
  API accepts that header only under its compose-only flag.

An IPv4-mapped IPv6 address (`::ffff:a.b.c.d`, in any spelling) is read as nginx reads
it (#117): as its IPv4 address, tested against the IPv4 networks alone, wherever an
address from the request or the chain meets a configured network (`tested_address`). The
client the API reports is spelled as nginx spells it (`spell_address`), so one request
names one client in nginx's access record, its rate-limit key and the API's audit row.
A hop of `X-Forwarded-For` is read by nginx's grammar where the two differed (#150): a
dotted `255.255.255.255`, bare or as an IPv6 address's last 32 bits, is no address to
nginx, and so to the walk (`_parse_hop`). The walk tests the address it parsed, never its
own spelling of it, and the raw peer and the bundled header, which no one typed, are
read whole. The chain is cut into hops as nginx cuts it (#185): at a comma or a space,
each header line on its own and the last line first (`_hops`).

The helpers mirror FastMCP 3.4.5's `server/http.py` normalisation on purpose
rather than importing its private functions: the parity that matters is
observable (one matrix in `tests/test_ingress.py` drives both guards), and a
library refactor must not silently change what REST accepts.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterator
from contextvars import ContextVar, Token
from dataclasses import dataclass
from fnmatch import fnmatchcase
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app import error_codes
from app.config import Settings, split_csv
from app.hostnames import (  # noqa: F401 — re-exported; the tests and main read them here
    LOOPBACK_HOSTS,
    is_ip_literal,
    is_loopback_host,
    is_unspecified_host,
    normalize_host,
)

_LOOPBACK_NORMALIZED = frozenset(normalize_host(h) for h in LOOPBACK_HOSTS)

#: Methods the Origin rule does not apply to. A cross-site GET without CORS
#: headers is unreadable by the page that sent it, so there is nothing to deny.
SAFE_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})

HOST_SETTING = "ALLOWED_HOSTS"
ORIGIN_SETTING = "ALLOWED_ORIGINS"

#: Where the resolved client address lands. `request.state.client_address` is
#: what audit reads; `request.client` stays
#: the socket's peer.
CLIENT_ADDRESS_KEY = "client_address"
BUNDLED_CLIENT_HEADER = "x-serialbox-client-address"
_CURRENT_CLIENT_ADDRESS: ContextVar[str | None] = ContextVar(
    "serialbox_current_client_address", default=None
)

IngressRejectionRecorder = Callable[[str, Scope, str], Awaitable[None]]

log = logging.getLogger("serialbox.audit")


# --- normalisation (the host helpers live in app/hostnames.py) --------------------


def host_matches(host: str, patterns: tuple[str, ...]) -> bool:
    host = normalize_host(host)
    if not host:
        return False
    return any(fnmatchcase(host, normalize_host(pattern)) for pattern in patterns)


def _format_origin_host(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def normalize_origin(origin: str) -> str:
    """An origin in comparable form: lowercase scheme and host, the port made
    explicit (`http://Localhost` → `http://localhost:80`). Anything that is not
    a bare origin — a path, a query, `null`, garbage — comes back lowercased and
    unchanged, so it can only ever equal itself."""
    origin = origin.strip().rstrip("/")
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError:
        return origin.lower()
    if not parsed.scheme or not parsed.hostname:
        return origin.lower()
    if parsed.path or parsed.query or parsed.fragment:
        return origin.lower()
    scheme = parsed.scheme.lower()
    host = _format_origin_host(normalize_host(parsed.hostname))
    if port is None:
        port = {"http": 80, "https": 443}.get(scheme)
    return f"{scheme}://{host}" if port is None else f"{scheme}://{host}:{port}"


def origin_host(origin: str) -> str:
    try:
        return urlsplit(origin).hostname or ""
    except ValueError:
        return ""


def origin_of_referer(referer: str) -> str:
    """The origin a Referer URL names, or "" when it names none — a Referer
    that is not a URL is treated as an origin that matches nothing."""
    try:
        parsed = urlsplit(referer.strip())
    except ValueError:
        return ""
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def tested_address(ip: IPv4Address | IPv6Address) -> IPv4Address | IPv6Address:
    """The address a configured network is tested against (#117). An IPv4-mapped IPv6
    address is its IPv4 address, as nginx's `ngx_cidr_match` reads it, so it meets the
    IPv4 networks alone: no IPv6 network trusts it, `::/0` included, which means every
    native IPv6 proxy. Any other address, an IPv4-compatible one (`::a.b.c.d`) included,
    is itself."""
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def spell_address(ip: IPv4Address | IPv6Address) -> str:
    """An address as nginx writes `$remote_addr` (`ngx_inet6_ntop`, #117): lowercase hex,
    the first longest run of two or more zero groups as `::`, and the last 32 bits as a
    dotted quad when the address is mapped (`::ffff:192.0.2.1`), when its first six groups
    are zero and the seventh is not (`::192.0.2.1`), and when its first seven are zero and
    the last has a non-zero high byte and a low byte other than 1 (`::0.0.1.0`). Measured
    against nginx 1.27 in the web image over 600 addresses, it differs from Python's
    spelling only inside `::/96`. An IPv4 address is its dotted quad."""
    if isinstance(ip, IPv4Address):
        return str(ip)
    p = ip.packed
    zero, longest, run, start = -1, 1, 0, -1
    for i in range(0, 16, 2):
        if p[i] or p[i + 1]:
            if longest < run:
                zero, longest = start, run
            run = 0
            continue
        if run == 0:
            start = i
        run += 1
    if longest < run:
        zero, longest = start, run
    text, end = "", 16
    if zero == 0:
        if (
            (longest == 5 and p[10] == 0xFF and p[11] == 0xFF)
            or longest == 6
            or (longest == 7 and p[14] != 0 and p[15] != 1)
        ):
            end = 12
        text += ":"
    i = 0
    while i < end:
        if i == zero:
            text += ":"
            i += longest * 2
            continue
        text += format(p[i] * 256 + p[i + 1], "x")
        if i < 14:
            text += ":"
        i += 2
    if end == 12:
        text += f"{p[12]}.{p[13]}.{p[14]}.{p[15]}"
    return text


def _parse_ip(value: str) -> IPv4Address | IPv6Address:
    """An IP literal, optionally with a port; malformed input is not an address.

    A scope id is local interface metadata, not a forwarded IP address. Validate
    the whole bracket/port spelling before removing it, so ignored suffixes cannot
    turn arbitrary forwarded text into verified audit attribution. A port is read as
    nginx's `ngx_parse_addr_port` reads a hop's (#182): ASCII digits, as many as are
    written, valued 1 to 65535 (`_is_hop_port`).
    """
    value = value.strip()
    if "%" in value:
        raise ValueError("A forwarded address cannot carry an interface scope")
    port = None
    if value.startswith("["):
        value, closed, tail = value[1:].partition("]")
        if not closed or ":" not in value or (tail and not tail.startswith(":")):
            raise ValueError("Malformed bracketed IP address")
        if tail:
            port = tail[1:]
    elif value.count(":") == 1:
        value, port = value.rsplit(":", 1)
    if port is not None and not _is_hop_port(port):
        raise ValueError("Malformed forwarded address port")
    return ip_address(value)


def _is_hop_port(port: str) -> bool:
    """A hop's port as nginx reads it: `ngx_atoi` counts no digits and refuses only a value
    past what it can hold, and `ngx_parse_addr_port` a value of 0 or past 65535. So
    leading zeros are any number, unlike a setting's port (`hostnames.is_port`, #127),
    which is one number to readers that count digits. The zeros are dropped before the
    value is read, so a long run of them never meets `int()`'s digit limit."""
    if not port or not port.isascii() or not port.isdecimal():
        return False
    digits = port.lstrip("0")
    return 0 < len(digits) <= 5 and int(digits) <= 65535


#: A dotted quad's 32 bits all set. nginx's `ngx_inet_addr` answers a dotted quad with its
#: value and text it cannot read with `INADDR_NONE`, which is this value too, so its
#: callers take a dotted `255.255.255.255` for text they cannot read (#150), bare
#: (`ngx_parse_addr`) and as an IPv6 address's tail (`ngx_inet6_addr`), wherever the tail
#: stands. Hex is read digit by digit: `::ffff:ffff:ffff` is an address to both.
_DOTTED_ALL_ONES = 0xFFFFFFFF
#: The colons in seven groups and a trailing `::`: six between the groups, and the gap's two.
#: An address that ends in `::` and has eight is the one nginx refuses (#183); Python reads
#: no address with more.
_SEVEN_GROUPS_AND_A_GAP = 8


def _parse_hop(value: str) -> IPv4Address | IPv6Address:
    """A hop of `X-Forwarded-For`, read as nginx's realip module reads it: what `_parse_ip`
    reads, less three spellings nginx cannot read.

    - A hop with whitespace at an edge (#181). nginx cuts a chain at spaces and commas
      alone and trims nothing else, so a tab, a no-break space or any other character
      `str.strip()` removes leaves the hop unreadable to it. `_parse_ip`'s trim is kept
      for the raw peer and the bundled header, which are an address nginx or the socket
      already holds and never carry one.
    - A dotted `255.255.255.255` (#150). A dot can only stand in a dotted quad, which is
      the address's last 32 bits, so a hop with a dot whose last 32 bits are all set is one.
    - Seven groups and a trailing `::` (#183): `ngx_inet6_addr` refuses a `::` that stands
      for one group at the end, bare or in brackets. A `::` standing for one group at the
      start or in the middle, and with a dotted tail, is an address to both.

    nginx also reads some spellings this refuses (padded octets, stray colons, a bracketed
    IPv4 address: #184). The raw peer and the bundled header are spellings of an address
    nginx already holds, never this grammar's input."""
    if value != value.strip():
        raise ValueError("nginx trims no hop")
    ip = _parse_ip(value)
    if "." in value and int(ip) & _DOTTED_ALL_ONES == _DOTTED_ALL_ONES:
        raise ValueError("nginx reads no dotted 255.255.255.255")
    address = value.partition("]")[0]
    if address.endswith("::") and address.count(":") == _SEVEN_GROUPS_AND_A_GAP:
        raise ValueError("nginx reads no :: for one group at the end")
    return ip


#: What separates two pieces of an `X-Forwarded-For` line to nginx: a comma or a space.
_HOP_SEPARATORS = frozenset(" ,")


def _hops(line: str) -> Iterator[str]:
    """One `X-Forwarded-For` line's pieces, right to left, cut as nginx's realip module
    cuts them (`ngx_http_get_forwarded_addr_internal`, #185). Commas and spaces at the
    line's end are dropped; a piece runs back to the nearest comma or space; that one
    separator is dropped, and what is left before it is read again the same way. The
    line's first character is never a separator: nginx's scan stops short of it, so a
    leading comma is part of the leftmost piece, which then reads as no address. An
    empty line is one piece that is no address. A header's other lines are cut on their
    own, never joined to this one."""
    end = len(line)
    if end == 0:
        yield line
        return
    while True:
        while end > 1 and line[end - 1] in _HOP_SEPARATORS:
            end -= 1
        start = end - 1
        while start > 0 and line[start] not in _HOP_SEPARATORS:
            start -= 1
        if start == 0:
            yield line[:end]
            return
        yield line[start + 1 : end]
        end = start


def _parse_address(value: str) -> str:
    """An IP literal, optionally with a port, in nginx's spelling (`spell_address`)."""
    return spell_address(_parse_ip(value))


def _spelled_peer(peer: str | None) -> str | None:
    """The raw peer in nginx's spelling when it is an address, and as given otherwise (a
    test transport's name)."""
    if not peer:
        return peer
    try:
        return _parse_address(peer)
    except ValueError:
        return peer


# --- the policy ------------------------------------------------------------------


@dataclass(frozen=True)
class IngressPolicy:
    """The allowlists, derived once from settings and shared by both guards."""

    #: Host names on top of the loopback names, normalised: PUBLIC_BASE_URL's
    #: host, every explicit WEB_BIND that names something and is not already a
    #: built-in (`127.0.0.2` counts — upstream PR #196 review, P3-2), and ALLOWED_HOSTS.
    #: `mcp_allowed_hosts` is what FastMCP's guard receives (it adds the loopback
    #: names and the socket's local address itself, as `allowed_hosts_for` does).
    extra_hosts: tuple[str, ...]
    #: PUBLIC_BASE_URL's origin plus ALLOWED_ORIGINS — FastMCP's `allowed_origins`.
    allowed_origins: tuple[str, ...]
    trusted_proxies: tuple[IPv4Network | IPv6Network, ...]
    #: Compose-only trust in the internal header the bundled nginx overwrites.
    bundled_ingress: bool
    #: The instance's own origin, normalised, or None for the loopback install.
    canonical_origin: str | None

    @classmethod
    def from_settings(cls, settings: Settings) -> IngressPolicy:
        extra_hosts: list[str] = []
        canonical_origin: str | None = None
        if settings.public_base_url:
            parsed = urlsplit(settings.public_base_url)
            extra_hosts.append(normalize_host(parsed.hostname or ""))
            canonical_origin = normalize_origin(settings.public_base_url)
        bind = normalize_host(settings.web_bind)
        if not is_unspecified_host(bind) and bind not in _LOOPBACK_NORMALIZED:
            extra_hosts.append(bind)
        extra_hosts.extend(normalize_host(entry) for entry in split_csv(settings.allowed_hosts))
        extra_hosts = [host for host in extra_hosts if host and host not in _LOOPBACK_NORMALIZED]

        allowed_origins: list[str] = []
        if canonical_origin is not None:
            allowed_origins.append(canonical_origin)
        allowed_origins.extend(split_csv(settings.allowed_origins))

        trusted = tuple(
            ip_network(entry, strict=False) for entry in split_csv(settings.trusted_proxies)
        )
        return cls(
            extra_hosts=tuple(dict.fromkeys(extra_hosts)),
            allowed_origins=tuple(dict.fromkeys(allowed_origins)),
            trusted_proxies=trusted,
            bundled_ingress=settings.serialbox_bundled_ingress,
            canonical_origin=canonical_origin,
        )

    @property
    def mcp_allowed_hosts(self) -> tuple[str, ...]:
        """What FastMCP's guard is handed. Its normaliser keeps a terminal DNS
        dot where ours drops it, so each DNS name is listed dotted as well —
        `localhost` included — and the two guards agree on `Host: nas.home.arpa.`
        (upstream PR #196 review, P3-3). IP literals take no dot."""
        names = [*self.extra_hosts]
        for host in ("localhost", *self.extra_hosts):
            if not is_ip_literal(host):
                names.append(f"{host}.")
        return tuple(dict.fromkeys(names))

    def allowed_hosts_for(self, server_host: str | None) -> tuple[str, ...]:
        """The complete Host allowlist for one request: the loopback names, the
        configured extras, and the socket's local address when it names something
        — the same rule FastMCP's guard applies. uvicorn reports the accepted
        connection's concrete local address there, not the bind literal: source-run
        that is `127.0.0.1`; in the container it is the api container's compose-
        network address, reachable only from that network (upstream PR #196 review)."""
        hosts = [*LOOPBACK_HOSTS, *self.extra_hosts]
        if server_host and not is_unspecified_host(server_host):
            hosts.append(server_host)
        return tuple(hosts)

    def host_allowed(self, host: str, server_host: str | None = None) -> bool:
        return host_matches(host, self.allowed_hosts_for(server_host))

    def origin_allowed(self, origin: str, scheme: str, host: str) -> bool:
        """The three-way rule: listed; loopback origin against a loopback host;
        or equal to the request's own origin (the socket's scheme and the Host).
        `null` and anything unparsable fail all three."""
        normalized = normalize_origin(origin)
        if any(fnmatchcase(normalized, normalize_origin(p)) for p in self.allowed_origins):
            return True
        if is_loopback_host(origin_host(origin)) and is_loopback_host(host):
            return True
        return normalized == normalize_origin(f"{scheme}://{host}")

    def is_trusted_proxy(self, address: str | None) -> bool:
        if not address:
            return False
        try:
            ip = _parse_ip(address)
        except ValueError:
            return False
        return self.trusts(ip)

    def trusts(self, ip: IPv4Address | IPv6Address) -> bool:
        """Whether a parsed address is a configured proxy, as `tested_address` reads it."""
        tested = tested_address(ip)
        return any(tested in network for network in self.trusted_proxies)

    def resolve_client_address(self, peer: str | None, *forwarded_for: str) -> str | None:
        """The client behind a chain of trusted proxies: walk X-Forwarded-For
        from the right, past every trusted hop, and stop at the first address
        that is not one. A piece that is no address stops the walk at the last
        verified address. An untrusted peer's header is never read. Each header line is
        one argument, in the order received, and the chain is cut into pieces as nginx
        cuts it (`_hops`, #185). The peer and each hop are tested as `tested_address`
        reads them, and the client is spelled as nginx spells it (#117). A hop is read
        by `_parse_hop`, and the address it parsed is the one tested: the spelling is
        the answer, never input read again (#150)."""
        if not self.is_trusted_proxy(peer):
            return _spelled_peer(peer)
        chain = (hop for line in reversed(forwarded_for) for hop in _hops(line))
        resolved = _spelled_peer(peer)
        for hop in chain:
            try:
                ip = _parse_hop(hop)
            except ValueError:
                break
            resolved = spell_address(ip)
            if not self.trusts(ip):
                break
        return resolved


def client_address_from_scope(scope: Scope, policy: IngressPolicy) -> str | None:
    """The audit/rate-limit address for a scope, including pre-routing refusals.

    ``ForwardedClientMiddleware`` normally writes the resolved value into state,
    but the Host/Origin guard is intentionally outside it. Re-applying the same
    pure policy here lets those early refusals carry the same address without
    changing middleware order or trusting a new header.
    """
    client = scope.get("client")
    peer = client[0] if client else None
    headers = Headers(scope=scope)
    if policy.bundled_ingress:
        bundled = headers.get(BUNDLED_CLIENT_HEADER)
        if bundled:
            try:
                return _parse_address(bundled)
            except ValueError:
                # The bundled proxy always emits an address. A malformed value
                # from a direct compose-network peer is not trusted as data.
                return peer
    lines = [
        value.decode("latin1")
        for name, value in scope.get("headers", [])
        if name == b"x-forwarded-for"
    ]
    return policy.resolve_client_address(peer, *lines)


def current_client_address() -> str | None:
    """The resolved address for code reached without a Starlette ``Request``.

    FastMCP's token verifier is invoked by Starlette's authentication backend,
    before FastMCP installs its request context. The outer forwarded-client
    middleware therefore carries only this non-secret address through the
    current async context so MCP audit rows have the same source identity as
    REST rows.
    """
    return _CURRENT_CLIENT_ADDRESS.get()


# --- the peer ----------------------------------------------------------------------


def is_internal_peer(scope: Scope) -> bool:
    """upstream §5.5's `internal` principal: the socket's own peer is loopback. Read from
    `scope["client"]`, which nothing rewrites — uvicorn's proxy-header
    middleware is off and `ForwardedClientMiddleware` writes elsewhere. A mapped peer is
    read as its IPv4 address (#117): `::ffff:127.0.0.1` is a dual-stack socket's
    spelling of a loopback connection."""
    client = scope.get("client")
    if not client:
        return False
    try:
        return tested_address(ip_address(client[0])).is_loopback
    except ValueError:
        return False


# --- the middlewares ----------------------------------------------------------------


def _refusal(status: int, detail: str, code: str, setting: str) -> JSONResponse:
    # The upstream #25 envelope, built here because the guard answers before routing and
    # so before any exception handler.
    return JSONResponse(
        status_code=status,
        content={"detail": detail, "code": code, "params": {"setting": setting}},
    )


class HostOriginGuardMiddleware:
    """421 for a Host outside the allowlist; 403 for an unsafe request whose
    Origin (or Referer) fails the three-way rule. Pure ASGI, outermost."""

    def __init__(
        self,
        app: ASGIApp,
        policy: IngressPolicy,
        rejection_recorder: IngressRejectionRecorder | None = None,
    ) -> None:
        self.app = app
        self.policy = policy
        self.rejection_recorder = rejection_recorder

    async def _record_rejection(self, event_type: str, scope: Scope, setting: str) -> None:
        if self.rejection_recorder is None:
            return
        try:
            await self.rejection_recorder(event_type, scope, setting)
        except Exception:
            # Audit storage must not turn a security refusal into an allow or a
            # different response. Keep the operational line free of request data.
            log.error("Could not persist %s", event_type)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        host = headers.get("host", "")
        server = scope.get("server")
        if not self.policy.host_allowed(host, server[0] if server else None):
            await self._record_rejection("ingress.host_rejected", scope, HOST_SETTING)
            response = _refusal(
                421,
                "This instance does not answer to that host name. Add the name you use "
                f"to {HOST_SETTING} in .env, then run `docker compose up -d`.",
                error_codes.INGRESS_HOST_NOT_ALLOWED,
                HOST_SETTING,
            )
            await response(scope, receive, send)
            return

        if scope["type"] == "http" and scope.get("method", "GET") not in SAFE_METHODS:
            origin = headers.get("origin")
            if origin is None:
                referer = headers.get("referer")
                if referer is not None:
                    origin = origin_of_referer(referer)
            if origin is not None and not self.policy.origin_allowed(
                origin, scope.get("scheme", "http"), host
            ):
                await self._record_rejection("ingress.origin_rejected", scope, ORIGIN_SETTING)
                response = _refusal(
                    403,
                    "This instance does not accept writes from that origin. An origin of "
                    f"your own goes in {ORIGIN_SETTING} in .env.",
                    error_codes.INGRESS_ORIGIN_NOT_ALLOWED,
                    ORIGIN_SETTING,
                )
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)


class ForwardedClientMiddleware:
    """Records the client address behind `TRUSTED_PROXIES` in
    `scope["state"]["client_address"]` and touches nothing else."""

    def __init__(self, app: ASGIApp, policy: IngressPolicy) -> None:
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        context_token: Token[str | None] | None = None
        if scope["type"] in ("http", "websocket"):
            address = client_address_from_scope(scope, self.policy)
            scope.setdefault("state", {})[CLIENT_ADDRESS_KEY] = address
            context_token = _CURRENT_CLIENT_ADDRESS.set(address)
        try:
            await self.app(scope, receive, send)
        finally:
            if context_token is not None:
                _CURRENT_CLIENT_ADDRESS.reset(context_token)
