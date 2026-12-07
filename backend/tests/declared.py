"""Test seams for what the server declares before its first request (rule 20; #67).

The server fixes what a refusal may show when it builds the app: the tools FastMCP
holds and the request models the code defines, once per process
(`app.mcp.freeze_declarations`), and each app's routes (`app.main.route_declarations`).
A probe tool, model or route a test adds afterwards is declared nowhere, which is the
point. A test that means its probe to be one the server declared at startup says so
with these, and nothing else in a test may widen what the server trusts.

Each is a no-op on a tree without the snapshot, so a negative control on such a tree
measures the assertions rather than a missing import (testing-and-review.md, step 10).
"""

from typing import Any


def declare_at_startup(monkeypatch: Any, *models: type) -> None:
    """For the rest of the test, the process's snapshot is the one it would have fixed
    with the tools FastMCP holds now and the request models the code defines now, with
    `models` too: as if each probe had been declared before the first request."""
    import app.mcp as server

    if not hasattr(server, "read_declarations"):
        return
    snapshot = server.read_declarations(models=(*server.request_models(), *models))
    monkeypatch.setattr(server, "_declarations", snapshot)


def declare_routes(application: Any) -> None:
    """`application`'s snapshot is the one it would have built with the routes it has
    now: as if a probe route had been added before the first request."""
    import app.main as main

    if not hasattr(main, "route_declarations"):
        return
    setattr(application.state, main.ROUTE_DECLARATIONS_ATTR, main.route_declarations(application))
