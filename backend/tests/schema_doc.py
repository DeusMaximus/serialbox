"""The literal lists in `docs/schema.md`, read from the document itself.

`docs/schema.md` is the contract revision 001 is built to (#4), and its appendices are
"the literal lists revision 001's tests compare the database with, in both
directions". This module reads those lists out of the document, so a test compares
the database with what the document says, never with the models or the migration
(which would only show the code agreeing with itself). It reads:

- Appendix A: every vocabulary, its values and the columns that use it, and the two
  lists of table names that `audit_log.entity_type` and `corrections.entity_type` hold;
- Appendix B: the tenant-owned and instance-scoped tables, the foreign keys between
  tenant-owned tables and the others, the cascades, the money columns, and the dated
  facts;
- Conventions → Money: the columns allowed to be `numeric` or floating point;
- every table section's column rows (name, type, nullability, default, and the
  vocabulary a text column is held to), with the standard columns and the three
  columns of a dated fact as Conventions gives them;
- every table section's own list of named keys, checks and indexes, and the SQL
  expression of each check it names.

Each list is checked against the count the document states in words (Appendix B says
"All 100"), so a parser that silently reads nothing fails rather than passing an empty
comparison. Nothing here knows a table name the document does not say.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from pathlib import Path

DOC = Path(__file__).resolve().parents[2] / "docs/schema.md"


@dataclass(frozen=True)
class ForeignKey:
    table: str
    columns: tuple[str, ...]
    references: str
    referenced_columns: tuple[str, ...]

    @property
    def id_column(self) -> str:
        """The column that names the referenced row: the one matched to its `id`."""
        return self.columns[self.referenced_columns.index("id")]

    @property
    def name(self) -> str:
        """`fk_<table>_<column>_<target>`, the document's naming convention."""
        return f"fk_{self.table}_{self.id_column}_{self.references}"


@functools.cache
def text() -> str:
    return DOC.read_text(encoding="utf-8")


def _section(heading: str) -> str:
    """The body under a `##`/`###` heading, up to the next heading of any level."""
    lines = text().splitlines()
    for i, line in enumerate(lines):
        if re.fullmatch(r"#{2,4} " + re.escape(heading), line):
            body = []
            for nxt in lines[i + 1 :]:
                if re.match(r"#{2,4} ", nxt):
                    break
                body.append(nxt)
            return "\n".join(body)
    raise LookupError(f"docs/schema.md has no heading {heading!r}")


def _ticks(fragment: str) -> list[str]:
    return re.findall(r"`([^`]+)`", fragment)


def _rows(body: str) -> list[list[str]]:
    """The body rows of the first markdown table in `body`, as cells."""
    rows = [line for line in body.splitlines() if line.startswith("|")]
    return [[c.strip() for c in r.strip("|").split("|")] for r in rows[2:]]


def _stated_count(pattern: str, body: str) -> int:
    match = re.search(pattern, body)
    if not match:
        raise LookupError(f"docs/schema.md states no count matching {pattern!r}")
    return int(match.group(1))


# --- Appendix A ------------------------------------------------------------------
@functools.cache
def vocabularies() -> dict[str, tuple[str, ...]]:
    """Every vocabulary in Appendix A, with its values."""
    body = _section("Appendix A: vocabularies")
    out = {_ticks(r[0])[0]: tuple(_ticks(r[1])) for r in _rows(body)}
    assert len(out) == _stated_count(r"There are\s+(\d+)\.", body), "Appendix A count"
    return out


@functools.cache
def vocabulary_columns() -> dict[tuple[str, str], str]:
    """`(table, column)` -> the vocabulary Appendix A says it uses."""
    out = {}
    for r in _rows(_section("Appendix A: vocabularies")):
        vocabulary = _ticks(r[0])[0]
        for used in _ticks(r[2]):
            table, column = used.split(".")
            out[(table, column)] = vocabulary
    return out


def _table_name_list(check: str) -> tuple[str, ...]:
    body = _section("Appendix A: vocabularies")
    line = next(x for x in body.splitlines() if x.startswith(f"- `{check}`"))
    return tuple(_ticks(line.split(":", 1)[1]))


@functools.cache
def audited_tables() -> tuple[str, ...]:
    """What `ck_audit_log_entity_type` allows (Appendix A)."""
    out = _table_name_list("ck_audit_log_entity_type")
    line = next(
        x for x in text().splitlines() if x.startswith("- `ck_audit_log_entity_type`, the audited")
    )
    assert len(out) == _stated_count(r"the audited tables \((\d+)\)", line)
    return out


@functools.cache
def correctable_tables() -> tuple[str, ...]:
    """What `ck_corrections_entity_type` allows (Appendix A)."""
    return _table_name_list("ck_corrections_entity_type")


# --- Appendix B ------------------------------------------------------------------
@functools.cache
def tenant_owned_tables() -> tuple[str, ...]:
    body = _section("Tables")
    para = body.split("**Tenant-owned (")[1]
    count = int(para.split(")")[0])
    names = tuple(_ticks(para.split("\n\n")[1]))
    assert len(names) == count, "Appendix B tenant-owned count"
    return names


@functools.cache
def instance_tables() -> tuple[str, ...]:
    body = _section("Tables")
    para = body.split("**Instance-scoped (")[1]
    count = int(para.split(")")[0])
    names = tuple(_ticks(para.split("\n\n")[1]))
    assert len(names) == count, "Appendix B instance-scoped count"
    return names


@functools.cache
def tenant_foreign_keys() -> tuple[ForeignKey, ...]:
    """Appendix B → *Foreign keys between tenant-owned tables*."""
    body = _section("Foreign keys between tenant-owned tables")
    out = tuple(
        ForeignKey(_ticks(r[0])[0], tuple(_ticks(r[1])), _ticks(r[2])[0], tuple(_ticks(r[3])))
        for r in _rows(body)
    )
    assert len(out) == _stated_count(r"All (\d+)\.", body), "tenant foreign-key count"
    return out


@functools.cache
def other_foreign_keys() -> tuple[ForeignKey, ...]:
    """Appendix B → *Other foreign keys*: each a single column to an instance table's id."""
    body = _section("Other foreign keys")
    out = []
    for r in _rows(body):
        target, column = re.fullmatch(r"`(\w+)` \(`(\w+)`\)", r[2]).groups()
        out.append(ForeignKey(_ticks(r[0])[0], (_ticks(r[1])[0],), target, (column,)))
    assert len(out) == _stated_count(r"The (\d+) that touch", body), "other foreign-key count"
    return tuple(out)


@functools.cache
def cascades() -> frozenset[tuple[str, str, str]]:
    """`(table, column, target)` for each `ON DELETE CASCADE` key (Appendix B)."""
    out = set()
    for line in _section("Cascades").splitlines():
        match = re.fullmatch(r"- `(\w+)\.(\w+)` → `(\w+)`: `ON DELETE CASCADE`", line)
        if match:
            out.add(match.groups())
    assert out, "no cascades read"
    return frozenset(out)


@functools.cache
def update_cascades() -> frozenset[tuple[str, str, str]]:
    """`(table, column, target)` for each `ON UPDATE CASCADE` key (Appendix B)."""
    out = set()
    for line in _section("Keys that follow a corrected form").splitlines():
        match = re.fullmatch(r"- `(\w+)\.(\w+)` → `(\w+)`: `ON UPDATE CASCADE`", line)
        if match:
            out.add(match.groups())
    assert out, "no update cascades read"
    return frozenset(out)


@functools.cache
def money_columns() -> dict[tuple[str, str], tuple[str, str]]:
    """`(table, amount column)` -> `(table, currency column)` (Appendix B → *Money columns*)."""
    out = {}
    for r in _rows(_section("Money columns")):
        table, column = _ticks(r[0])[0].split(".")
        currency_table, currency_column = _ticks(r[1])[0].split(".")
        out[(table, column)] = (currency_table, currency_column)
    assert out, "no money columns read"
    return out


@functools.cache
def numeric_columns() -> dict[tuple[str, str], str]:
    """The only `numeric` or floating-point columns, with their types (Conventions → Money)."""
    body = _section("Money")
    sentence = body.split("The only `numeric` or floating-point columns in the schema")[1]
    sentence = sentence.split("\n- ")[0]
    out = {}
    for column, kind in re.findall(r"`(\w+\.\w+)` \(([a-z ]+)\)", sentence):
        table, name = column.split(".")
        out[(table, name)] = kind
    assert out, "no numeric columns read"
    return out


@dataclass(frozen=True)
class DatedFact:
    table: str
    precision: str

    @property
    def base(self) -> str:
        return self.precision.removesuffix("_precision")

    @property
    def lower(self) -> str:
        """`<fact>_on`, or `occurred_at` on events and case entries (Conventions → Dated
        facts)."""
        return "occurred_at" if self.base == "occurred" else f"{self.base}_on"

    @property
    def upper(self) -> str:
        return f"{self.lower}_latest"

    @property
    def check(self) -> str:
        return f"ck_{self.table}_{self.base}_date_shape"


@functools.cache
def dated_facts() -> tuple[DatedFact, ...]:
    out = []
    for line in _section("Dated fact columns").splitlines():
        match = re.fullmatch(r"- `(\w+)`: (.+)", line)
        if match:
            out += [DatedFact(match.group(1), p) for p in _ticks(match.group(2))]
    assert out, "no dated facts read"
    return tuple(out)


# --- the table sections ----------------------------------------------------------
@functools.cache
def table_sections() -> dict[str, str]:
    """`#### \\`table\\`` -> its section, for every table the document defines."""
    out = {}
    parts = re.split(r"^#### `(\w+)`\n", text(), flags=re.M)
    for name, body in zip(parts[1::2], parts[2::2], strict=True):
        out[name] = re.split(r"^#{2,4} ", body, flags=re.M)[0]
    return out


@functools.cache
def named_objects() -> dict[str, frozenset[str]]:
    """table -> every constraint and index name its section lists: the bullets under
    "Keys and constraints" and the names on its "Indexes:" line."""
    out = {}
    for table, body in table_sections().items():
        names = set()
        in_keys = False
        for line in body.splitlines():
            if line.startswith("Keys and constraints"):
                in_keys = True
                continue
            if in_keys:
                match = re.match(r"- `(\w+)`:", line)
                if match:
                    names.add(match.group(1))
                elif line.strip():
                    in_keys = False
            if line.startswith("Indexes:"):
                names.update(re.findall(r"`(\w+)` \(", line))
        out[table] = frozenset(names)
    return out


@functools.cache
def standard_columns() -> dict[str, frozenset[str]]:
    """table -> the standard columns its section names (`id`, `tenant_id`, ...)."""
    out = {}
    for table, body in table_sections().items():
        line = next((x for x in body.splitlines() if x.startswith("Standard columns:")), "")
        out[table] = frozenset(_ticks(line))
    return out


@functools.cache
def checks() -> dict[str, tuple[str, str]]:
    """check name -> `(table, its SQL expression)`, for every check a table section
    names with an expression: a bullet under "Keys and constraints" that gives the
    name, a colon and the expression in backticks. A later bullet that names the same
    check in prose is not read."""
    out: dict[str, tuple[str, str]] = {}
    for table, body in table_sections().items():
        for match in re.finditer(r"^- `(ck_\w+)`: `(.+?)`\.(?: |$)", body, flags=re.M):
            name, expression = match.groups()
            if name in out:
                raise AssertionError(f"docs/schema.md gives {name} two expressions")
            out[name] = (table, expression)
    assert out, "no check expressions read"
    return out


# --- the column rows -------------------------------------------------------------
@dataclass(frozen=True)
class Column:
    """One column as the document gives it. `type` is the document's spelling
    (`text`, `timestamptz`, `varchar(500)`, …), `default` the literal it gives after
    "default" (None: no default), and `held_to` the vocabulary or list a text column is
    held to, as its type cell names it."""

    table: str
    name: str
    type: str
    nullable: bool
    default: str | None
    held_to: str | None


_TYPE_CELL = re.compile(
    r"(?P<type>[a-z]+(?: [a-z]+)?(?:\(\d+\))?)"
    r"(?:, (?:`(?P<vocabulary>\w+)`|(?P<list>audited tables|correctable tables)))?"
    r"(?:, default `(?P<default>[^`]+)`)?"
)
_NULL_CELL = {"yes": True, "no": False}


def _parse_type(where: str, cell: str) -> tuple[str, str | None, str | None]:
    match = _TYPE_CELL.fullmatch(cell)
    if match is None:
        raise AssertionError(f"{where}: unreadable type cell {cell!r}")
    return match["type"], match["vocabulary"] or match["list"], match["default"]


def _parse_null(where: str, cell: str) -> bool:
    if cell not in _NULL_CELL:
        raise AssertionError(f"{where}: unreadable null cell {cell!r}")
    return _NULL_CELL[cell]


def _column_table(body: str, header: str) -> list[list[str]]:
    """The rows of the markdown table in `body` whose header row is `header`."""
    lines = body.splitlines()
    start = next((i for i, x in enumerate(lines) if x == header), None)
    if start is None:
        raise LookupError(f"no table headed {header!r}")
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows.append([c.strip() for c in line.strip("|").split("|")])
    return rows


@functools.cache
def standard_columns_shape() -> dict[str, tuple[str, bool, str | None]]:
    """Conventions → *Keys and the tenant key*: each standard column's type, whether
    it is nullable, and its default."""
    out = {}
    body = _section("Keys and the tenant key")
    for cells in _column_table(body, "| Standard column | Type | Null | Meaning |"):
        (name,) = _ticks(cells[0])
        kind, held_to, default = _parse_type(f"standard {name}", cells[1])
        assert held_to is None, name
        out[name] = (kind, _parse_null(f"standard {name}", cells[2]), default)
    assert set(out) == {"id", "tenant_id", "created_at", "updated_at"}, set(out)
    return out


@functools.cache
def dated_fact_shape() -> tuple[tuple[str, bool, str | None, str | None], ...]:
    """Conventions → *Dated facts*: the date, the latest date and the precision, in
    that order, each as `(type, nullable, default, vocabulary)`."""
    rows = _column_table(_section("Dated facts"), "| Column | Type | Null | Holds |")
    out = []
    for cells in rows:
        kind, held_to, default = _parse_type(f"dated fact {cells[0]}", cells[1])
        out.append((kind, _parse_null(f"dated fact {cells[0]}", cells[2]), default, held_to))
    assert len(out) == 3, "a dated fact is three columns"
    return tuple(out)


_COLUMN_HEADER = "| Column | Type | Null | Meaning, and what a null means |"


@functools.cache
def columns() -> dict[tuple[str, str], Column]:
    """`(table, column)` -> the column, for every column of every table section: its
    rows, the three columns of each dated-fact row, and the standard columns its
    "Standard columns:" line names. A cell the reader cannot parse, a column given
    twice, or a table section with no column rows fails here rather than reading less."""
    out: dict[tuple[str, str], Column] = {}

    def put(column: Column) -> None:
        key = (column.table, column.name)
        if key in out:
            raise AssertionError(f"docs/schema.md gives {key} twice")
        out[key] = column

    for table, body in table_sections().items():
        rows = _column_table(body, _COLUMN_HEADER)
        if not rows:
            raise AssertionError(f"{table}: no column rows")
        for cells in rows:
            where = f"{table} {cells[0]}"
            if cells[1] == "dated fact":
                names = _ticks(cells[0])
                assert len(names) == 3, where
                nullable = _parse_null(where, cells[2])
                for name, (kind, shape_null, default, held_to) in zip(
                    names, dated_fact_shape(), strict=True
                ):
                    # The row's own null cell speaks for its two dates; the precision is
                    # as Conventions gives it.
                    is_date = held_to is None
                    put(
                        Column(
                            table,
                            name,
                            kind,
                            nullable if is_date else shape_null,
                            default,
                            held_to,
                        )
                    )
                continue
            (name,) = _ticks(cells[0])
            kind, held_to, default = _parse_type(where, cells[1])
            put(Column(table, name, kind, _parse_null(where, cells[2]), default, held_to))
        for name in sorted(standard_columns()[table]):
            kind, nullable, default = standard_columns_shape()[name]
            put(Column(table, name, kind, nullable, default, None))
    return out


@functools.cache
def template_tables() -> frozenset[str]:
    """The tables the starter template built (*The starter template's tables*, the
    "Here" column): the only ones whose `text` columns may be declared as the unbounded
    `varchar` the template uses (Conventions → *Text and timestamps*)."""
    rows = _column_table(
        _section("The starter template's tables"),
        "| Template table | Here | What revision 001 changes |",
    )
    out = frozenset(_ticks(cells[1])[0] for cells in rows)
    assert len(out) == 10, "the starter template creates ten tables"
    return out


# --- the other lists in Appendix A -----------------------------------------------
_WORDS = {"Four": 4, "Five": 5, "Six": 6}


@functools.cache
def form_columns() -> frozenset[tuple[str, str]]:
    """Appendix A: the columns that repeat `items.form` as the third column of a key,
    and have no vocabulary check of their own. A bare name is a column of the table the
    name before it gave."""
    body = _section("Appendix A: vocabularies")
    match = re.search(
        r"^(\w+) columns hold a form and are not in the table above:(.+?)Each", body, re.M | re.S
    )
    if match is None:
        raise LookupError("Appendix A states no list of form columns")
    out, table = set(), None
    for tick in _ticks(match.group(2)):
        if "." in tick:
            table, tick = tick.split(".")
        out.add((table, tick))
    assert len(out) == _WORDS[match.group(1)], "Appendix A form-column count"
    return frozenset(out)


@functools.cache
def open_vocabularies() -> tuple[frozenset[tuple[str, str]], frozenset[tuple[str, str]]]:
    """The open vocabularies, as Appendix A lists them and as Conventions →
    *Vocabularies* lists them: `(table, column)` each."""

    def read(body: str, lead: str) -> frozenset[tuple[str, str]]:
        """The `table.column` names in the paragraph or bullet that `lead` opens."""
        after = body.split(lead, 1)[1]
        paragraph = re.split(r"\n\n|\n- ", after, maxsplit=1)[0]
        names = re.findall(r"`(\w+)\.(\w+)`", paragraph)
        return frozenset(names)

    appendix = read(_section("Appendix A: vocabularies"), "Open vocabularies, with a format check")
    conventions = read(_section("Vocabularies"), "Open vocabularies owned by the code")
    assert appendix, "no open vocabularies read"
    return appendix, conventions
