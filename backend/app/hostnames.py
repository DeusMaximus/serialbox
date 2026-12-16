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

A configured entry is judged whole before it is reduced (#110): `normalize_host` drops
everything after a single colon and after a closing bracket, so `u:pw@x.home.arpa` came
out as the name `u`, the password and the host the operator meant both gone before the
grammar saw anything. `validate_host_pattern` therefore reads the entry as it was
written first, and only an entry that is a host and an optional port is reduced. The
request side is not judged this way: `normalize_host` reduces a Host header as it always
has, and the guard accepts and refuses exactly the headers it did before.

The web image's startup script (`frontend/nginx/15-serialbox-server-names.envsh`) holds
the same grammar in POSIX `sh` and renders no `server_name` for an entry refused here;
`tests/test_ingress.py` runs both over one corpus and over generated entries.
"""

from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv6Address, ip_address

#: The names every install answers to. A literal, equal by test to FastMCP's
#: `DEFAULT_HOSTS`, so the two guards' built-ins cannot drift apart unnoticed.
LOOPBACK_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")

# A DNS name: labels of letters, digits, hyphens (underscores tolerated —
# container names carry them), optionally led by the one wildcard form `*.`.
_LABEL = r"[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?"
_HOSTNAME_RE = re.compile(rf"^(?:\*\.)?{_LABEL}(?:\.{_LABEL})*$")

#: Every character a configured host entry may hold (#110): a name's, an address's, the
#: wildcard's, the brackets around an IPv6 address and the colon before a port. ASCII
#: alone, named range by range, so that no `str.lower()` folds a lookalike into a letter
#: (`\u212a`, the Kelvin sign, lowercases to `k`) and no locale widens the script's set.
#: `@`, `/`, `?`, `#`, `%` and whitespace are refused here, before anything is dropped:
#: `%` is an IPv6 zone (`%eth0`), which `ipaddress` reads and the script and nginx do not.
_HOST_ENTRY_ALPHABET = re.compile(r"[A-Za-z0-9._*:\[\]-]+")
#: DNS's own limits (RFC 1035 §2.3.4): a label of at most 63 octets, a name of at most 253
#: in its text form, measured without the terminal dot and with a leading `*.`.
MAX_LABEL = 63
MAX_NAME = 253
#: A port's length as written, leading zeros counted (#127): `:00080` is the most a port
#: takes. Stripping the zeros first let `:` and 5,000 zeros and `80` be port 80 here and
#: in the web image's startup script, while every reader that converts a URL's port with
#: `int()` (`urlsplit(...).port`, the Origin guard's `normalize_origin`, FastMCP's) cannot
#: read it past Python's digit limit: one setting meant two things.
MAX_PORT_DIGITS = 5
#: The rule a port breaks, as every refusal of one states it.
PORT_RULE = "number from 1 to 65535 in at most five digits"

#: Characters allowed in an unbracketed database host name or IPv4 address (#129): ASCII
#: letters, digits, dots, hyphens and underscores (container names carry them), matching
#: the DNS-name half of `_HOST_ENTRY_ALPHABET` with no wildcard, port, brackets, path,
#: credentials or whitespace.
_PEER_NAME_ALPHABET = re.compile(r"[A-Za-z0-9._-]+")
#: A DNS name with no wildcard: labels of letters, digits, hyphens and underscores.
_PLAIN_HOSTNAME_RE = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")
#: An IPv6 zone identifier (`%eth0`, `%12`, `%25eth0`): non-empty ASCII name characters,
#: bounded to `MAX_LABEL`. `IPv6Address` itself admits almost any text after `%`.
_ZONE_ID_RE = re.compile(r"[A-Za-z0-9._-]+")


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


def is_port(text: str) -> bool:
    """A port as a setting spells one: one to five ASCII decimal digits as written,
    leading zeros counted, valued 1 to 65535 (#127). Every setting that holds a port is
    judged by this, so every reader that converts one can read it. The length is
    measured before `int()` reads the digits, so no length reaches it."""
    if not re.fullmatch(r"[0-9]+", text) or len(text) > MAX_PORT_DIGITS:
        return False
    return 0 < int(text) <= 65535


def _ipv6(text: str) -> IPv6Address | None:
    try:
        return IPv6Address(text)
    except ValueError:
        return None


def _ipv4(text: str) -> IPv4Address | None:
    try:
        return IPv4Address(text)
    except ValueError:
        return None


def validate_host_pattern(
    entry: str, *, where: str, allow_wildcard: bool, in_url: bool = False
) -> str:
    """The normalised form of one configured host, or a `ValueError` naming `where`
    (the setting, and in a list the entry's position) and never the entry (#61).

    The entry is judged whole before it is reduced (#110): a host and an optional
    `:port` of at most five digits valued 1 to 65535 (#127), in ASCII, and nothing else.
    The host is an IPv4 address, an IPv6 address (bracketed when it carries a port, and
    always `in_url`, where a URL's authority holds one only in brackets), or a DNS name
    of labels of at most 63 characters and at most 253 in all; with `allow_wildcard`,
    also the one wildcard form `*.domain`. Brackets hold an IPv6 address and nothing
    else. Refused besides: an address that names nothing (`0.0.0.0`, `::`), a bare or
    port-qualified `*`, `**`, `[*]`, a wildcard anywhere but the leading label, a
    leading dot, empty labels — anything whose normalised form would admit more than the
    operator wrote, or something other than what was written."""
    if not _HOST_ENTRY_ALPHABET.fullmatch(entry):
        raise ValueError(
            f"{where} holds a character no host does: a host is a name or an IP address "
            "with an optional :port, and carries no credentials, path, query, fragment or "
            "whitespace"
        )
    port: str | None = None
    address: IPv4Address | IPv6Address | None
    if entry.startswith("[") or entry.count(":") >= 2:
        if not entry.startswith("["):
            if in_url:
                raise ValueError(
                    f"{where} has more than one colon: a URL holds an IPv6 address only in brackets"
                )
            literal = entry
        else:
            literal, closed, rest = entry[1:].partition("]")
            if rest.startswith(":"):
                port = rest[1:]
            elif rest or not closed:
                literal = ""  # brackets around more than an address, or never closed
        address = _ipv6(literal)
        if address is None:
            raise ValueError(
                f"{where} is not an IPv6 address, the one host written in brackets or with "
                "more than one colon"
            )
        normalized = literal.lower()
    else:
        host, colon, rest = entry.partition(":")
        if colon:
            port = rest
        # One terminal dot is the DNS root and names the same host; two is not a name.
        normalized = host.lower().removesuffix(".")
        address = _ipv4(normalized)
    if port is not None and not is_port(port):
        raise ValueError(f"{where} has a port that is not a {PORT_RULE}")
    if address is not None:
        if address.is_unspecified:
            raise ValueError(f"{where} is an unspecified address, not a name")
        return normalized
    if not normalized:
        raise ValueError(f"{where} names no host")
    # Measured before the grammar reads it, so no length reaches the expression.
    if len(normalized) > MAX_NAME or any(len(label) > MAX_LABEL for label in normalized.split(".")):
        raise ValueError(
            f"{where} is longer than a DNS name may be: a label of at most "
            f"{MAX_LABEL} characters, a name of at most {MAX_NAME}"
        )
    if not _HOSTNAME_RE.fullmatch(normalized):
        raise ValueError(
            f"{where} is not a host name, an IP address or a "
            "*.domain wildcard (a bare '*', a port-qualified '*', or a wildcard "
            "anywhere but the leading label would admit every host)"
        )
    if normalized.startswith("*.") and not allow_wildcard:
        raise ValueError(f"{where} may not be a wildcard")
    return normalized


def _ipv6_error(text: str, *, bracketed: bool) -> str | None:
    """Why `text` is not an accepted database IPv6 address, as a rule phrase quoting
    nothing, or None when it is valid."""
    address = _ipv6(text)
    if address is None:
        return (
            "holds brackets around something other than an IPv6 address"
            if bracketed
            else "is not a valid IPv6 address"
        )
    if address.scope_id is not None and (
        len(address.scope_id) > MAX_LABEL or not _ZONE_ID_RE.fullmatch(address.scope_id)
    ):
        return (
            "has an invalid IPv6 zone identifier: a zone must be 1 to 63 ASCII letters, "
            "digits, dots, hyphens or underscores"
        )
    if address.is_unspecified:
        return "is an unspecified IP address, which is not accepted as a database host"
    return None


def database_host_error(host: str, *, allow_bare_ipv6: bool = True) -> str | None:
    """Why `host` is not a valid peer host for Postgres (#129), as a rule phrase quoting
    nothing, or None when it is accepted: a DNS name (labels of at most 63 characters,
    name of at most 253, no wildcard, underscores tolerated for container names), an IPv4
    address (no trailing dot), or an IPv6 address (with an optional `%zone` of 1 to 63
    ASCII name characters), neither unspecified (`0.0.0.0`, `::`) nor empty, and carrying
    no port, credentials, path or whitespace.

    Brackets hold an IPv6 address alone. With `allow_bare_ipv6=False` (a URL authority),
    an IPv6 address must be bracketed. A Unix socket path beginning with `/` is refused:
    `Settings._assemble_database_url` renders a URL string that `make_url` cannot
    round-trip with a path in the authority, and the packaged stack connects over TCP."""
    if not host:
        return "is empty — set a DNS name, an IPv4 address or an IPv6 address"
    bracketed = host.startswith("[") and host.endswith("]")
    if bracketed or "[" in host or "]" in host:
        if not bracketed:
            return "holds brackets around something other than an IPv6 address"
        return _ipv6_error(host[1:-1], bracketed=True)
    if ":" in host:
        if not allow_bare_ipv6:
            return "must put an IPv6 address in brackets"
        return _ipv6_error(host, bracketed=False)
    if not _PEER_NAME_ALPHABET.fullmatch(host):
        return (
            "holds a character no database host may carry: use only ASCII letters, "
            "digits, dots, hyphens and underscores (no wildcard, path, credentials or "
            "whitespace)"
        )
    # One terminal dot is the DNS root and names the same host; two is not a name.
    normalized = host.lower().removesuffix(".")
    ipv4 = _ipv4(normalized)
    if ipv4 is not None:
        if ipv4.is_unspecified:
            return "is an unspecified IP address, which is not accepted as a database host"
        if host.endswith("."):
            return (
                "is an IPv4 address with a trailing dot, which is not accepted as a database host"
            )
        return None
    # Measured before the grammar reads it, so no length reaches the expression.
    if len(normalized) > MAX_NAME:
        return (
            f"is longer than a DNS name may be: a label of at most {MAX_LABEL} "
            f"characters, a name of at most {MAX_NAME}"
        )
    if any(len(label) > MAX_LABEL for label in normalized.split(".")):
        return (
            f"is longer than a DNS name may be: a label of at most {MAX_LABEL} "
            f"characters, a name of at most {MAX_NAME}"
        )
    if _PLAIN_HOSTNAME_RE.fullmatch(normalized) is None:
        return "is not a valid DNS name: labels may not be empty or start or end with a hyphen"
    return None


def is_database_host(host: str, *, allow_bare_ipv6: bool = True) -> bool:
    """Whether `host` is a valid peer host for Postgres (#129)."""
    return database_host_error(host, allow_bare_ipv6=allow_bare_ipv6) is None
