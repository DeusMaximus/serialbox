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
- **The parameters** are pydantic's own, for pydantic's own types, under the keys
  `declared` reads, or a registered rule's registered ones. **A parameter is shown only
  when it is one of the server's public declarations, fixed before the first request**
  (#67): what each route's inputs, each tool's arguments, each request model and the
  JSON-RPC envelope state (`declared`: a length or numeric bound, a pattern, a
  container's kind, a literal's or an enum's members, a tagged union's discriminator and
  tags), read once when the app is built and kept as an immutable snapshot, and each
  registered rule's own registered values (`Rule.params`). The refusal shows the
  snapshot's constant, never the object the error carried. **Any other parameter is
  withheld**, in the response and in every kept record alike, and the request is never
  searched: a schema or an error context built from a request is indistinguishable from
  a declared one at runtime, and no search of what the caller sent can prove where a
  text came from (a transformed copy of an argument is in no request). So every
  validator a request schema runs is a registered rule (`VALIDATORS`), which
  `tests/test_refusal_provenance.py` holds for every request schema, every REST
  parameter and every MCP tool's arguments; a tool body builds only a request model the
  snapshot holds (`app.mcp._build`); and a choice that depends on data is checked in the
  service, with a registered sentence.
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

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from pydantic import ValidationError
from pydantic_core import PydanticCustomError, PydanticKnownError

from app.services.text import UNSTORABLE_MESSAGE

#: The keys a finding keeps as they are: where (`loc`). Its `type`, `msg` and `ctx` are
#: rebuilt by `finding`; every other key is dropped.
FINDING_KEYS = ("loc",)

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

#: Fixed service refusals under record.invalid. These checks depend on a
#: combination of filters, stored state or the final label.
LIST_RULES: Mapping[str, str] = MappingProxyType(
    {
        "all_sections": "all_sections requires a search without an entry or section_id.",
        "parts": "The parts filter requires the parts entry.",
        "role": "role must name a system role.",
    }
)

CONTAINMENT_RULES: Mapping[str, str] = MappingProxyType(
    {
        "loop": "S1: parent_item_id would create an installation loop.",
        "dated_loop": "S1: these dates would create an installation loop.",
        "integrity": "S1: integrity error, the stored installation tree contains a loop.",
        "installed": "Rule 1: the item already has an open installation.",
        "loose": "The item must have an open installation.",
        "same": "A move must change parent_item_id or slot_id.",
        "part": "Rule 1: only a part can be installed.",
        "parent": "Rule 1: parent_item_id cannot name an accessory.",
        "placement": "S2: an installed item cannot have its own placement.",
        "assignment": "S3: an installed item cannot have its own assignment or support.",
        "occupied": "S6: slot_id is occupied by another item.",
        "overlap": "S7: known installation dates overlap for the item or slot.",
        "order": "S14: an interval cannot end before it began.",
        "orphan": "S18: an installed event must open an installation.",
        "removed": "S19: an open installation cannot occupy a removed slot.",
        "slot": "slot_id must belong to the parent.",
        "open": "closed_at cannot be amended on an open installation.",
        "archived": "An archived item cannot take part in this operation.",
    }
)


ACQUISITION_RULES: Mapping[str, str] = MappingProxyType(
    {
        "currency": "Use a listed ISO 4217 currency with a defined minor unit.",
        "decimal": "Use nonnegative decimal text within the currency's precision.",
        "range": "The amount in minor units must fit a signed bigint.",
        "shares": "S8: explicit shares require a known amount and must fit the line.",
        "funding": "S10: only an item line funds items and it must fund at least one.",
        "assembly": "S10: an assembly cannot be funded.",
        "snapshot": "S16: the snapshot must be in a different currency from the receipt.",
        "reference": "S17: the tenant must have a reference currency.",
    }
)

EVENT_DATE_RULES: Mapping[str, str] = MappingProxyType(
    {
        field: f"{field} cannot be later than tomorrow in UTC."
        for key in ("occurred_at", "opened_at", "closed_at")
        for field in (key, key + "_latest")
    }
)

ITEM_RULES: Mapping[str, str] = MappingProxyType(
    {
        "last_verified_on": "last_verified_on cannot be cleared or moved to an earlier day.",
        "last_verified_on_future": "last_verified_on cannot be later than tomorrow in UTC.",
        "asset_tag": "asset_tag must use printable ASCII without path separators.",
        "asset_tag_prefix": "asset_tag_prefix must use printable ASCII without path separators.",
    }
)


@dataclass(frozen=True)
class Rule:
    """A rule a request schema's validator enforces, registered with its wording.

    `type` is what the finding carries, and what the browser's catalogue looks up
    (`validation.request.<type>`). `message` is the rule in the server's words, the
    sentence an MCP refusal and the API's `msg` show. A rule shows no parameter today;
    one that needs a bound registers its **value** in `params`, fixed where the rule is
    declared, never taken from a request (#67): a registered name is not permission to
    show whatever travels under it. The error carries the registered values, and a
    refusal shows a parameter only when it equals its registered value, and then shows
    the registered constant."""

    type: str
    message: str
    params: Mapping[str, str | int | float | bool] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        values = dict(self.params)
        for name, value in values.items():
            if type(value) not in _CONSTANT_TYPES:
                raise TypeError(f"{self.type} registers {name} as something not a constant")
        object.__setattr__(self, "params", MappingProxyType(values))

    def error(self) -> PydanticCustomError:
        """The error a validator raises for this rule, carrying its registered values."""
        return PydanticCustomError(self.type, self.message, dict(self.params) or None)


#: The types a registered value may have: immutable, and rendered as they are.
_CONSTANT_TYPES = (str, int, float, bool)

#: Text a database column cannot hold (`app.services.text`).
TEXT_UNSTORABLE = Rule("text_unstorable", UNSTORABLE_MESSAGE)

#: Every registered rule, by the type its findings carry. Read-only: a rule is
#: registered here, in code, and nowhere at run time.
RULES: Mapping[str, Rule] = MappingProxyType({rule.type: rule for rule in (TEXT_UNSTORABLE,)})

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

#: What a declared schema states: each parameter as text, under its context key, mapped
#: to the constant the declaration holds. A refusal looks a parameter up by its text and
#: shows the constant, never the object the error carried. Read-only.
Declared = Mapping[tuple[str, str], Any]

#: States nothing: a refusal rendered against it shows no parameter of pydantic's.
NOTHING: Declared = MappingProxyType({})

#: The types a declared constant is kept as: immutable values a refusal renders as they
#: are. Any other is kept as its text.
_KEPT_AS_IS = (str, int, float, bool)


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
    (`expected`), and a tagged union's discriminator and tags. Read when the server
    builds its snapshot of what it declares (`app.mcp.freeze_declarations`, the app's
    routes in `app.main`, the envelope in `app.mcp_transport`), never for a request: what
    it returns is a copy, so a schema changed afterwards changes nothing in it."""
    stated: dict[tuple[str, str], Any] = {}

    def state(key: str, value: Any) -> None:
        constant = value if type(value) in _KEPT_AS_IS else _spelled(value)
        stated.setdefault((key, _spelled(value)), constant)

    stack: list[Any] = list(schemas)
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            kind = node.get("type")
            for key in _STATED:
                if key in node and node[key] is not None:
                    state(key, node[key])
            if kind in _FIELD_TYPES and ("min_length" in node or "max_length" in node):
                state("field_type", _FIELD_TYPES[kind])
            if kind in ("literal", "enum"):
                expected = _expected(node)
                if expected is not None:
                    state("expected", expected)
            if kind == "tagged-union":
                for key, value in _tags(node):
                    state(key, value)
            stack.extend(item for key, item in node.items() if key != "serialization")
        elif isinstance(node, list | tuple):
            stack.extend(node)
    return MappingProxyType(stated)


def union(*parts: Declared) -> Declared:
    """What several declarations state together, read-only."""
    merged: dict[tuple[str, str], Any] = {}
    for part in parts:
        for key, constant in part.items():
            merged.setdefault(key, constant)
    return MappingProxyType(merged)


# --- one finding --------------------------------------------------------------------


def _templates() -> dict[str, str]:
    from pydantic_core._pydantic_core import list_all_errors

    return {entry["type"]: entry["message_template_python"] for entry in list_all_errors()}


#: Pydantic's own error types and the template each renders its message from.
_TEMPLATES = _templates()


def kept(error_type: str, ctx: dict | None, stated: Declared) -> dict:
    """The parameters a refusal may show, each the server's own constant (#67). A
    registered rule shows a parameter it registered whose text is its registered value's,
    as that value. Pydantic's own types show a parameter whose key and text the
    declaration states (`stated`), as the constant the declaration holds. Anything else
    is withheld: an undeclared parameter, whatever it holds, and every parameter of a type
    that is neither pydantic's nor registered."""
    if not ctx:
        return {}
    rule = RULES.get(error_type)
    if rule is not None:
        declared_here: Declared = {
            (name, _spelled(value)): value for name, value in rule.params.items()
        }
    elif error_type in _TEMPLATES:
        declared_here = stated
    else:
        return {}
    shown = {}
    for key, item in ctx.items():
        spelled = _text(item)
        if spelled is not None and (key, spelled) in declared_here:
            shown[key] = declared_here[(key, spelled)]
    return shown


def _text(item: Any) -> str | None:
    """A parameter's text, to look up among the declared ones; None when it has none
    (an object whose `__str__` fails is withheld, not a failed refusal)."""
    try:
        return _spelled(item)
    except Exception:
        return None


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


def finding(raw: dict, stated: Declared) -> dict:
    """One validation finding as a refusal may show it: where (`FINDING_KEYS`), its
    type, and its parameters and words decided by `kept` and `message`."""
    error_type = str(raw.get("type", ""))
    params = kept(error_type, raw.get("ctx"), stated)
    known = error_type in RULES or error_type in _TEMPLATES
    out = {"type": error_type if known else UNREGISTERED_TYPE}
    out.update((key, raw[key]) for key in FINDING_KEYS if key in raw)
    out["msg"] = message(error_type, params)
    if params:
        out["ctx"] = params
    return out


def findings(raw: Iterable[dict], *, stated: Declared) -> list[dict]:
    """Every finding of one refusal, each rendered against `stated`, what the server
    declared for the schema the findings came from (`declared`). Nothing of the request
    is read: the work follows the findings and what they show."""
    return [finding(entry, stated) for entry in raw]


def sentence(exc: ValidationError, argument: str | None = None, *, stated: Declared) -> str:
    """A validation failure as one line for a tool error (MCP): each finding as
    `invalid <path>: <rule>`, the path prefixed by the tool argument the fields came
    from when there is one. The REST 422's `detail`, said as text."""
    parts = []
    for entry in findings(exc.errors(include_url=False), stated=stated):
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
    stated: Declared = NOTHING,
) -> str:
    """The message the transport sends for one JSON-RPC error: the library's own when
    it is a fixed sentence (`JSONRPC_FIXED`); the envelope refusal rendered by this
    policy when the SDK refused the envelope and `envelope` is that refusal again;
    otherwise the sentence the message's prefix or the code stands for. `stated` is what
    the envelope's declared schema states."""
    if isinstance(library, str):
        if library in JSONRPC_FIXED:
            return library
        if library.startswith(ENVELOPE_REFUSAL) and envelope is not None:
            return ENVELOPE_REFUSAL + sentence(envelope, stated=stated)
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
