"""Credential-free access and authentication diagnostics (T10).

The record factory runs before any handler can format or copy credentials. The
app installs it before constructing the authentication libraries. Logging handler
configuration does not replace the record factory. Requests and OAuth
protocol decisions are untouched; nginx owns its separate request log format.

The MCP libraries' other diagnostics keep their words and lose any structured value
they were handed: a refused tool call's findings go through `app.refusals`, as the
refusal itself does (rule 20; #9), and anything else structured is withheld whole.
"""

import logging
from typing import Any

from pydantic import ValidationError

from app.refusals import findings, sentence

#: What a library diagnostic says in place of a structured value it was handed.
OMITTED = "<omitted>"


def _is_findings(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(item, dict) and "type" in item and "loc" in item for item in value)
    )


def _private_arg(value: Any) -> Any:
    """One argument of a library diagnostic, as a refusal may show it (rule 20; #9):
    validation findings and errors through `app.refusals`, any other structured value
    (a tool's arguments, a request's params) withheld whole. A scalar stays: the
    libraries pass names, counts and states that way."""
    if isinstance(value, ValidationError):
        return sentence(value)
    if _is_findings(value):
        return findings(value)
    if isinstance(value, dict | list | tuple | set | frozenset):
        return OMITTED
    return value


class PrivateLogRecords:
    def __init__(self, previous):
        self.previous = previous

    def __call__(self, *args, **kwargs) -> logging.LogRecord:
        record = self.previous(*args, **kwargs)
        if record.name == "uvicorn.access":
            # Both shipped HTTP parsers emit peer, method, path+query, version,
            # status. Real-server tests pin this upstream record contract.
            if isinstance(record.args, tuple) and len(record.args) == 5:
                peer, method, target, version, status = record.args
                if isinstance(target, str):
                    record.args = (peer, method, target.partition("?")[0], version, status)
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
        elif record.name.startswith(("fastmcp.", "mcp.")):
            # FastMCP logs a refused tool call's findings beside the refusal
            # (`Invalid arguments for tool …`), and its debug line logs every call's
            # arguments. Both are the caller's values: the record keeps its words.
            if isinstance(record.args, tuple):
                record.args = tuple(_private_arg(arg) for arg in record.args)
            elif isinstance(record.args, dict):
                record.args = {key: _private_arg(arg) for key, arg in record.args.items()}
        return record


def install_log_hygiene() -> None:
    previous = logging.getLogRecordFactory()
    if not isinstance(previous, PrivateLogRecords):
        logging.setLogRecordFactory(PrivateLogRecords(previous))
