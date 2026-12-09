"""A refusal trusts only what the server declared before its first request (#67, rule 20).

The owner chose the design review's first option on #67: a refusal's parameter is shown
only when it is one of the server's public declarations, fixed before the first request
(each request model, each route's inputs, each tool's arguments, the JSON-RPC envelope,
and each registered rule's own values), as the constant the declaration holds. Any other
is withheld, in the response and in every kept record, and the request is never
searched. A tool body builds only a request model the snapshot holds.

What each test drives, and the axes it varies:

- **A model a tool body builds from an argument** (the review of PR #66, finding 1): a
  class statement in the body, its `Literal` the argument as sent or transformed, short
  and long. `_build` refuses it with its fixed sentence, and no kept record holds the
  argument.
- **Invariance:** over a corpus of submitted values and transforms of them, REST's 422,
  a tool's argument refusal and the record FastMCP keeps beside it are the same text
  whatever the value; and over every parameter pydantic defines, every value emitted is
  one of the declared constants, the very object the snapshot holds.
- **The call sites:** every `_build` call in `app/` names a model the snapshot holds,
  and the check reaches a class statement in a body, `create_model`, a `TypeAdapter`, a
  helper that returns a class, a name shadowed in the body, and `_build` taken as a value.
- **After startup:** a tool or a route registered later, a model rebuilt later and a
  core schema changed later add nothing; the snapshot is read-only, and freezing it
  again changes nothing.
- **A tool held by identity (#144):** a tool registered later under a declared tool's
  name, with a different bound, shows neither tool's bound, in the response and in the
  record kept beside it; a tool registered later under a new name keeps nothing another
  declared tool states; a call that names a version is held by nothing. The control is
  the declared tool's own refusal, in memory and over HTTP in two apps built in one
  process, with the tool registered again from the same function between them.
- **Registered values:** a rule shows a parameter only when it is the value the rule
  registered, and then the registered constant.

The literals below are spelled out, not imported from the fix, so the file imports on a
tree without it and a negative control measures the assertions.
"""

import ast
import importlib
import inspect
import pkgutil
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Annotated, Any, Literal

import pytest
from fastapi import Query
from fastmcp import Client
from fastmcp.exceptions import ToolError
from httpx import ASGITransport, AsyncClient
from pydantic import AfterValidator, BaseModel, Field, TypeAdapter, model_validator
from pydantic_core import PydanticCustomError, PydanticKnownError

import app as app_package
from app.auth.principal import Scope
from app.auth.registry import MCP_TOOL_SCOPES
from app.main import create_app
from app.mcp import _build, mcp
from app.schemas.auth import TokenCreate
from app.schemas.base import RequestModel
from tests.declared import declare_at_startup, declare_routes
from tests.test_auth_tokens import _enforced_mcp
from tests.test_refusal_provenance import _bearer, _messages, _session
from tests.test_refusal_redaction import SECRET, _every_log_line

#: The sentence `_build` answers a class it does not hold with (#67).
UNDECLARED_MODEL = "This tool built a request the server does not declare"
#: What a withheld literal's sentence reads.
WITHHELD_LITERAL = "Input should be …"
#: What a kept record spells a name it does not recognise with.
UNRECOGNISED_KEY = "<unrecognised key>"
#: The tool argument that names the transform a probe applies.
TRANSFORMS = {
    "same": lambda value: value,
    "upper": str.upper,
    "reversed": lambda value: value[::-1],
    "doubled": lambda value: value * 2,
    "marked": lambda value: f"<{value}>",
}
#: Submitted values: short, long, a spelling a declaration also has (`1`, `200`, `List`,
#: an enum's members), a quote, text outside ASCII, whitespace, a number as text.
VALUES = [
    "qz",
    SECRET,
    "1",
    "200",
    "List",
    "'read', 'write', 'admin' or 'sensitive'",
    "o'clock",
    "ünï",
    " ",
    "271828",
]
#: The values a model built in a tool body is driven with (the acceptance's three).
BUILT_FROM = [
    pytest.param("qz", "same", id="short"),
    pytest.param(SECRET, "same", id="long"),
    pytest.param("qz", "upper", id="transformed"),
]


def _withholds(text: str, value: str, transform: str) -> None:
    """Neither the value nor its transformed copy is in `text`, as itself or quoted."""
    shown = TRANSFORMS[transform](value)
    for candidate in {value, shown}:
        assert f"'{candidate}'" not in text, text[:400]
        if len(candidate) >= 8:
            assert candidate not in text, text[:400]


# --- a model a tool body builds from an argument ----------------------------------------


async def _builds_from_an_argument(allowed: str, transform: str = "same") -> dict:
    """The diagnosis's tool body: a class statement whose `Literal` is the argument."""
    member = TRANSFORMS[transform](allowed)

    class Runtime(RequestModel):
        allowed: str
        choice: Literal[member]  # type: ignore[valid-type]

    return _build(Runtime, None, allowed=allowed, choice="other").model_dump()


@pytest.fixture
def building_tool(monkeypatch):
    monkeypatch.setitem(MCP_TOOL_SCOPES, _builds_from_an_argument.__name__, Scope.READ)
    mcp.tool(_builds_from_an_argument)
    # Declared at startup: the tool is the server's, the class its body makes is not.
    declare_at_startup(monkeypatch)
    yield _builds_from_an_argument.__name__
    mcp.local_provider.remove_tool(_builds_from_an_argument.__name__)


@pytest.mark.parametrize(("value", "transform"), BUILT_FROM)
async def test_a_model_a_tool_body_builds_from_an_argument_is_refused(
    building_tool, value, transform
):
    """The review of PR #66, finding 1, reproduced by the design review: `main` answered
    `invalid choice: Input should be 'placeholder-credential-value'`."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            with pytest.raises(ToolError) as caught:
                await client.call_tool(building_tool, {"allowed": value, "transform": transform})
    assert str(caught.value) == UNDECLARED_MODEL
    for line in lines:
        _withholds(line, value, transform)


@pytest.mark.parametrize(("value", "transform"), BUILT_FROM)
def test_build_refuses_a_class_it_does_not_hold_before_calling_it(value, transform):
    """Called directly, the same: refused before the class is called, so a valid call is
    refused too (the check is the class's identity, not the outcome)."""
    member = TRANSFORMS[transform](value)

    class Runtime(RequestModel):
        choice: Literal[member]  # type: ignore[valid-type]

    for choice in ("other", member):
        with pytest.raises(ToolError) as caught:
            _build(Runtime, None, choice=choice)
        assert str(caught.value) == UNDECLARED_MODEL


def test_build_refuses_a_class_named_as_a_declared_one():
    """By identity: a class the body makes under a declared model's name is not it."""

    class TokenCreate(RequestModel):  # noqa: N801 - the point is the name
        name: Literal["x"]

    with pytest.raises(ToolError) as caught:
        _build(TokenCreate, "data", name="y")
    assert str(caught.value) == UNDECLARED_MODEL


def test_build_refuses_what_is_not_a_class():
    """A `TypeAdapter`, or a model instance, is no model the snapshot holds."""
    for schema in (TypeAdapter(Literal["x"]), TokenCreate(name="n", scopes=["read"])):
        with pytest.raises(ToolError) as caught:
            _build(schema, None, value="y")  # type: ignore[arg-type]
        assert str(caught.value) == UNDECLARED_MODEL


def test_build_still_names_a_declared_model_s_bound():
    """The control: a declared model is built, and its refusal shows its own bound."""
    assert _build(TokenCreate, "data", name="n", scopes=["read"]).name == "n"
    with pytest.raises(ToolError) as caught:
        _build(TokenCreate, "data", name="1", scopes=[])
    assert str(caught.value) == (
        "invalid data.scopes: List should have at least 1 item after validation"
    )


# --- invariance: no submitted value adds a constant -------------------------------------


class _Derived(BaseModel):
    """`choice` must be one of `allowed`, transformed as `transform` says: pydantic's own
    `literal_error`, its `expected` built from the request."""

    allowed: list[str]
    transform: str = "same"
    choice: str

    @model_validator(mode="after")
    def _choice_is_allowed(self):
        members = tuple(TRANSFORMS[self.transform](value) for value in self.allowed)
        TypeAdapter(Literal[members]).validate_python(self.choice)  # type: ignore[misc]
        return self


def _known_from_the_input(value: str) -> str:
    # Pydantic's own error, raised by a validator with each parameter it defines built
    # from the value: what the schema would raise, to the renderer.
    raise PydanticKnownError("string_too_short", {"min_length": len(value) + 1})


def _literal_from_the_input(value: str) -> str:
    raise PydanticKnownError("literal_error", {"expected": f"'{value.upper()}'"})


class _Invariant(BaseModel):
    derived: _Derived | None = None
    lengthy: Annotated[str, AfterValidator(_known_from_the_input)] | None = None
    shouted: Annotated[str, AfterValidator(_literal_from_the_input)] | None = None


#: Each REST body, by a value and a transform: a literal built from another field, a
#: bound built from the field's length, a literal built from the field transformed.
def _bodies(value: str, transform: str) -> list[dict]:
    return [
        {"derived": {"allowed": [value], "transform": transform, "choice": "\x01"}},
        {"lengthy": value},
        {"shouted": value},
    ]


@pytest.fixture
async def invariant_client():
    probe = create_app()

    @probe.post("/invariant")
    async def invariant(body: _Invariant) -> dict:
        return {}

    declare_routes(probe)
    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        yield client


async def test_a_422_is_the_same_whatever_the_value(invariant_client):
    """Every value and every transform answer the same 422: no submitted text, copied or
    changed, adds a parameter or a word."""
    answers: dict[int, set[str]] = {}
    for value in VALUES:
        for transform in TRANSFORMS:
            for index, body in enumerate(_bodies(value, transform)):
                resp = await invariant_client.post("/invariant", json=body)
                assert resp.status_code == 422, resp.text
                answers.setdefault(index, set()).add(resp.text)
    assert {index: len(texts) for index, texts in answers.items()} == {0: 1, 1: 1, 2: 1}
    assert '"msg":"Input should be …"' in next(iter(answers[0]))


async def _transformed_literal(allowed: str, transform: str, choice: str) -> dict:
    """A tool body that refuses with a schema built from its arguments: FastMCP keeps
    its findings beside the refused call (#64's finding 1)."""
    member = TRANSFORMS[transform](allowed)
    TypeAdapter(Literal[member]).validate_python(choice)  # type: ignore[valid-type]
    return {}


async def _argument_from_the_input(
    value: Annotated[str, AfterValidator(_literal_from_the_input)],
) -> dict:
    return {}


@pytest.fixture
def invariant_tools(monkeypatch):
    tools = (_transformed_literal, _argument_from_the_input)
    for fn in tools:
        monkeypatch.setitem(MCP_TOOL_SCOPES, fn.__name__, Scope.READ)
        mcp.tool(fn)
    declare_at_startup(monkeypatch)
    yield
    for fn in tools:
        mcp.local_provider.remove_tool(fn.__name__)


def _kept(lines: list[str], tool: str) -> list[str]:
    return [line for line in lines if line.startswith(f"Invalid arguments for tool '{tool}'")]


async def test_a_tool_s_refusal_and_its_kept_record_are_the_same_whatever_the_value(
    invariant_tools,
):
    """Over MCP: the refusal the caller reads and the record FastMCP keeps beside it,
    for a schema a body built from its arguments and for an argument whose validator
    raises pydantic's own error from the value."""
    refusals: dict[str, set[str]] = {}
    records: dict[str, set[str]] = {}
    async with Client(mcp) as client:
        for value in VALUES:
            for transform in TRANSFORMS:
                calls = {
                    "_transformed_literal": {
                        "allowed": value,
                        "transform": transform,
                        "choice": "\x01",
                    },
                    "_argument_from_the_input": {"value": TRANSFORMS[transform](value)},
                }
                for tool, arguments in calls.items():
                    with _every_log_line() as lines:
                        with pytest.raises(Exception) as caught:
                            await client.call_tool(tool, arguments)
                    refusals.setdefault(tool, set()).add(str(caught.value))
                    records.setdefault(tool, set()).update(_kept(lines, tool))
    assert refusals == {
        "_transformed_literal": {"Invalid request parameters"},
        "_argument_from_the_input": {f"invalid value: {WITHHELD_LITERAL}"},
    }
    assert records == {
        "_transformed_literal": {
            "Invalid arguments for tool '_transformed_literal': "
            "[{'type': 'literal_error', 'loc': (), 'msg': 'Input should be …'}]"
        },
        "_argument_from_the_input": {
            "Invalid arguments for tool '_argument_from_the_input': "
            "[{'type': 'literal_error', 'loc': ('value',), 'msg': 'Input should be …'}]"
        },
    }


#: Every parameter pydantic defines for its own types, read from `pydantic_core`, not
#: from the code under test.
def _schema_context_keys() -> list[str]:
    return sorted(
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
            "error",
            "actual_length",
            "input",
        }
    )


def _server_constants() -> dict[tuple[str, str], Any]:
    """Every constant the shipped server declared: the app's routes, the tools, the
    request models and the envelope, read off the snapshots the server fixed."""
    import app.main as main
    import app.mcp as server
    from app.mcp_transport import ENVELOPE_STATED

    constants: dict[tuple[str, str], Any] = {}
    routes = getattr(main.app.state, main.ROUTE_DECLARATIONS_ATTR)
    snapshot = server.declarations()
    parts = [
        *(stated for _route, stated in routes.values()),
        *(getattr(held, "stated", held) for held in snapshot.tools.values()),
        *(stated for _model, stated in snapshot.models.values()),
        ENVELOPE_STATED,
    ]
    for part in parts:
        for key, constant in part.items():
            constants.setdefault(key, constant)
    return constants


def test_every_parameter_emitted_is_a_declared_constant_whatever_the_value():
    """The unit form of the invariance, over the whole snapshot: for every value, every
    transform and every parameter pydantic defines, under each of a sample of pydantic's
    types, a registered rule's and one nobody registered, what a refusal shows is a
    constant the server declared, the very object it holds, and its words are rendered
    from those alone."""
    from app import refusals

    constants = _server_constants()
    by_identity = {id(constant) for constant in constants.values()}
    by_identity |= {id(value) for rule in refusals.RULES.values() for value in rule.params.values()}
    stated = refusals.union(*(MappingProxyType({key: value}) for key, value in constants.items()))
    types = ["literal_error", "too_short", "string_too_long", "less_than_equal",
             "string_pattern_mismatch", "union_tag_invalid", "value_error", "text_unstorable",
             "probe_unregistered"]  # fmt: skip
    emitted = 0
    for value in [*VALUES, *(spelled for (_key, spelled) in constants)]:
        for transform in TRANSFORMS.values():
            text = transform(value)
            for kind in types:
                raw = {
                    "type": kind,
                    "loc": ("field",),
                    "input": text,
                    "ctx": {key: text for key in _schema_context_keys()},
                }
                [finding] = refusals.findings([raw], stated=stated)
                for key, shown in finding.get("ctx", {}).items():
                    emitted += 1
                    assert id(shown) in by_identity, (kind, key, shown)
                    assert (key, str(shown)) in constants, (kind, key, shown)
                if text not in {spelled for (_key, spelled) in constants} and len(text) > 2:
                    assert text not in finding["msg"], (kind, finding)
    # The corpus reaches the declared spellings, so the assertions above ran on output.
    assert emitted > 0


def test_a_parameter_shown_is_the_declared_object_not_the_one_the_error_carried():
    """The constant comes from the snapshot: text equal to a declared bound, carried as
    another type, is shown as the declared integer."""
    from app import refusals

    stated = refusals.declared(TokenCreate.__pydantic_core_schema__)
    raw = {"type": "too_short", "loc": ("scopes",), "ctx": {"min_length": "1"}}
    [finding] = refusals.findings([raw], stated=stated)
    assert finding["ctx"] == {"min_length": 1}
    assert type(finding["ctx"]["min_length"]) is int


# --- the call sites ---------------------------------------------------------------------


def _bound_in(function: ast.AST) -> set[str]:
    """Every name a function binds anywhere in its body, its parameters included."""
    names: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            if node is not function:
                names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
            names.add(node.name)
    return names


def _resolved(node: ast.expr, namespace: dict[str, Any]) -> Any:
    """The object a name or a dotted attribute names in `namespace`, read without calling
    anything but `getattr`; None when it names nothing there."""
    if isinstance(node, ast.Name):
        return namespace.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _resolved(node.value, namespace)
        return None if base is None else getattr(base, node.attr, None)
    return None


def _build_aliases(tree: ast.AST) -> set[str]:
    """Every name an import in `tree` binds to `_build`, at any depth:
    `from app.mcp import _build as build` binds `build`."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name == "_build"
    }


def _is_build(node: ast.AST, namespace: dict[str, Any], aliases: set[str], target: Any) -> bool:
    """Whether `node` reaches `_build`: by its own name or a name an import binds to it,
    by a name or a dotted attribute that names the function object (`server._build`
    after `import app.mcp as server`), or by any attribute spelled `_build`."""
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return (
            node.id == "_build"
            or node.id in aliases
            or (target is not None and _resolved(node, namespace) is target)
        )
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        return node.attr == "_build" or (
            target is not None and _resolved(node, namespace) is target
        )
    return False


def unheld_build_calls(
    source: str, namespace: dict[str, Any], held: set[int], target: Any = _build
) -> list[str]:
    """Every place `source` reaches `_build` (`target`: by its name, an import's alias,
    or a module's attribute) other than to call it with a model the server holds
    (`held`, by identity): a first argument that is not a module-level name, or one a
    function around the call binds again, or one that names any other object; and
    `_build` itself taken as a value. A reach through `getattr` with a computed name or
    through `eval` is not seen: `_build`'s identity check refuses what it is handed."""
    tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    aliases = _build_aliases(tree)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    found: list[str] = []
    for node in ast.walk(tree):
        if not _is_build(node, namespace, aliases, target):
            continue
        if id(node) not in called:
            found.append(f"line {node.lineno}: _build taken as a value")
            continue
        call = parents[node]
        assert isinstance(call, ast.Call)
        first = call.args[0] if call.args else None
        if not isinstance(first, ast.Name):
            found.append(f"line {call.lineno}: _build's schema is not a name")
            continue
        scope = parents.get(call)
        while scope is not None:
            if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                if first.id in _bound_in(scope):
                    found.append(f"line {call.lineno}: {first.id} is bound in the body")
                    break
            scope = parents.get(scope)
        else:
            if id(namespace.get(first.id)) not in held:
                found.append(f"line {call.lineno}: {first.id} is no model the server holds")
    return found


def _held() -> set[int]:
    import app.mcp as server

    return set(server.declarations().models)


def _app_modules() -> list[str]:
    return [
        info.name
        for info in pkgutil.walk_packages(app_package.__path__, prefix="app.")
        if not info.ispkg
    ]


def test_every_build_call_in_app_names_a_model_the_server_holds():
    """Read from the source of every module in `app/`: no `_build` call passes a class
    the snapshot does not hold. The walk must at least see `_build`'s own module."""
    held = _held()
    assert id(TokenCreate) in held
    seen = 0
    for name in _app_modules():
        module = importlib.import_module(name)
        source = Path(inspect.getfile(module)).read_text(encoding="utf-8")
        if "_build" in source:
            seen += 1
        assert unheld_build_calls(source, vars(module), held) == [], name
    assert seen >= 1


#: Each way a tool body could hand `_build` a class the server never declared, as source
#: in a module that defines the names it uses (the check's negative controls).
_PRELUDE = """
from typing import Literal
from pydantic import TypeAdapter, create_model
from app.mcp import _build
from app.schemas.auth import TokenCreate
from app.schemas.base import RequestModel


def _schema_for(allowed):
    class Made(RequestModel):
        choice: Literal[allowed]
    return Made
"""
UNHELD = [
    pytest.param(
        "async def tool(allowed):\n"
        "    class Runtime(RequestModel):\n"
        "        choice: Literal[allowed]\n"
        "    return _build(Runtime, None, choice='x')\n",
        id="a class statement in a body",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    return _build(create_model('R', choice=(Literal[allowed], ...)), None)\n",
        id="create_model in the call",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    made = create_model('R', __base__=RequestModel, choice=(Literal[allowed], ...))\n"
        "    return _build(made, None)\n",
        id="create_model bound in the body",
    ),
    pytest.param(
        "async def tool(allowed):\n    return _build(TypeAdapter(Literal[allowed]), None)\n",
        id="a TypeAdapter",
    ),
    pytest.param(
        "async def tool(allowed):\n    return _build(_schema_for(allowed), None)\n",
        id="a helper that returns a class",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    made = _schema_for(allowed)\n"
        "    return _build(made, None)\n",
        id="a helper's class bound in the body",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    class TokenCreate(RequestModel):\n"
        "        name: Literal[allowed]\n"
        "    return _build(TokenCreate, None, name='x')\n",
        id="a declared model's name shadowed in the body",
    ),
    pytest.param(
        "async def tool(allowed):\n    build = _build\n    return build(TokenCreate, None)\n",
        id="_build taken as a value",
    ),
    pytest.param(
        "Module = _schema_for('x')\n\nasync def tool():\n    return _build(Module, None)\n",
        id="a module-level class the server never declared",
    ),
    pytest.param(
        "from app.mcp import _build as build\n\n"
        "async def tool(allowed):\n    return build(_schema_for(allowed), None)\n",
        id="_build imported under another name",
    ),
    pytest.param(
        "import app.mcp as server\n\n"
        "async def tool(allowed):\n    return server._build(_schema_for(allowed), None)\n",
        id="_build called as a module's attribute",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    from app.mcp import _build as build\n"
        "    return build(_schema_for(allowed), None)\n",
        id="_build imported under another name in the body",
    ),
    pytest.param(
        "async def tool(allowed):\n"
        "    import app.mcp as server\n"
        "    return server._build(_schema_for(allowed), None)\n",
        id="_build called as the attribute of a module imported in the body",
    ),
    pytest.param(
        "import app.mcp\n\n"
        "async def tool(allowed):\n    return app.mcp._build(_schema_for(allowed), None)\n",
        id="_build called through the package path",
    ),
    pytest.param(
        "import app.mcp as server\n\n"
        "Module = _schema_for('x')\n\n"
        "async def tool():\n    return server._build(Module, None)\n",
        id="an undeclared module-level class through a module's attribute",
    ),
]


@pytest.mark.parametrize("body", UNHELD)
def test_the_call_site_check_reaches_each_way_to_hand_build_another_class(body):
    source = _PRELUDE + body
    namespace: dict[str, Any] = {}
    exec(compile(source, "<probe>", "exec"), namespace)  # noqa: S102 - the probe's own text
    assert unheld_build_calls(source, namespace, _held()) != []


def test_the_call_site_check_passes_a_declared_model():
    """Its positive control: a call with a model the server holds is not flagged."""
    source = _PRELUDE + (
        "async def tool(name):\n    return _build(TokenCreate, 'data', name=name, scopes=[])\n"
    )
    namespace: dict[str, Any] = {}
    exec(compile(source, "<probe>", "exec"), namespace)  # noqa: S102
    assert unheld_build_calls(source, namespace, _held()) == []


@pytest.mark.parametrize("spelled", ["builder", "helpers.make"])
def test_the_call_site_check_reaches_build_re_exported_under_another_name(spelled):
    """A name or a module attribute that another module bound to `_build` (a re-export
    the source being read never spells) is the function object in the module's namespace,
    and the check finds it there."""
    source = f"async def tool(allowed):\n    return {spelled}(_schema_for(allowed), None)\n"
    namespace: dict[str, Any] = {}
    exec(compile(_PRELUDE, "<probe>", "exec"), namespace)  # noqa: S102
    namespace["builder"] = _build
    namespace["helpers"] = SimpleNamespace(make=_build)
    assert unheld_build_calls(source, namespace, _held()) != []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "from app.mcp import _build as build\n\n"
            "async def tool(name):\n    return build(TokenCreate, 'data', name=name, scopes=[])\n",
            id="imported under another name",
        ),
        pytest.param(
            "import app.mcp as server\n\n"
            "async def tool(name):\n"
            "    return server._build(TokenCreate, 'data', name=name, scopes=[])\n",
            id="a module's attribute",
        ),
    ],
)
def test_the_call_site_check_passes_a_declared_model_however_build_is_reached(body):
    """The wider reach's positive control: an alias or a module's attribute handed a model
    the server holds is not flagged."""
    source = _PRELUDE + body
    namespace: dict[str, Any] = {}
    exec(compile(source, "<probe>", "exec"), namespace)  # noqa: S102
    assert unheld_build_calls(source, namespace, _held()) == []


# --- after startup ----------------------------------------------------------------------


async def _late_bounded(label: Annotated[str, Field(max_length=37)]) -> dict:
    return {}


@pytest.fixture
def late_tool(monkeypatch):
    monkeypatch.setitem(MCP_TOOL_SCOPES, _late_bounded.__name__, Scope.READ)
    mcp.tool(_late_bounded)
    yield _late_bounded.__name__
    mcp.local_provider.remove_tool(_late_bounded.__name__)


@pytest.mark.parametrize("declared", [False, True], ids=["registered later", "the control"])
async def test_a_tool_registered_after_startup_gets_no_declared_trust(
    monkeypatch, late_tool, declared
):
    """A tool FastMCP holds only after the server fixed its declarations is trusted for
    nothing, in its refusal and in the record kept beside it. The control declares it at
    startup."""
    if declared:
        declare_at_startup(monkeypatch)
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            with pytest.raises(ToolError) as caught:
                await client.call_tool(late_tool, {"label": "x" * 38})
    bound = "37" if declared else "…"
    assert str(caught.value) == f"invalid label: String should have at most {bound} characters"
    [record] = _kept(lines, late_tool)
    assert ("'ctx': {'max_length': 37}" in record) is declared, record
    # Its argument's name is the caller's spelling to a kept record until it is declared.
    assert ("('label',)" in record) is declared, record


@pytest.mark.parametrize("declared", [False, True], ids=["added later", "the control"])
async def test_a_route_added_after_startup_gets_no_declared_trust(declared):
    probe = create_app()

    @probe.get("/late")
    async def late(limit: Annotated[int, Query(le=37)]) -> dict:
        return {}

    if declared:
        declare_routes(probe)
    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        resp = await client.get("/late", params={"limit": 38})
    assert resp.status_code == 422
    [finding] = resp.json()["detail"]
    if declared:
        assert finding["msg"] == "Input should be less than or equal to 37"
        assert finding["ctx"] == {"le": 37}
    else:
        assert finding["msg"] == "Input should be less than or equal to …"
        assert "ctx" not in finding


async def test_a_route_added_after_startup_at_a_declared_path_gets_no_declared_trust():
    """By the route itself, not its path: a later route at a declared route's path, with
    the same bound, still shows nothing."""
    probe = create_app()

    @probe.get("/early")
    async def early(limit: Annotated[int, Query(le=37)]) -> dict:
        return {}

    declare_routes(probe)

    @probe.post("/early")
    async def late(limit: Annotated[int, Query(le=37)]) -> dict:
        return {}

    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        declared_resp = await client.get("/early", params={"limit": 38})
        late_resp = await client.post("/early", params={"limit": 38})
    assert declared_resp.json()["detail"][0]["ctx"] == {"le": 37}
    [finding] = late_resp.json()["detail"]
    assert finding["msg"] == "Input should be less than or equal to …"
    assert "ctx" not in finding


class _Rebuilt(RequestModel):
    choice: Literal["early", "late"]


def test_a_model_rebuilt_after_startup_gets_no_declared_trust(monkeypatch):
    """The class is the one declared, its schema is not: the rebuilt `Literal` is the
    request's text, and the refusal shows only what the class declared at startup."""
    declare_at_startup(monkeypatch, _Rebuilt)
    with pytest.raises(ToolError) as caught:
        _build(_Rebuilt, None, choice="other")
    assert str(caught.value) == "invalid choice: Input should be 'early' or 'late'"
    annotation = _Rebuilt.model_fields["choice"].annotation
    try:
        _Rebuilt.model_fields["choice"].annotation = Literal[SECRET]  # type: ignore[assignment]
        _Rebuilt.model_rebuild(force=True)
        with pytest.raises(ToolError) as caught:
            _build(_Rebuilt, None, choice="other")
    finally:
        _Rebuilt.model_fields["choice"].annotation = annotation
        _Rebuilt.model_rebuild(force=True)
    assert str(caught.value) == f"invalid choice: {WITHHELD_LITERAL}"


def test_a_core_schema_changed_after_startup_changes_nothing(monkeypatch):
    """The snapshot holds the constants it copied, not the schema: a bound written into
    the core schema afterwards is not read, and the one the validator still raises is
    the one the snapshot holds."""
    declare_at_startup(monkeypatch)
    schema = TokenCreate.__pydantic_core_schema__
    stack, node = [schema], None
    while stack:
        candidate = stack.pop()
        if isinstance(candidate, dict):
            if candidate.get("max_length") == 200:
                node = candidate
                break
            stack.extend(candidate.values())
        elif isinstance(candidate, list):
            stack.extend(candidate)
    assert node is not None
    monkeypatch.setitem(node, "max_length", 201)
    with pytest.raises(ToolError) as caught:
        _build(TokenCreate, "data", name="x" * 201, scopes=["read"])
    assert str(caught.value) == "invalid data.name: String should have at most 200 characters"


def test_the_snapshot_is_read_only_and_fixed_once(monkeypatch):
    """Each part is read-only, and freezing again, after a tool is registered, returns the
    same snapshot with nothing added."""
    import app.main as main
    import app.mcp as server
    from app import refusals

    snapshot = server.freeze_declarations()
    monkeypatch.setitem(MCP_TOOL_SCOPES, _late_bounded.__name__, Scope.READ)
    mcp.tool(_late_bounded)
    try:
        again = server.freeze_declarations()
    finally:
        mcp.local_provider.remove_tool(_late_bounded.__name__)
    assert again is snapshot
    assert _late_bounded.__name__ not in again.tools
    routes = getattr(main.app.state, main.ROUTE_DECLARATIONS_ATTR)
    for mapping in (
        snapshot.tools,
        *(getattr(held, "stated", held) for held in snapshot.tools.values()),
        snapshot.models,
        routes,
        refusals.RULES,
        *(stated for _model, stated in snapshot.models.values()),
    ):
        with pytest.raises(TypeError):
            mapping[0] = None  # type: ignore[index]


# --- a tool held by identity (#144) -----------------------------------------------------

#: The name the declared probe and the tool that replaces it are both registered under.
HELD = "_held_probe"


async def _held_probe(
    label: Annotated[str, Field(max_length=37)],
    note: Annotated[str, Field(max_length=41)] = "",
) -> dict:
    return {}


async def _replacing_probe(label: Annotated[str, Field(max_length=41)]) -> dict:
    """Registered later under `HELD`: its `label` is bounded at 41, which the declared
    probe states too, for `note`. A refusal of it that shows 41 shows another tool's
    constant."""
    return {}


async def _late_coincident(label: Annotated[str, Field(max_length=41)]) -> dict:
    """Registered later under a name of its own, with the bound the declared probe states
    for `note`."""
    return {}


def _register(fn, **options) -> None:
    """`fn` registered under `HELD` in place of whatever is there, as a factory that
    builds its components anew would register it."""
    mcp.local_provider.remove_tool(HELD)
    mcp.tool(fn, name=HELD, **options)


@pytest.fixture
def held_tool(monkeypatch):
    """`_held_probe` under `HELD`, declared at startup. That the snapshot holds it is the
    control's to show (`test_the_declared_tool_s_own_refusal_still_shows_its_bound`): an
    assertion here would turn a mutant's failure into a setup error."""
    monkeypatch.setitem(MCP_TOOL_SCOPES, HELD, Scope.READ)
    mcp.tool(_held_probe, name=HELD)
    declare_at_startup(monkeypatch)
    yield HELD
    mcp.local_provider.remove_tool(HELD)


def _refused_record(tool: str, loc: str, bound: str) -> str:
    """The record FastMCP keeps beside a refused `label`, as the hygiene leaves it."""
    ctx = "" if bound == "…" else f", 'ctx': {{'max_length': {bound}}}"
    return (
        f"Invalid arguments for tool '{tool}': [{{'type': 'string_too_long', 'loc': ({loc},), "
        f"'msg': 'String should have at most {bound} characters'{ctx}}}]"
    )


async def _call_in_memory(tool: str, arguments: dict, **options) -> tuple[str, list[str]]:
    """The refusal the caller reads and the records kept beside it."""
    with _every_log_line() as lines:
        async with Client(mcp) as client:
            with pytest.raises(ToolError) as caught:
                await client.call_tool(tool, arguments, **options)
    return str(caught.value), _kept(lines, tool)


async def test_a_tool_registered_later_under_a_declared_tool_s_name_shows_neither_bound(
    held_tool,
):
    """The issue's case: the snapshot holds `_held_probe` under the name, and a tool made
    from another function is registered there after startup. Its refusal is rendered
    against nothing: not its own bound (41), which it never declared before the first
    request, though the declared probe states the same constant for another argument, and
    not the declared probe's (37). Its argument's name, as in a kept record, is the
    caller's spelling until the tool is held."""
    _register(_replacing_probe)
    refusal, records = await _call_in_memory(held_tool, {"label": "x" * 42})
    assert refusal == "invalid label: String should have at most … characters"
    assert records == [_refused_record(held_tool, f"'{UNRECOGNISED_KEY}'", "…")]
    for bound in ("37", "41"):
        assert bound not in refusal
        assert bound not in records[0]


async def test_the_declared_tool_s_own_refusal_still_shows_its_bound(held_tool):
    """The control: the tool the snapshot holds shows its own constant, in its refusal and
    in the record kept beside it, and spells its argument with its own name."""
    refusal, records = await _call_in_memory(held_tool, {"label": "x" * 38})
    assert refusal == "invalid label: String should have at most 37 characters"
    assert records == [_refused_record(held_tool, "'label'", "37")]


async def test_a_record_kept_outside_a_dispatched_call_trusts_nothing(held_tool):
    """FastMCP writes the record inside the call, where the argument middleware has said
    which tool runs. A call that skips the middleware leaves nothing said, and the record
    then keeps no parameter and no name, the held tool's included."""
    with _every_log_line() as lines:
        with pytest.raises(Exception) as caught:
            await mcp.call_tool(held_tool, {"label": "x" * 38}, run_middleware=False)
    assert type(caught.value).__name__ == "ValidationError"
    assert _kept(lines, held_tool) == [_refused_record(held_tool, f"'{UNRECOGNISED_KEY}'", "…")]


async def test_a_tool_registered_later_under_a_new_name_keeps_no_other_tool_s_constant(
    monkeypatch, held_tool
):
    """The sibling of the issue's case, in the record kept beside the refusal: a tool the
    snapshot does not hold, under a name of its own, whose bound a declared tool states
    for its own argument. Its refusal already withheld it; the kept record now does too,
    since it is rendered against the tool the call runs and no longer against every
    declared tool at once."""
    name = _late_coincident.__name__
    monkeypatch.setitem(MCP_TOOL_SCOPES, name, Scope.READ)
    mcp.tool(_late_coincident)
    try:
        refusal, records = await _call_in_memory(name, {"label": "x" * 42})
    finally:
        mcp.local_provider.remove_tool(name)
    assert refusal == "invalid label: String should have at most … characters"
    assert records == [_refused_record(name, f"'{UNRECOGNISED_KEY}'", "…")]


async def test_a_call_that_names_a_version_is_held_by_nothing(monkeypatch):
    """The snapshot holds one tool per name and no version. Two versions under one name:
    it holds the later registered (2, `_held_probe`). A call that names version 1 runs
    `_replacing_probe`, and resolving the name without the version would find version 2,
    the held one, and show the declared probe's 41 for the replacement's refusal. So a
    call that names any version shows nothing, version 2 included; the control names
    none."""
    import app.mcp as server

    monkeypatch.setitem(MCP_TOOL_SCOPES, HELD, Scope.READ)
    mcp.tool(_replacing_probe, name=HELD, version="1")
    mcp.tool(_held_probe, name=HELD, version="2")
    try:
        declare_at_startup(monkeypatch)
        if hasattr(server.declarations(), "tool"):
            assert server.declarations().tools[HELD].fn is _held_probe
        one, one_records = await _call_in_memory(HELD, {"label": "x" * 42}, version="1")
        two, two_records = await _call_in_memory(HELD, {"label": "x" * 38}, version="2")
        unnamed, unnamed_records = await _call_in_memory(HELD, {"label": "x" * 38})
    finally:
        mcp.local_provider.remove_tool(HELD, version="1")
        mcp.local_provider.remove_tool(HELD, version="2")
    withheld = "invalid label: String should have at most … characters"
    assert (one, two) == (withheld, withheld)
    assert one_records == two_records == [_refused_record(HELD, f"'{UNRECOGNISED_KEY}'", "…")]
    assert unnamed == "invalid label: String should have at most 37 characters"
    assert unnamed_records == [_refused_record(HELD, "'label'", "37")]


async def _call_over_http(tool: str, arguments: dict) -> str:
    """A tool call through a new app's MCP endpoint (`create_app`), with a bearer: the
    text of the error result it answers."""
    bearer = await _bearer()
    async with _enforced_mcp() as client:
        common = await _session(client, bearer)
        call = {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        resp = await client.post("/mcp/", json=call, headers=common)
    [message] = _messages(resp)
    assert message["result"]["isError"] is True, message
    [content] = message["result"]["content"]
    return content["text"]


async def test_two_apps_built_in_one_process_hold_the_same_tool(anon_client, held_tool):
    """The control in a first app and in a second app built in the same process, with the
    tool registered again from the same function between them, as a factory that makes
    new components would: the same function is the same tool, so each app's refusal shows
    the declared constant, and the record kept beside it too. In the second app, a tool
    made from another function under the name still shows nothing."""
    shown, kept = [], []
    for _app in range(2):
        with _every_log_line() as lines:
            shown.append(await _call_over_http(held_tool, {"label": "x" * 38}))
        kept += _kept(lines, held_tool)
        _register(_held_probe)
    assert shown == ["invalid label: String should have at most 37 characters"] * 2
    assert kept == [_refused_record(held_tool, "'label'", "37")] * 2
    _register(_replacing_probe)
    with _every_log_line() as lines:
        replaced = await _call_over_http(held_tool, {"label": "x" * 42})
    assert replaced == "invalid label: String should have at most … characters"
    assert _kept(lines, held_tool) == [_refused_record(held_tool, f"'{UNRECOGNISED_KEY}'", "…")]


# --- registered values ------------------------------------------------------------------

_PROBE_RULE = ("probe_most", "must be at most {most}")


def _raises_the_rule(value: int) -> int:
    raise PydanticCustomError(*_PROBE_RULE, {"most": value})


class _RuleProbe(BaseModel):
    most: Annotated[int, AfterValidator(_raises_the_rule)]


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        pytest.param(8, True, id="the registered value"),
        pytest.param(9, False, id="another value"),
        pytest.param(SECRET_NUMBER_LIKE := 271828182845, False, id="a long number"),
    ],
)
async def test_a_registered_rule_shows_only_the_value_it_registered(monkeypatch, value, shown):
    """A registered name is not permission to show whatever travels under it (#67)."""
    from app import refusals

    rule = refusals.Rule(*_PROBE_RULE, params={"most": 8})
    monkeypatch.setattr(refusals, "RULES", MappingProxyType({**refusals.RULES, rule.type: rule}))
    probe = create_app()

    @probe.post("/rule")
    async def rule_route(body: _RuleProbe) -> dict:
        return {}

    declare_routes(probe)
    async with AsyncClient(
        transport=ASGITransport(app=probe, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        resp = await client.post("/rule", json={"most": value})
    [finding] = resp.json()["detail"]
    if shown:
        assert finding["msg"] == "must be at most 8"
        assert finding["ctx"] == {"most": 8}
    else:
        assert finding["msg"] == "must be at most …"
        assert "ctx" not in finding
        assert str(SECRET_NUMBER_LIKE) not in resp.text
