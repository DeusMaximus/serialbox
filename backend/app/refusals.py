"""What a refusal may say, and what the server may keep of it (rule 20).

**The contract goes by where the text ends up** (the owner's answers on #34). What
goes back only to the caller who sent it may name the caller's own keys. What the
server keeps (a log record, a table) holds only text the server owns.

**A refusal is built from server-owned parts, and each part is server-owned because
of how it was made, never because of the name it travels under.** A refusal says
**where** (the path to the field), **which rule** (the error type, the rule in words,
and the rule's own parameters), and never carries a **value** the caller sent. The
parts, and what makes each one the server's:

- **The rule in words** is one of three things, and nothing else: the template
  pydantic declares for its own error type (`_TEMPLATES`), rendered again from the
  parameters kept below; a registered rule's own wording (`RULES`); or a fixed
  sentence (`UNREGISTERED`). Words written anywhere else (a validator's `ValueError`, a
  `PydanticCustomError`'s message, FastAPI's) are never shown, because nothing about
  them says where their text came from.
- **The parameters** are pydantic's own (`SCHEMA_CONTEXT`, for pydantic's own types),
  or a registered rule's registered ones. **A parameter is trusted when the declared
  schema states it** (`declared`): the schema of the route's body and parameters, of
  the tool's arguments, of the model a tool body builds, or of the JSON-RPC envelope
  states a length or numeric bound, a pattern, a container's kind, or a literal's or
  an enum's members, fixed when its class was defined. **A schema or an error context
  built from a request cannot use that trust**: a `Literal` made from another field's
  value, or a validator that raises pydantic's own error type with a submitted value in
  its context, is indistinguishable from the declared schema at runtime. So every
  validator a request schema runs is a registered rule (`VALIDATORS`), which
  `tests/test_refusal_provenance.py` holds for every request schema, every REST
  parameter and every MCP tool's arguments, and a parameter no declared schema states
  is also checked against every string the caller sent in the request (`Sent`): a
  backstop for code that walk cannot see. Where the request is not known (a kept
  record), only what the declared schema states is kept.
- **The type** is pydantic's own or a registered rule's, and `UNREGISTERED_TYPE`
  otherwise: a type's name has no better provenance than its words.
- **Where** is the path to the field. In a response it spells the caller's own keys
  (an undeclared key, a key inside a mapping-typed field), because that is the only
  way to say which field was wrong, and it goes back only to the caller who sent it.
  **In anything the server keeps** it is the schema's own name, an index, or
  `UNRECOGNISED_KEY` (`recorded_location`).
- **The MCP transport's JSON-RPC errors** keep their code and envelope, and their
  message is one the server registered (`jsonrpc_message`); `data` goes, except the
  parts of it the server rebuilds from its own constants (`jsonrpc_data`). The
  envelope refusal is rendered by this policy (`sentence`). The protocol has the
  server name back a request's `id`: that is the transport's, not a refusal's.

The same rule binds a service's refusal (`DomainError`): its message is written by
the server and never formats in a submitted value. There is no value to strip there,
so it is a rule for the code that raises.

Callers: REST's 422 handler (`app.main`), the MCP tool-error conversion and `_build`
(`app.mcp`), the MCP transport (`app.mcp_transport`), and the library log records
written beside them (`app.log_hygiene`). The MCP OAuth protocol routes answer in the
protocol's own error bodies and are not rendered here (rule 20 declares them).
"""

import bisect
import re
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from pydantic_core import PydanticCustomError, PydanticKnownError

from app.services.text import UNSTORABLE_MESSAGE

#: The keys a finding keeps as they are: where (`loc`). Its `type`, `msg` and `ctx` are
#: rebuilt by `finding`; every other key is dropped.
FINDING_KEYS = ("loc",)

#: The parameters a pydantic error takes from the schema rather than the input: every
#: context key `pydantic_core` defines whose value the field's declaration fixes, for
#: pydantic's own error types only. A key not named here is dropped, so a parameter
#: pydantic adds later is withheld until someone decides it is the schema's.
SCHEMA_CONTEXT = frozenset(
    {
        "class",
        "class_name",
        "decimal_places",
        "discriminator",
        "encoding",
        "expected",
        "expected_schemes",
        "expected_tags",
        "expected_version",
        "field_type",
        "ge",
        "gt",
        "le",
        "lt",
        "max_digits",
        "max_length",
        "method_name",
        "min_length",
        "multiple_of",
        "pattern",
        "tz_expected",
        "whole_digits",
    }
)

#: What a refusal says for an error type that is neither pydantic's nor registered.
UNREGISTERED = "Invalid value"

#: The type a finding carries in place of one that is neither pydantic's nor registered:
#: whoever raised the error chose its type, and could have built it from the input. The
#: browser has no words for it and shows the finding's `msg`, `UNREGISTERED`.
UNREGISTERED_TYPE = "unregistered"

#: What a kept record says in place of a key the server does not recognise.
UNRECOGNISED_KEY = "<unrecognised key>"

#: What the transport names back for a protocol version the SDK does not know.
UNRECOGNISED_VERSION = "unrecognised"


# --- registered rules ---------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """A rule a request schema's validator enforces, registered with its wording.

    `type` is what the finding carries, and what the browser's catalogue looks up
    (`validation.request.<type>`). `message` is the rule in the server's words, the
    sentence an MCP refusal and the API's `msg` show. A rule shows no parameter today;
    one that needs a bound registers it in `params`, fixed where the rule is declared,
    never taken from a request."""

    type: str
    message: str
    params: tuple[str, ...] = ()

    def error(self, **params: Any) -> PydanticCustomError:
        """The error a validator raises for this rule."""
        unknown = set(params) - set(self.params)
        if unknown:
            raise TypeError(f"{self.type} registers no parameter {sorted(unknown)}")
        return PydanticCustomError(self.type, self.message, params or None)


#: Text a database column cannot hold (`app.services.text`).
TEXT_UNSTORABLE = Rule("text_unstorable", UNSTORABLE_MESSAGE)

#: Every registered rule, by the type its findings carry.
RULES: dict[str, Rule] = {rule.type: rule for rule in (TEXT_UNSTORABLE,)}

#: Every validator a request schema may run, by `module.qualname`, with the rules it
#: raises. A validator not named here makes its schema fail
#: `test_every_validator_a_request_runs_is_registered`: its errors would otherwise
#: reach a refusal with parameters and words nobody has said are the server's.
VALIDATORS: dict[str, tuple[Rule, ...]] = {
    "app.schemas.base.RequestModel._text_is_storable": (TEXT_UNSTORABLE,),
}


# --- what the declared schema states ----------------------------------------------

#: The context keys a schema's own constraint is reported under, read off the same key
#: in the core schema: a length or numeric bound, a pattern, a decimal's digits.
_STATED = (
    "decimal_places",
    "ge",
    "gt",
    "le",
    "lt",
    "max_digits",
    "max_length",
    "min_length",
    "multiple_of",
    "pattern",
)

#: The container a length bound is on, as pydantic names it in `field_type`.
_FIELD_TYPES = {
    "dict": "Dictionary",
    "frozenset": "Frozenset",
    "list": "List",
    "set": "Set",
    "tuple": "Tuple",
}

#: What a declared schema states: (context key, the parameter as text) pairs.
Declared = frozenset[tuple[str, str]]


def _spelled(value: Any) -> str:
    return str(value)


def _expected(node: dict) -> str | None:
    """A literal's or an enum's members as pydantic names them in `expected`: the
    node's own validator refusing an object no member equals."""
    from pydantic_core import SchemaValidator

    standalone = {key: item for key, item in node.items() if key not in ("ref", "metadata")}
    try:
        SchemaValidator(standalone).validate_python(_NoMember())  # type: ignore[arg-type]
    except ValidationError as exc:
        for error in exc.errors(include_url=False):
            expected = (error.get("ctx") or {}).get("expected")
            if expected is not None:
                return _spelled(expected)
    except Exception:  # a node that cannot stand alone states nothing
        return None
    return None


class _NoMember:
    """Equal to no literal's or enum's member."""


def _tags(node: dict) -> set[tuple[str, str]]:
    """A tagged union's discriminator and its tags as pydantic names them, when both
    are text; a discriminator path or function, or a tag of another kind, states
    nothing here."""
    name = node.get("discriminator")
    tags = list(node.get("choices") or ())
    if not isinstance(name, str) or not all(isinstance(tag, str) for tag in tags):
        return set()
    return {
        ("discriminator", f"'{name}'"),
        ("expected_tags", ", ".join(f"'{tag}'" for tag in tags)),
    }


def declared(*schemas: Any) -> Declared:
    """Every parameter the declared `schemas` state (pydantic core schemas, read at any
    depth, their definitions included): each node's own bounds (`_STATED`), the kind of
    container a length bound is on (`field_type`), each literal's or enum's members
    (`expected`), and a tagged union's discriminator and tags. A parameter a refusal
    carries that equals one of these is the schema's by construction, whatever the
    caller sent."""
    stated: set[tuple[str, str]] = set()
    stack: list[Any] = list(schemas)
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            kind = node.get("type")
            for key in _STATED:
                if key in node and node[key] is not None:
                    stated.add((key, _spelled(node[key])))
            if kind in _FIELD_TYPES and ("min_length" in node or "max_length" in node):
                stated.add(("field_type", _FIELD_TYPES[kind]))
            if kind in ("literal", "enum"):
                expected = _expected(node)
                if expected is not None:
                    stated.add(("expected", expected))
            if kind == "tagged-union":
                stated |= _tags(node)
            stack.extend(item for key, item in node.items() if key != "serialization")
        elif isinstance(node, list | tuple):
            stack.extend(node)
    return frozenset(stated)


# --- what the caller sent -----------------------------------------------------------


def _leaves(value: Any, seen: set[int] | None = None) -> Iterator[str]:
    """Every string in a submitted value, at any depth: each string, each mapping key,
    and each number spelled as text (a PIN is a number). Booleans and null are not
    things a parameter could have copied. Iterative, so a deeply nested body is not a
    recursion error inside a refusal. A container already in `seen` (by identity) is
    not walked again, so a finding's input that is part of the request costs nothing."""
    seen = set() if seen is None else seen
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if item:
                yield item
        elif isinstance(item, bool) or item is None:
            continue
        elif isinstance(item, int | float):
            yield str(item)
        elif isinstance(item, dict | list | tuple | set | frozenset):
            if id(item) in seen:
                continue
            seen.add(id(item))
            if isinstance(item, dict):
                for key, inner in item.items():
                    stack.append(key)
                    stack.append(inner)
            else:
                stack.extend(item)


def carries_value(text: str, value: Any) -> bool:
    """Whether `text` contains any string from `value`, looked for at every depth."""
    return any(leaf in text for leaf in _leaves(value))


class Sent:
    """Every string one request carried (`_leaves`), collected once per refusal. Found
    in a parameter's text by looking up the text's own substrings, one length the
    request's strings have at a time, so the cost follows the parameter, not the
    request; a text long enough that this costs more than the request has strings is
    searched for each string instead. Each distinct text is searched once."""

    def __init__(self, *values: Any) -> None:
        self._seen: set[int] = set()
        self.leaves: set[str] = set()
        self._lengths: list[int] = []
        self._found: dict[str, bool] = {}
        for value in values:
            self.add(value)

    def add(self, value: Any) -> None:
        for leaf in _leaves(value, self._seen):
            if leaf in self.leaves:
                continue
            self.leaves.add(leaf)
            self._found.clear()
            at = bisect.bisect_left(self._lengths, len(leaf))
            if at == len(self._lengths) or self._lengths[at] != len(leaf):
                self._lengths.insert(at, len(leaf))

    def found_in(self, text: str) -> bool:
        """Whether any string the request carried is in `text`."""
        found = self._found.get(text)
        if found is None:
            found = self._found[text] = self._search(text)
        return found

    def _search(self, text: str) -> bool:
        size = len(text)
        lengths = self._lengths[: bisect.bisect_right(self._lengths, size)]
        if size * len(lengths) > len(self.leaves):
            return any(leaf in text for leaf in self.leaves)
        return any(
            text[start : start + length] in self.leaves
            for length in lengths
            for start in range(size - length + 1)
        )


#: Stands for a request the policy is not handed: a kept record sees only findings, so
#: it keeps only the parameters the declared schema states.
UNSEEN = Sent()


# --- one finding --------------------------------------------------------------------


def _templates() -> dict[str, str]:
    from pydantic_core._pydantic_core import list_all_errors

    return {entry["type"]: entry["message_template_python"] for entry in list_all_errors()}


#: Pydantic's own error types and the template each renders its message from.
_TEMPLATES = _templates()


def kept(error_type: str, ctx: dict | None, sent: Sent, stated: Declared) -> dict:
    """The parameters a refusal may show. A registered rule's are its registered
    ones; pydantic's own types' are `SCHEMA_CONTEXT`; anything else shows none. Of
    those, a parameter the declared schema states (`stated`) is kept; any other goes to
    the backstop, which withholds it when it carries any string the caller sent
    (`sent`), and always when the request is `UNSEEN`."""
    if not ctx:
        return {}
    rule = RULES.get(error_type)
    if rule is not None:
        names: Collection[str] = rule.params
    elif error_type in _TEMPLATES:
        names = SCHEMA_CONTEXT
    else:
        return {}
    return {
        key: item for key, item in ctx.items() if key in names and _trusted(key, item, sent, stated)
    }


def _trusted(key: str, item: Any, sent: Sent, stated: Declared) -> bool:
    if (key, _spelled(item)) in stated:
        return True
    return sent is not UNSEEN and not sent.found_in(str(item))


def message(error_type: str, params: dict) -> str:
    """The rule in words: a registered rule's wording, pydantic's template for its own
    type rendered from `params` alone, or `UNREGISTERED`. Never the words the error
    arrived with."""
    rule = RULES.get(error_type)
    if rule is not None:
        return _format(rule.message, params)
    if error_type in _TEMPLATES:
        return _render(error_type, params)
    return UNREGISTERED


#: Stands for a withheld parameter while a message is rendered, then removed.
_WITHHELD = "\x00withheld\x00"
#: The clause that introduces a trailing withheld parameter: `, {error}`, `: {error}`,
#: `, error: {error}`, `, got {tz_actual}`, `, not {actual_length}`.
_TRAILING = re.compile(r"(?:,|:)\s*(?:error:\s*|got\s+|not\s+)?'?" + re.escape(_WITHHELD) + r"'?$")
#: The parameters pydantic's plural ending follows.
_COUNTS = ("max_length", "min_length", "max_digits", "decimal_places", "whole_digits")


def _format(template: str, params: dict) -> str:
    needed = set(re.findall(r"\{(\w+)\}", template))
    return _strip(template.format(**{key: params.get(key, _WITHHELD) for key in needed}))


def _render(error_type: str, params: dict) -> str:
    """Pydantic's sentence for `error_type` from `params`; a parameter not in
    `params` is withheld: its trailing clause goes, and a mid-sentence one reads
    `…`."""
    template = _TEMPLATES[error_type]
    needed = set(re.findall(r"\{(\w+)\}", template)) - {"expected_plural"}
    full = {key: params.get(key, _WITHHELD) for key in needed}
    try:
        text = PydanticKnownError(error_type, full).message()  # type: ignore[arg-type]
    except TypeError:  # a withheld number pydantic wants as a number (`actual_length`)
        counts = [params[key] for key in _COUNTS if key in params]
        plural = "" if counts and counts[0] == 1 else "s"
        text = template.format(**full, expected_plural=plural)
    return _strip(text)


def _strip(text: str) -> str:
    text = _TRAILING.sub("", text)
    return text.replace(f"'{_WITHHELD}'", "…").replace(_WITHHELD, "…")


def finding(raw: dict, sent: Sent, stated: Declared) -> dict:
    """One validation finding as a refusal may show it: where (`FINDING_KEYS`), its
    type, and its parameters and words decided by `kept` and `message`. `sent` is
    every string of the request the finding came from, its own `input` included."""
    error_type = str(raw.get("type", ""))
    params = kept(error_type, raw.get("ctx"), sent, stated)
    known = error_type in RULES or error_type in _TEMPLATES
    out = {"type": error_type if known else UNREGISTERED_TYPE}
    out.update((key, raw[key]) for key in FINDING_KEYS if key in raw)
    out["msg"] = message(error_type, params)
    if params:
        out["ctx"] = params
    return out


def findings(raw: Iterable[dict], *, sent: Any, stated: Declared) -> list[dict]:
    """Every finding of one refusal. `sent` is what the caller sent (a body, a tool's
    arguments), searched at every depth; each finding's `input` joins it, so a
    parameter that carries another field's value is withheld too. `UNSEEN` where the
    request is not known. `stated` is what the declared schema states (`declared`).
    The request's strings are collected once, however many findings there are."""
    entries = list(raw)
    if sent is UNSEEN:
        return [finding(entry, UNSEEN, stated) for entry in entries]
    collected = Sent(sent)
    for entry in entries:
        collected.add(entry.get("input"))
    return [finding(entry, collected, stated) for entry in entries]


def sentence(
    exc: ValidationError, argument: str | None = None, *, sent: Any, stated: Declared
) -> str:
    """A validation failure as one line for a tool error (MCP): each finding as
    `invalid <path>: <rule>`, the path prefixed by the tool argument the fields came
    from when there is one. The REST 422's `detail`, said as text."""
    parts = []
    for entry in findings(exc.errors(include_url=False), sent=sent, stated=stated):
        path = ".".join(str(part) for part in (argument, *entry.get("loc", ())) if part is not None)
        rule = entry["msg"]
        parts.append(f"invalid {path}: {rule}" if path else rule)
    return "; ".join(parts)


# --- what the server keeps ----------------------------------------------------------


def recorded_location(loc: Iterable[Any], recognised: Collection[str]) -> tuple:
    """A finding's path as a kept record may spell it: an index, a name the server
    recognises (`recognised`: the names its schemas declare), or `UNRECOGNISED_KEY`
    for any other key, which is the caller's own spelling."""
    return tuple(
        part
        if isinstance(part, int) and not isinstance(part, bool)
        else (part if isinstance(part, str) and part in recognised else UNRECOGNISED_KEY)
        for part in loc
    )


def schema_names(schema: Any) -> set[str]:
    """Every property name a JSON schema declares, at any depth (its `$defs`
    included): the names a request schema or a tool's input recognises."""
    names: set[str] = set()
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            properties = node.get("properties")
            if isinstance(properties, dict):
                names.update(key for key in properties if isinstance(key, str))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return names


# --- the MCP transport's JSON-RPC errors --------------------------------------------

#: The library's fixed sentences the transport may send as they are: each a literal in
#: the MCP SDK's source, so the text is the library's, never the caller's. A message
#: equal to one of these stands; any other is replaced (`jsonrpc_message`).
JSONRPC_FIXED = frozenset(
    {
        "Bad Request: Missing session ID",
        "Body must be a single JSON-RPC request or notification object",
        "Conflict: Only one SSE stream is allowed per session",
        "Error handling POST request",
        "Error replaying events",
        "Internal server error",
        "Invalid request parameters",
        "Method Not Allowed",
        "Method Not Allowed: Session termination not supported",
        "Method not found",
        "Not Acceptable: Client must accept application/json",
        "Not Acceptable: Client must accept both application/json and text/event-stream",
        "Not Acceptable: Client must accept text/event-stream",
        "Not Found: Invalid or expired session ID",
        "Not Found: Session has been terminated",
        "Parse error",
        "Session not found",
        "Session terminated before the request completed",
        "Too many open sessions",
        "Unsupported Media Type: Content-Type must be application/json",
        "Unsupported protocol version",
        "params._meta must be an object carrying the required "
        "'io.modelcontextprotocol/protocolVersion' and "
        "'io.modelcontextprotocol/clientCapabilities' envelope keys",
        "the protocol-version envelope value must be a string",
    }
)

#: A library message that names what it could not find after a fixed prefix: the
#: prefix's sentence is what the transport sends instead, without the name.
JSONRPC_PREFIXED = {
    "Resource not found: ": "Resource not found",
    "Unknown prompt: ": "Unknown prompt",
    "Unknown tool: ": "Unknown tool",
}

#: The prefix of the SDK's envelope refusal, which `pydantic`'s text follows.
ENVELOPE_REFUSAL = "Validation error: "

#: Each JSON-RPC error code's own sentence, sent when the library's message is
#: neither fixed nor prefixed: the JSON-RPC and MCP specifications' names for them.
JSONRPC_SENTENCES = {
    -32700: "Parse error",
    -32600: "Invalid request",
    -32601: "Method not found",
    -32602: "Invalid params",
    -32603: "Internal error",
    -32000: "Connection closed",
    -32001: "Request timed out",
    -32002: "Resource not found",
    -32020: "Header mismatch",
    -32021: "Missing required client capability",
    -32022: "Unsupported protocol version",
    -32042: "URL elicitation required",
}

#: A code `JSONRPC_SENTENCES` does not name.
JSONRPC_REFUSED = "Request refused"


def jsonrpc_message(
    code: Any,
    library: Any,
    envelope: ValidationError | None = None,
    sent: Any = None,
    stated: Declared = frozenset(),
) -> str:
    """The message the transport sends for one JSON-RPC error: the library's own when
    it is a fixed sentence (`JSONRPC_FIXED`); the envelope refusal rendered by this
    policy when the SDK refused the envelope and `envelope` is that refusal again;
    otherwise the sentence the message's prefix or the code stands for. `sent` is the
    body the envelope came in, for `findings`' backstop, and `stated` what the
    envelope's declared schema states."""
    if isinstance(library, str):
        if library in JSONRPC_FIXED:
            return library
        if library.startswith(ENVELOPE_REFUSAL) and envelope is not None:
            return ENVELOPE_REFUSAL + sentence(envelope, sent=sent, stated=stated)
        for prefix, replacement in JSONRPC_PREFIXED.items():
            if library.startswith(prefix):
                return replacement
    return (
        JSONRPC_SENTENCES.get(code, JSONRPC_REFUSED) if isinstance(code, int) else JSONRPC_REFUSED
    )


def jsonrpc_data(code: Any, data: Any) -> Any:
    """What an error's `data` may carry: for an unsupported protocol version, the
    versions this server supports and the requested one only when it is a version the
    SDK knows (so equal to a constant of its own); for anything else, nothing."""
    from mcp_types.jsonrpc import UNSUPPORTED_PROTOCOL_VERSION
    from mcp_types.version import KNOWN_PROTOCOL_VERSIONS, MODERN_PROTOCOL_VERSIONS

    if code == UNSUPPORTED_PROTOCOL_VERSION and isinstance(data, dict):
        requested = data.get("requested")
        return {
            "supported": list(MODERN_PROTOCOL_VERSIONS),
            "requested": requested
            if requested in KNOWN_PROTOCOL_VERSIONS
            else UNRECOGNISED_VERSION,
        }
    return None
