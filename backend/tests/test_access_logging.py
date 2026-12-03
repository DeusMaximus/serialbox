"""T10 at uvicorn's real access logger, absent under ASGITransport (upstream #193/#192)."""

import http.client
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

#: A path no route has, chosen by the caller.
CHOSEN_PATH = "/integration-caller-chosen-path"


@pytest.mark.parametrize("protocol", ["h11", "httptools"])
def test_access_logs_keep_requests_without_oauth_query_credentials(tmp_path, protocol):
    """Both shipped HTTP parsers emit useful access records after app startup,
    but callback/query credentials never enter those records."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    logfile = tmp_path / "uvicorn.log"
    script = (
        "import socket,sys,uvicorn; "
        "sock=socket.socket(fileno=int(sys.argv[1])); "
        "uvicorn.Server(uvicorn.Config('app.main:app', http=sys.argv[2], "
        "proxy_headers=False, workers=1)).run(sockets=[sock])"
    )
    with logfile.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(listener.fileno()), protocol],
            pass_fds=(listener.fileno(),),
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "AUTH_MODE": "local"},
            cwd=Path(__file__).resolve().parents[1],
        )
    listener.close()

    def request(path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    try:
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None, logfile.read_text()
            try:
                if request("/healthz") == 200:
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline, logfile.read_text()
            time.sleep(0.05)
        marker = "integration-oauth-access-log-secret"
        paths = ("/healthz", "/auth/oidc/callback", "/mcp/auth/callback")
        for path in paths:
            assert request(path + "?code=" + marker + "&state=" + marker) in {200, 404}
        assert request("/healthz?access_token=" + marker) == 200
        # A path the caller chose is kept: the access log's declared exception (rule 20,
        # the owner's answer on #34). Its query is not.
        assert request(CHOSEN_PATH + "?code=" + marker) == 401
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    logged = logfile.read_text()
    for path in (*paths, CHOSEN_PATH):
        assert f'"GET {path} HTTP/1.1"' in logged, logged
    assert marker not in logged


#: A marker in every undeclared method the real-server test sends.
METHOD_MARKER = "CALLERMETHODMARKER"

#: (method on the wire, what each parser's access record names, or None where the
#: parser refuses the request line and writes no access record). Literals. httptools
#: (llhttp) admits only the methods it knows: `PUT` and `PROPFIND`, verbs it parses and
#: no route declares, reach the app and are logged `undeclared`; `BREW`, a short token it
#: doesn't know, is refused like the longer ones. h11 admits any token. Neither admits an
#: empty method: that value is `tests/test_request_methods.py`'s, at the record factory.
WIRE_METHODS = [
    ("GET", {"h11": "GET", "httptools": "GET"}),
    ("PATCH", {"h11": "PATCH", "httptools": "PATCH"}),
    ("get", {"h11": "undeclared", "httptools": None}),
    ("PUT", {"h11": "undeclared", "httptools": "undeclared"}),
    ("BREW", {"h11": "undeclared", "httptools": None}),
    ("FROB" + METHOD_MARKER, {"h11": "undeclared", "httptools": None}),
    (METHOD_MARKER * 40, {"h11": "undeclared", "httptools": None}),
    ("PROPFIND", {"h11": "undeclared", "httptools": "undeclared"}),
]


@pytest.mark.parametrize("protocol", ["h11", "httptools"])
def test_access_records_name_only_a_declared_method(tmp_path, protocol):
    """#65 at uvicorn's real access logger, under both shipped parsers: the same
    hostile-Host requests `tests/test_request_methods.py` drives in process. A declared
    verb is named; any other method the parser admits is `undeclared`; the text sent is
    nowhere in the log."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    logfile = tmp_path / "uvicorn.log"
    script = (
        "import socket,sys,uvicorn; "
        "sock=socket.socket(fileno=int(sys.argv[1])); "
        "uvicorn.Server(uvicorn.Config('app.main:app', http=sys.argv[2], "
        "proxy_headers=False, workers=1)).run(sockets=[sock])"
    )
    with logfile.open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(listener.fileno()), protocol],
            pass_fds=(listener.fileno(),),
            stdout=output,
            stderr=subprocess.STDOUT,
            env={**os.environ, "AUTH_MODE": "local"},
            cwd=Path(__file__).resolve().parents[1],
        )
    listener.close()

    def raw(method: str, host: str) -> bytes:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as conn:
            conn.sendall(
                f"{method} /meta HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()
            )
            chunks = []
            while chunk := conn.recv(65536):
                chunks.append(chunk)
        return b"".join(chunks)

    try:
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None, logfile.read_text()
            try:
                if raw("GET", "localhost").startswith(b"HTTP/1.1 401"):
                    break
            except OSError:
                pass
            assert time.monotonic() < deadline, logfile.read_text()
            time.sleep(0.05)
        for method, _ in WIRE_METHODS:
            raw(method, "evil.example")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    logged = logfile.read_text()
    records = [line for line in logged.splitlines() if '"' in line and " /meta HTTP/1.1" in line]
    expected = [kept[protocol] for _, kept in WIRE_METHODS if kept[protocol] is not None]
    hostile = [line for line in records if 'HTTP/1.1" 421' in line]
    assert [line.split('"')[1].split(" ")[0] for line in hostile] == expected, logged
    assert METHOD_MARKER not in logged
    assert '"get /meta' not in logged
    assert "PROPFIND" not in logged
    assert '"PUT /meta' not in logged
    assert "BREW" not in logged


@pytest.mark.parametrize(
    "namespace", ["fastmcp.server.auth.late_logger", "mcp.server.auth.late_logger"]
)
@pytest.mark.parametrize("interpolated", [False, True])
def test_auth_library_diagnostics_keep_severity_and_source_without_payloads(
    namespace, interpolated
):
    import io
    import logging

    from app.log_hygiene import install_log_hygiene

    install_log_hygiene()
    # Created AFTER installation: a lazy library import must follow the policy.
    logger = logging.getLogger(namespace)
    logger.disabled = False
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    try:
        try:
            raise ValueError("exception-credential-marker")
        except ValueError:
            if interpolated:
                logger.error("already formatted credential-marker", exc_info=True)
            else:
                logger.error("credential: %s", "argument-credential-marker", exc_info=True)
    finally:
        logger.removeHandler(handler)
    rendered = output.getvalue()
    assert namespace + " ERROR " in rendered
    assert "sensitive details omitted" in rendered
    assert "credential-marker" not in rendered
    assert "Traceback" not in rendered
