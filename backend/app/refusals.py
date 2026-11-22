"""What a refusal may say about what the caller sent (rule 20).

A refusal answers in the server's words. It says **where**: the path to the field,
spelled with the schema's names, or with the caller's own keys, since an undeclared
field can only be named by its spelling (a key inside a mapping-typed field is named
too: rule 20 states that limit). It says **which rule**: the error type, the rule in
words, and the rule's own parameters (a bound, a pattern, the expected values). It
never carries a **value** the caller sent in a request body or a tool's arguments: not
as an echoed `input`, not inside a message, not inside a parameter.

Why every value and not the credentials among them: a refused value is exactly one
the server could not classify. A password pasted into the wrong field, a token under
a name no list holds, a secret inside an object or a list are all refused values, and
nothing about the refusal says which leaf is the credential. A test by name or by
position was tried twice (#7, then the four bodies in #9), and each time a shape
nobody listed got through. So the value goes, whole, wherever it sits.

The policy is three parts, one function each, so each can be broken on its own:

- `finding`: a validation finding keeps only the keys that say where and which rule
  (`FINDING_KEYS`). `input` and `url` never survive, nor does a key pydantic adds later.
- `context`: a finding's parameters keep only the keys the schema supplies
  (`SCHEMA_CONTEXT`). The others (`error`, `tag`, `attribute`, `tz_actual`, and so on)
  are what pydantic read from the input: a UUID parser's `found 'p' at 1` is a
  character of the value.
- `message`: pydantic's own message is rendered again from the type and the kept
  parameters, so it can't hold what `context` dropped. A custom validator's message
  is the validator's own words and is kept, unless it holds a string from the value,
  looked for recursively through the whole value, keys included (`_leaves`). A
  validator that formats the value into its message loses that message.

What the policy does not yet establish (rule 20; #34): a parameter's origin is read
from its error type's name, so a custom error raised under a built-in type's name
keeps its parameters. The MCP transport's refusals of a malformed envelope or of an
identifier it doesn't hold, and the MCP libraries' scalar and preformatted
diagnostics, are not rendered here.

The same rule binds a service's refusal (`DomainError`): its message is written by
the server and never formats in a submitted value. There is no value to strip there,
so it is a rule for the code that raises. `tests/test_refusal_redaction.py` drives the
shared fixture of credential-bearing shapes into every field of every request model
and every MCP tool, which is evidence for today's services, not a proof: a shape sent
alone never reaches a service behind a required sibling (#35).

Callers: REST's 422 handler (`app.main`), the MCP tool-error conversion and `_build`
(`app.mcp`), and the library log records written beside them (`app.log_hygiene`).
The MCP OAuth protocol routes answer in the protocol's own error bodies and are not
rendered here (`tests/test_refusal_redaction.py` says why, and holds them).
"""

import re
from collections.abc import Iterable, Iterator
from typing import Any

from pydantic import ValidationError
from pydantic_core import PydanticKnownError

#: The keys a finding keeps as they are: where (`loc`) and which rule (`type`). Its
#: `msg` and `ctx` are rebuilt by `message` and `context`; every other key is dropped.
FINDING_KEYS = ("type", "loc")

#: The parameters a pydantic error takes from the schema rather than the input: every
#: context key `pydantic_core` defines whose value the field's declaration fixes, for
#: pydantic's own error types only (`context`). A key not named here is dropped, so a
#: parameter pydantic adds later is withheld until someone decides it is the schema's.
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

#: The two types whose message is a custom validator's own words (`Value error, …`).
CUSTOM_MESSAGE_TYPES = frozenset({"value_error", "assertion_error"})

#: Stands for a withheld parameter while a message is rendered, then removed.
_WITHHELD = "\x00withheld\x00"
#: The clause that introduces a trailing withheld parameter: `, {error}`, `: {error}`,
#: `, error: {error}`, `, got {tz_actual}`, `, not {actual_length}`.
_TRAILING = re.compile(r"(?:,|:)?\s*(?:error:|got|not)?\s*'?" + re.escape(_WITHHELD) + r"'?$")


def _leaves(value: Any) -> Iterator[str]:
    """Every string in a submitted value, at any depth: each string, each mapping key,
    and each number spelled as text (a PIN is a number). Booleans and null are not
    things a message could have copied."""
    if isinstance(value, str):
        if value:
            yield value
    elif isinstance(value, bool) or value is None:
        return
    elif isinstance(value, int | float):
        yield str(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _leaves(key)
            yield from _leaves(item)
    elif isinstance(value, list | tuple | set | frozenset):
        for item in value:
            yield from _leaves(item)


def carries_value(text: str, value: Any) -> bool:
    """Whether `text` contains any string from `value`, looked for at every depth."""
    return any(leaf in text for leaf in _leaves(value))


def context(error_type: str, ctx: dict | None, value: Any) -> dict:
    """The parameters a refusal may show: the schema's (`SCHEMA_CONTEXT`), never what
    pydantic read from the input. A custom validator's `error` is the validator's own
    message, kept only while it holds nothing of the value (`carries_value`). A type
    `pydantic_core` doesn't know (a `PydanticCustomError`) keeps none: its parameters
    are whatever its code put there, under whatever names, so a name in
    `SCHEMA_CONTEXT` says nothing about where its value came from."""
    if not ctx or error_type not in _TEMPLATES:
        return {}
    kept = {key: item for key, item in ctx.items() if key in SCHEMA_CONTEXT}
    if error_type in CUSTOM_MESSAGE_TYPES and "error" in ctx:
        own = str(ctx["error"])
        if not carries_value(own, value):
            kept["error"] = own
    return kept


def message(error_type: str, msg: str, ctx: dict | None, kept: dict, value: Any) -> str:
    """The rule in words. Pydantic's own message (the one its type renders from `ctx`)
    is rendered again from `kept`, so what `context` withheld can't reach the caller
    through the sentence either. Anyone else's words (FastAPI's, a
    `PydanticCustomError`'s) stand while they hold nothing of the value, and are
    otherwise replaced by the type's own sentence, or a plain one."""
    if error_type in _TEMPLATES and msg == _render(error_type, ctx or {}, strip=False):
        return _render(error_type, kept)
    if not carries_value(msg, value):
        return msg
    return _render(error_type, kept) if error_type in _TEMPLATES else "Invalid value"


def _render(error_type: str, params: dict, *, strip: bool = True) -> str:
    """Pydantic's sentence for `error_type` from `params`; with `strip`, a parameter
    not in `params` is withheld: its trailing clause goes, and a mid-sentence one
    reads `…`."""
    template = _TEMPLATES[error_type]
    needed = set(re.findall(r"\{(\w+)\}", template)) - {"expected_plural"}
    full = {key: params.get(key, _WITHHELD) for key in needed}
    try:
        text = PydanticKnownError(error_type, full).message()  # type: ignore[arg-type]
    except TypeError:  # a withheld number pydantic wants as a number (`actual_length`)
        counts = [params[key] for key in _COUNTS if key in params]
        plural = "" if counts and counts[0] == 1 else "s"
        text = template.format(**full, expected_plural=plural)
    if not strip:
        return text
    text = _TRAILING.sub("", text)
    return text.replace(f"'{_WITHHELD}'", "…").replace(_WITHHELD, "…")


#: The parameters pydantic's plural ending follows.
_COUNTS = ("max_length", "min_length", "max_digits", "decimal_places", "whole_digits")


def _templates() -> dict[str, str]:
    from pydantic_core._pydantic_core import list_all_errors

    return {entry["type"]: entry["message_template_python"] for entry in list_all_errors()}


_TEMPLATES = _templates()


def finding(raw: dict) -> dict:
    """One validation finding as a refusal may show it (`FINDING_KEYS`), its
    parameters and message decided by `context` and `message` against the value it
    was raised on."""
    value = raw.get("input")
    error_type = str(raw.get("type", ""))
    kept = context(error_type, raw.get("ctx"), value)
    out = {key: raw[key] for key in FINDING_KEYS if key in raw}
    out["msg"] = message(error_type, str(raw.get("msg", "")), raw.get("ctx"), kept, value)
    if kept:
        out["ctx"] = kept
    return out


def findings(raw: Iterable[dict]) -> list[dict]:
    return [finding(entry) for entry in raw]


def sentence(exc: ValidationError, argument: str | None = None) -> str:
    """A validation failure as one line for a tool error (MCP): each finding as
    `invalid <path>: <rule>`, the path prefixed by the tool argument the fields came
    from when there is one. The REST 422's `detail`, said as text."""
    parts = []
    for entry in findings(exc.errors(include_url=False)):
        path = ".".join(str(part) for part in (argument, *entry.get("loc", ())) if part is not None)
        rule = entry["msg"].removeprefix("Value error, ")
        parts.append(f"invalid {path}: {rule}" if path else rule)
    return "; ".join(parts)
