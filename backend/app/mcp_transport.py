"""The MCP transport's JSON-RPC errors, as rule 20 lets them read (#34).

The MCP SDK and FastMCP answer a request they refuse with a JSON-RPC error whose
message and `data` are theirs to write, and several write in what the caller sent: the
envelope refusal is pydantic's text with every `input_value`, an unknown method comes
back in `data`, an unknown resource's URI in the message and in `data`, an unknown
prompt's name in the message, the requested protocol version in `data`. Each is a
different place in a library that changes, so the policy is applied once, to what the
transport sends: every JSON-RPC error object leaving the transport keeps its code and
its envelope (`jsonrpc`, `id`), its message is one the server registered
(`app.refusals.jsonrpc_message`), and its `data` is gone unless the server rebuilds it
from its own constants (`app.refusals.jsonrpc_data`).

The envelope refusal is rendered, not replaced: the request body is read again through
the SDK's own `jsonrpc_message_adapter`, and its findings go through `app.refusals`,
so the refusal still names the fields that were wrong, with the parameters the
envelope's declared schema states.

**No error leaves as it came** (#64). The policy does not trust a response's content
type to say where an error can be: every response body that is not an event stream is
read whole as JSON whatever its type says (none, plain text, problem+json), and an
event stream is read event by event, each event's `data:` lines joined as the
event-stream format joins them, so an error spread over several lines is one error. A
body or an event that is not JSON holds no JSON-RPC error and leaves as it came, with
its own headers.

A tool's result is not touched here: an `isError` result's text is the server's own
(`app.mcp`'s conversions, the scope check), and FastMCP masks any other exception's
text (`mask_error_details`).
"""

import json
from typing import Any

import pydantic_core
from mcp_types.jsonrpc import jsonrpc_message_adapter
from pydantic import ValidationError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.refusals import ENVELOPE_REFUSAL, declared, jsonrpc_data, jsonrpc_message

#: How much of a request body is kept to render an envelope refusal. A longer body's
#: refusal falls back to the code's own sentence, which names no field.
TEE_LIMIT = 1024 * 1024

#: What the SDK's envelope schema states: the parameters its refusal may name.
ENVELOPE_STATED = declared(jsonrpc_message_adapter.core_schema)


class _Request:
    """The body as the transport read it, kept to render an envelope refusal."""

    def __init__(self) -> None:
        self.body = bytearray()
        self.whole = True

    def add(self, chunk: bytes) -> None:
        if not self.whole:
            return
        if len(self.body) + len(chunk) > TEE_LIMIT:
            self.whole = False
            self.body.clear()
            return
        self.body.extend(chunk)

    def envelope(self) -> tuple[ValidationError | None, Any]:
        """The SDK's envelope refusal of this body again, and the body as it parsed."""
        if not self.whole:
            return None, None
        try:
            raw = pydantic_core.from_json(bytes(self.body))
        except ValueError:
            return None, None
        try:
            jsonrpc_message_adapter.validate_python(raw, by_name=False)
        except ValidationError as exc:
            return exc, raw
        return None, raw


def _error(message: dict, request: _Request) -> dict:
    error = message["error"]
    code = error.get("code")
    library = error.get("message")
    envelope, sent = (None, None)
    if isinstance(library, str) and library.startswith(ENVELOPE_REFUSAL):
        envelope, sent = request.envelope()
    rebuilt: dict[str, Any] = {
        "code": code,
        "message": jsonrpc_message(code, library, envelope, sent, ENVELOPE_STATED),
    }
    data = jsonrpc_data(code, error.get("data"))
    if data is not None:
        rebuilt["data"] = data
    return {**message, "error": rebuilt}


def _is_error(message: Any) -> bool:
    return (
        isinstance(message, dict)
        and "jsonrpc" in message
        and isinstance(message.get("error"), dict)
    )


def rewrite(payload: bytes, request: _Request) -> bytes | None:
    """`payload` with each JSON-RPC error rebuilt, or None when it holds none."""
    try:
        parsed = json.loads(payload)
    except ValueError:
        return None
    if _is_error(parsed):
        return json.dumps(
            _error(parsed, request), separators=(",", ":"), ensure_ascii=False
        ).encode()
    if isinstance(parsed, list) and any(_is_error(item) for item in parsed):
        rebuilt = [_error(item, request) if _is_error(item) else item for item in parsed]
        return json.dumps(rebuilt, separators=(",", ":"), ensure_ascii=False).encode()
    return None


def _blank(line: bytes) -> bool:
    return line in (b"\n", b"\r\n", b"\r")


def _field(line: bytes) -> tuple[bytes, bytes]:
    """An event-stream line's field name and value: the value after the first colon,
    one leading space dropped; a line with no colon is a field with an empty value."""
    body = line.rstrip(b"\r\n")
    name, colon, value = body.partition(b":")
    if colon and value.startswith(b" "):
        value = value[1:]
    return name, value


def _rewrite_event(lines: list[bytes], request: _Request) -> bytes:
    """One event with the error its data carries rebuilt: its `data:` lines joined with
    a newline, as a client joins them, and replaced by one line when they hold a
    JSON-RPC error. Every other line stays where it was."""
    data = [
        index for index, line in enumerate(lines) if not _blank(line) and _field(line)[0] == b"data"
    ]
    if not data:
        return b"".join(lines)
    rewritten = rewrite(b"\n".join(_field(lines[index])[1] for index in data), request)
    if rewritten is None:
        return b"".join(lines)
    first = lines[data[0]]
    ending = first[len(first.rstrip(b"\r\n")) :]
    out = [line for index, line in enumerate(lines) if index not in data[1:]]
    out[data[0]] = b"data: " + rewritten + ending
    return b"".join(out)


def _rewrite_events(text: bytes, request: _Request) -> bytes:
    """Each event of a server-sent event stream with its error rebuilt. An event ends
    at a blank line, or where `text` ends."""
    out = []
    event: list[bytes] = []
    for line in text.splitlines(keepends=True):
        event.append(line)
        if _blank(line):
            out.append(_rewrite_event(event, request))
            event = []
    if event:
        out.append(_rewrite_event(event, request))
    return b"".join(out)


def _events_end(pending: bytes) -> int:
    """Where the last complete event in `pending` ends: after its blank line, or 0."""
    end = 0
    offset = 0
    for line in pending.splitlines(keepends=True):
        offset += len(line)
        if _blank(line):
            end = offset
    return end


def _header(message: Message, name: bytes) -> str:
    for key, value in message.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1").lower()
    return ""


class JsonRpcRefusals:
    """Wraps the transport route: every JSON-RPC error it sends, in a JSON body or in
    an event stream, as `rewrite` rebuilds it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = _Request()

        async def tee() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                request.add(message.get("body", b""))
            return message

        held: Message | None = None
        mode = "whole"
        buffered = bytearray()
        carry = b""

        async def filtered(message: Message) -> None:
            nonlocal held, mode, carry
            if message["type"] == "http.response.start":
                if _header(message, b"content-type").startswith("text/event-stream"):
                    mode = "sse"
                    await send(message)
                    return
                mode, held = "whole", message
                return
            if message["type"] != "http.response.body":
                await send(message)
                return
            chunk = message.get("body", b"")
            more = message.get("more_body", False)
            if mode == "whole":
                buffered.extend(chunk)
                if more:
                    return
                assert held is not None
                body = rewrite(bytes(buffered), request)
                if body is None:
                    await send(held)
                    await send(
                        {"type": "http.response.body", "body": bytes(buffered), "more_body": False}
                    )
                    return
                headers = [
                    (key, value)
                    for key, value in held.get("headers", [])
                    if key.lower() != b"content-length"
                ]
                headers.append((b"content-length", str(len(body)).encode("latin-1")))
                await send({**held, "headers": headers})
                await send({"type": "http.response.body", "body": body, "more_body": False})
                return
            pending = carry + chunk
            if more:
                end = _events_end(pending)
                complete, carry = pending[:end], pending[end:]
            else:
                complete, carry = pending, b""
            await send({**message, "body": _rewrite_events(complete, request)})

        await self.app(scope, tee, filtered)
