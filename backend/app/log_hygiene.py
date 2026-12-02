"""Credential-free access and authentication diagnostics (T10), and the MCP
libraries' diagnostics as rule 20 lets the server keep them (#9, #34).

The record factory runs before any handler can format or copy credentials. The
app installs it before constructing the authentication libraries. Logging handler
configuration does not replace the record factory. Requests and OAuth
protocol decisions are untouched; nginx owns its separate request log format.

A log record is something the server keeps, so it holds only text the server owns
(rule 20). The MCP libraries' records are written by code this repository doesn't
own, and their words carry what the caller sent in three ways: a structured argument
(a tool's arguments), a scalar argument (a tool name, a resource URI), and a message
formatted before it reached the logger (an unknown session ID). Nothing about a
record says which of its parts came from the caller, so the policy is by
registration, and it fails closed:

- **A registered record** (`LIBRARY_RECORDS`: its message template, read from the
  library's source) keeps its words, and each of its arguments goes through the
  policy registered for its position: a declared tool's name, or validation findings
  rendered by `app.refusals` with their location as a kept record may spell it and only
  the parameters a declared tool's arguments state (#64): the record is written without
  the call, so nothing it holds can be checked against what the caller sent.
- **Any other record** keeps its logger, level and code location, and its words and
  arguments are replaced by `WITHHELD`.
- **An exception** on either keeps its traceback's frames and its type, and loses its
  message (`_frames`), which is as likely to quote the input as any other text.

The authentication libraries' records keep only their severity and source, as T10
decided.

The process's other libraries are held the same way (#69):

- **The HTTP clients** (`httpx`, `httpx2`) write one record per request. It keeps the
  method, the status, the protocol version and the status's standard phrase, and the
  URL only when it is one the server named (`name_outgoing_url`: the configured
  issuer's discovery document and the endpoints that document names). Any other URL
  was chosen by someone else (a CIMD client's document, the key set it names) and is
  `OMITTED`. Their transports (`httpcore`, `httpcore2`) keep their code location only.
- **asyncio** keeps the sentence its exception handler was given when it is one this
  module registers (`ASYNCIO_SENTENCES`), and drops the context it appends (a task, a
  future, a callback, each as its repr). **concurrent.futures** keeps its registered
  records (`FUTURES_RECORDS`) with a future's description withheld.
- **An exception** on any of those, on `uvicorn.error` (a route's "Exception in ASGI
  application" included) and on the app's own loggers (`serialbox.*`) keeps its frames
  and type, never its message (`_frames`): a database error quotes its statement's
  parameters, and a parser's error the bytes it was sent.
"""

import logging
import traceback
from collections.abc import Callable, Mapping
from http import HTTPStatus
from typing import Any

import httpx
from pydantic import ValidationError

from app.auth.registry import kept_method
from app.refusals import UNRECOGNISED_KEY, UNSEEN, findings, recorded_location

#: What a library diagnostic says in place of a structured value it was handed.
OMITTED = "<omitted>"

#: What an unregistered MCP library record says, with its code location.
WITHHELD = "MCP library diagnostic at %s; its words are withheld (rule 20)"

#: What an unregistered record of the process's other libraries says, with its code
#: location (#69).
DIAGNOSTIC_WITHHELD = "Library diagnostic at %s; its words are withheld (rule 20)"


def _is_findings(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(item, dict) and "type" in item and "loc" in item for item in value)
    )


def _tool_name(value: Any) -> Any:
    """A tool name, kept when the server declares that tool (the registry's own
    text), else the marker."""
    from app.auth.registry import MCP_TOOL_SCOPES

    return value if isinstance(value, str) and value in MCP_TOOL_SCOPES else UNRECOGNISED_KEY


def _findings(value: Any) -> Any:
    """Validation findings as `app.refusals` renders them, each location spelled with
    the names the declared tools recognise (rule 20: a kept record never holds a key in
    the caller's spelling). The record is written without the call it refused, so a
    finding keeps only the parameters a declared tool's arguments state, and the request
    is `UNSEEN`: nothing hands it the call through a second channel. Anything else, a
    string included, is withheld."""
    if isinstance(value, ValidationError):
        value = value.errors(include_url=False)
    if not _is_findings(value):
        return OMITTED
    from app.mcp import declared_parameter_names, declared_tool_parameters

    recognised = declared_parameter_names()
    return [
        {**entry, "loc": recorded_location(entry.get("loc", ()), recognised)}
        for entry in findings(value, sent=UNSEEN, stated=declared_tool_parameters())
    ]


#: The MCP libraries' records that keep their words: each message template exactly as
#: the library's source writes it, with the policy for each of its arguments. FastMCP
#: writes the first beside every refused tool call (`server.call_tool`).
LIBRARY_RECORDS: dict[str, tuple[Callable[[Any], Any], ...]] = {
    "Invalid arguments for tool %r: %s": (_tool_name, _findings),
}


#: The loggers of the MCP transport's libraries: the SDK, FastMCP, and the event-stream
#: response the SDK sends through, which logs every chunk before it leaves.
LIBRARY_LOGGERS = ("fastmcp", "mcp", "mcp_types", "sse_starlette")


def _library(name: str) -> bool:
    return name.split(".", 1)[0] in LIBRARY_LOGGERS


def _under(name: str, loggers: tuple[str, ...]) -> bool:
    """`name` is one of `loggers` or a child of one."""
    return any(name == logger or name.startswith(logger + ".") for logger in loggers)


def _omitted(_value: Any) -> str:
    return OMITTED


def _location(record: logging.LogRecord) -> str:
    return f"{record.name}.{record.funcName}:{record.lineno}"


def _registered(
    record: logging.LogRecord,
    registry: Mapping[str, tuple[Callable[[Any], Any], ...]],
    withheld: str,
) -> None:
    """Keep a registered record's words, each argument through its policy; any other
    record says `withheld` with its code location."""
    policies = registry.get(record.msg) if isinstance(record.msg, str) else None
    args = record.args if isinstance(record.args, tuple) else ()
    if policies is not None and len(policies) == len(args):
        record.args = tuple(policy(arg) for policy, arg in zip(policies, args, strict=True))
    else:
        record.msg = withheld
        record.args = (_location(record),)


# --- the HTTP clients (#69) ----------------------------------------------------------

#: The HTTP clients' loggers, and their transports'.
HTTP_CLIENT_LOGGERS = ("httpx", "httpx2")
HTTP_TRANSPORT_LOGGERS = ("httpcore", "httpcore2")

#: The record both clients write after each response, as their source writes it:
#: method, URL, protocol version, status, reason phrase.
HTTP_REQUEST_RECORD = 'HTTP Request: %s %s "%s %d %s"'

#: The protocol versions a record keeps as written.
HTTP_VERSIONS = frozenset({"HTTP/0.9", "HTTP/1.0", "HTTP/1.1", "HTTP/2", "HTTP/3"})

#: The outgoing URLs a record may name, as `httpx` spells them.
_NAMED_URLS: set[str] = set()


def _url_text(value: Any) -> str | None:
    try:
        return str(httpx.URL(str(value)))
    except (httpx.InvalidURL, TypeError, ValueError):
        return None


def name_outgoing_url(url: str) -> None:
    """Let an HTTP client's record name `url`: the server chose it, from configuration
    or from a document fetched from a URL it chose (`OidcProvider`). Nothing a request
    carries is ever named here."""
    text = _url_text(url)
    if text is not None:
        _NAMED_URLS.add(text)


def _kept_url(value: Any) -> str:
    text = _url_text(value)
    return text if text is not None and text in _NAMED_URLS else OMITTED


def _standard_phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return ""


def _outgoing_request(record: logging.LogRecord) -> None:
    """An HTTP client's request record: the method as a declared verb, the URL when the
    server named it, the version when it is one, the status, and the status's standard
    phrase rather than the one the other end sent. Any other record is withheld."""
    args = record.args if isinstance(record.args, tuple) else ()
    if record.msg == HTTP_REQUEST_RECORD and len(args) == 5 and type(args[3]) is int:
        method, url, version, status, _phrase = args
        kept_version = version if isinstance(version, str) and version in HTTP_VERSIONS else OMITTED
        record.args = (
            kept_method(method),
            _kept_url(url),
            kept_version,
            status,
            _standard_phrase(status),
        )
    else:
        record.msg = DIAGNOSTIC_WITHHELD
        record.args = (_location(record),)


# --- asyncio and concurrent.futures (#69) ---------------------------------------------

#: The sentences asyncio's exception handler keeps: the `message` asyncio wrote, as the
#: first line of its record. The lines after it are the context it appends, each value
#: as its repr (a task's repr names its exception's message), and are dropped.
ASYNCIO_SENTENCES = frozenset(
    {
        "Task exception was never retrieved",
        "Future exception was never retrieved",
        "Task was destroyed but it is pending!",
        "Unhandled error in exception handler",
        "unhandled exception during asyncio.run() shutdown",
    }
)


def _asyncio(record: logging.LogRecord) -> None:
    message = record.msg if isinstance(record.msg, str) else None
    head = message.split("\n", 1)[0] if message is not None else None
    if head in ASYNCIO_SENTENCES and not record.args:
        record.msg = head
        record.args = ()
    else:
        record.msg = DIAGNOSTIC_WITHHELD
        record.args = (_location(record),)


#: concurrent.futures' records that keep their words, as its source writes them, with
#: the policy for each argument: a future's description is withheld.
FUTURES_RECORDS: dict[str, tuple[Callable[[Any], Any], ...]] = {
    "exception calling callback for %r": (_omitted,),
    "Exception in worker": (),
    "Exception in initializer:": (),
}

#: The loggers whose exception keeps its frames and type only (#69), beside the
#: libraries above: uvicorn's error log and the app's own.
FRAMED_LOGGERS = ("uvicorn.error", "serialbox")


def _frames(exc_info: Any) -> str:
    """An exception as a kept record may hold it: each frame of the traceback (the
    code's own file, line and source) and the exception's type, for the exception and
    everything it was raised from; never its message."""
    exc = exc_info[1] if isinstance(exc_info, tuple) else exc_info
    parts: list[str] = []
    seen: set[int] = set()
    while isinstance(exc, BaseException) and id(exc) not in seen:
        seen.add(id(exc))
        block = ["Traceback (most recent call last):\n"] if exc.__traceback__ else []
        block += traceback.format_tb(exc.__traceback__)
        kind = type(exc)
        block.append(f"{kind.__module__}.{kind.__qualname__}: {OMITTED}\n")
        parts.insert(0, "".join(block))
        if exc.__cause__ is not None:
            exc = exc.__cause__
        elif exc.__context__ is not None and not exc.__suppress_context__:
            exc = exc.__context__
        else:
            break
    return "\nThe above exception was the cause of the following one:\n\n".join(parts).rstrip("\n")


class PrivateLogRecords:
    def __init__(self, previous):
        self.previous = previous

    def __call__(self, *args, **kwargs) -> logging.LogRecord:
        record = self.previous(*args, **kwargs)
        if record.name == "uvicorn.access":
            # Both shipped HTTP parsers emit peer, method, path+query, version,
            # status. Real-server tests pin this upstream record contract. The path
            # is kept without its query (rule 20's access-log exception); the method
            # only when the server declares it, else one fixed word (#65).
            if isinstance(record.args, tuple) and len(record.args) == 5:
                peer, method, target, version, status = record.args
                if isinstance(target, str):
                    target = target.partition("?")[0]
                record.args = (peer, kept_method(method), target, version, status)
        elif record.name.startswith(("fastmcp.server.auth.", "mcp.server.auth.")):
            # Library diagnostics include state/transaction IDs, provider error
            # descriptions and exceptions, sometimes already interpolated into
            # the message. Keep severity/source, never their opaque payloads.
            # Our own auth logger and audit events retain safe event details.
            record.msg = "Authentication library diagnostic; sensitive details omitted."
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        elif _library(record.name):
            _registered(record, LIBRARY_RECORDS, WITHHELD)
            _keep_frames(record)
        elif _under(record.name, HTTP_CLIENT_LOGGERS):
            _outgoing_request(record)
            _keep_frames(record)
        elif _under(record.name, HTTP_TRANSPORT_LOGGERS):
            record.msg = DIAGNOSTIC_WITHHELD
            record.args = (_location(record),)
            _keep_frames(record)
        elif _under(record.name, ("asyncio",)):
            _asyncio(record)
            _keep_frames(record)
        elif _under(record.name, ("concurrent.futures",)):
            _registered(record, FUTURES_RECORDS, DIAGNOSTIC_WITHHELD)
            _keep_frames(record)
        elif _under(record.name, FRAMED_LOGGERS):
            _keep_frames(record)
        return record


def _keep_frames(record: logging.LogRecord) -> None:
    """A record's exception as a kept record may hold it (`_frames`)."""
    if record.exc_info:
        record.exc_text = _frames(record.exc_info)
        record.exc_info = None


def install_log_hygiene() -> None:
    previous = logging.getLogRecordFactory()
    if not isinstance(previous, PrivateLogRecords):
        logging.setLogRecordFactory(PrivateLogRecords(previous))
