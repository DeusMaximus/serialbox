"""Host-name normalisation and the allowlist-entry grammar, shared by the
settings validators (`app/config.py`) and the ingress policy (`app/ingress.py`).

One module because the upstream PR #196 review found the two disagreeing: the validator
judged the *raw* entry while the guard matched the *normalised* one, so
`ALLOWED_HOSTS=*:8080` passed validation, lost its port on the way to matching
and became `*`. Everything that produces a host for the allowlist —
`ALLOWED_HOSTS`, `PUBLIC_BASE_URL`, `WEB_BIND`, `ALLOWED_ORIGINS` — is validated
here on the same normalised form the guard compares.

`normalize_host` mirrors FastMCP 3.4.5's `_normalize_host` (lowercase, brackets
and port removed) with one deliberate addition: terminal DNS dots are dropped,
because nginx drops them from the request Host before matching and a name
configured as `nas.home.arpa.` must mean `nas.home.arpa` at both layers. FastMCP's guard is
handed the dotted spellings as well (`IngressPolicy.mcp_allowed_hosts`), so the
two guards still agree on every request.

It also holds `quoted`, how a settings refusal quotes the value it refuses (#61),
since the host grammar's own refusals are among them.
"""

from __future__ import annotations

import re
from ipaddress import ip_address

#: The names every install answers to. A literal, equal by test to FastMCP's
#: `DEFAULT_HOSTS`, so the two guards' built-ins cannot drift apart unnoticed.
LOOPBACK_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")

# A DNS name: labels of letters, digits, hyphens (underscores tolerated —
# container names carry them), optionally led by the one wildcard form `*.`.
_LABEL = r"[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?"
_HOSTNAME_RE = re.compile(rf"^(?:\*\.)?{_LABEL}(?:\.{_LABEL})*$")


#: What stands in a quoted value for a part that could carry a credential (#61).
WITHHELD = "…"

#: A value written as a URL: a scheme and at least one slash, a backslash typed for one
#: included (`https:/host`, `https:\\\\host`).
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:[/\\]+")
#: The one scheme kept in front of a withheld `@`: the URL-shaped settings are all
#: http(s), and any other text before a colon may be a user name (`u:/pass@db`).
_HTTP_SCHEME = re.compile(r"https?:[/\\]+", re.IGNORECASE)
#: Where a URL's path starts, a backslash typed for a slash included.
_PATH = re.compile(r"[/\\]")


def quoted(value: str) -> str:
    """The value a startup refusal refuses, as it may quote it (#61, rule 20).

    The text is the container log, read by the operator who wrote the value, so the
    refusal shows it: that is how a typo is found. Never a credential in it, and the
    rule for that is decided from the text as typed, not from where RFC 3986 says a
    userinfo ends: a password pasted unencoded can hold `/`, `?`, `#`, `@` or a space,
    and a URL typed with one slash or with backslashes has no authority to the RFC.

    - Everything up to the last `@` in the whole value is withheld, keeping only an
      `http:` or `https:` scheme with its slashes. So `https://u:pa/ss@id.example.com`
      shows `'https://…@id.example.com'`, and a value whose `@` sits in a path or a
      query shows only what follows its last `@`.
    - In what is left, a query and a fragment are withheld. In a value written as a URL
      the path is too (a token can sit in one: `/realm;token=…`), so a URL is shown as
      at most a scheme, a host and a port. A value with no scheme (a host, a port, a
      CIDR, a mode) keeps its text up to a `?` or a `#`: a CIDR's prefix length is
      what its refusal is about.

    Each withheld part is shown as `WITHHELD`, so the refusal still says which part it
    is about. What text alone cannot tell apart is a secret pasted whole, with no `@`,
    into a setting that is not secret by role, and a password holding an `@` written
    with no host after it (`https://u:p@ss`), whose last stretch is shown as the host."""
    text = str(value)
    url = _URL.match(text)
    head = url[0] if url else ""
    rest = text[len(head) :]
    if "@" in rest:
        head = head if _HTTP_SCHEME.fullmatch(head) else ""
        head += WITHHELD + "@"
        rest = rest.rpartition("@")[2]
    rest, hashmark, _ = rest.partition("#")
    rest, mark, _ = rest.partition("?")
    if url and (cut := _PATH.search(rest)) and rest[cut.end() :]:
        rest = rest[: cut.end()] + WITHHELD
    shown = head + rest
    shown += mark and "?" + WITHHELD
    shown += hashmark and "#" + WITHHELD
    return repr(shown)


def normalize_host(host: str) -> str:
    """A Host header, or an allowlist entry, reduced to its comparable form:
    lowercase, brackets and port removed, terminal dots removed. `[::1]:8080` →
    `::1`; `NAS.home.arpa:80` → `nas.home.arpa`; `nas.home.arpa.` → `nas.home.arpa`; a bare IPv6
    literal
    with several colons is left whole."""
    host = host.strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        host = host if end == -1 else host[1:end]
    elif host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    # One terminal dot is the DNS root and names the same host; two is not a name.
    return host.removesuffix(".")


def is_ip_literal(host: str) -> bool:
    try:
        ip_address(normalize_host(host))
    except ValueError:
        return False
    return True


def is_loopback_host(host: str) -> bool:
    host = normalize_host(host)
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def is_unspecified_host(host: str) -> bool:
    """`0.0.0.0`, `::` and the empty string — a bind address that names nothing."""
    host = normalize_host(host)
    if not host:
        return True
    try:
        return ip_address(host).is_unspecified
    except ValueError:
        return False


def validate_host_pattern(entry: str, *, setting: str, allow_wildcard: bool) -> str:
    """The normalised form of one configured host, or a `ValueError` naming the
    setting. Accepted: an IP address that names something, or a DNS name;
    with `allow_wildcard`, also the one wildcard form `*.domain`. Refused: a
    bare or port-qualified `*`, `**`, `[*]`, a wildcard anywhere but the leading
    label, a leading dot, empty labels — anything whose normalised form would
    admit more than the operator wrote."""
    normalized = normalize_host(entry)
    if not normalized:
        raise ValueError(f"{setting} entry {quoted(entry)} names no host")
    if is_ip_literal(normalized):
        if ip_address(normalized).is_unspecified:
            raise ValueError(
                f"{setting} entry {quoted(entry)} is an unspecified address, not a name"
            )
        return normalized
    if not _HOSTNAME_RE.fullmatch(normalized):
        raise ValueError(
            f"{setting} entry {quoted(entry)} is not a host name, an IP address or a "
            "*.domain wildcard (a bare '*', a port-qualified '*', or a wildcard "
            "anywhere but the leading label would admit every host)"
        )
    if normalized.startswith("*.") and not allow_wildcard:
        raise ValueError(f"{setting} entry {quoted(entry)} may not be a wildcard")
    return normalized
