"""Every vocabulary, as Appendix A of `docs/schema.md` lists it, against the database (#4).

Rule 19: a vocabulary is text with a check named `ck_<table>_<column>`. For every
column Appendix A names, each value in the literal list is accepted, a value outside it
is refused by that check, and the null case has the outcome *Nulls* gives it: accepted
on a nullable column (a check passes when it evaluates to unknown) and refused by
`NOT NULL` on the others. The two lists of table names (`audit_log.entity_type`,
`corrections.entity_type`) are driven the same way.

Some values only fit beside others (a `building` item is an assembly, a `disposed` one
says how it went): `_companions` supplies those, and nothing else.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import text

from tests import schema_doc as doc
from tests.db_rows import CHECK, NOT_NULL, Rows, database, refused

pytestmark = pytest.mark.anyio

OUTSIDE = "not_in_the_vocabulary"
D1, D3 = date(2025, 3, 1), date(2025, 3, 31)
NOW = datetime(2026, 11, 22, 3, 0, tzinfo=UTC)

#: Columns written by statement rather than as a new row: the singleton, and a tenant's
#: settings (one row per tenant).
SINGLETON = "instance_settings"


def _precision(table: str, column: str, value: str) -> dict[str, Any]:
    fact = next(f for f in doc.dated_facts() if (f.table, f.precision) == (table, column))
    dates = {"exact": (D1, D1), "approximate": (D1, D3)}.get(value, (None, None))
    out: dict[str, Any] = {fact.lower: dates[0], fact.upper: dates[1]}
    if (table, column) == ("coverages", "ends_precision") and value != "unknown":
        out["end_basis"] = "recorded"
    if (table, column) == ("cases", "resolved_precision") and value != "unknown":
        out["status"] = "resolved"
    return out


async def _principal(rows: Rows) -> uuid.UUID:
    return (await rows.add("principal"))["id"]


async def _companions(rows: Rows, table: str, column: str, value: Any) -> dict[str, Any]:
    """What else a row needs for `column = value` to be the only thing under test."""
    if column.endswith("_precision"):
        return _precision(table, column, value)
    match (table, column, value):
        case ("items", "stage", "building"):
            return {"form": "assembly"}
        case ("items", "stage", "disposed"):
            return {"disposition": "sold"}
        case ("items", "disposition", _):
            return {"stage": "disposed"}
        case ("events", "type", "stage_changed"):
            return {"to_stage": "in_service"}
        case ("events", "type", "condition_changed"):
            return {"to_condition": "failed"}
        case ("events", "type", "section_changed"):
            return {
                "from_section_id": (await rows.section())["id"],
                "to_section_id": (await rows.add("sections"))["id"],
            }
        case ("events", "from_stage", _):
            return {"type": "stage_changed", "to_stage": "in_service"}
        case ("events", "to_stage", "disposed"):
            return {"type": "stage_changed", "to_disposition": "sold"}
        case ("events", "to_stage", _):
            return {"type": "stage_changed"}
        case ("events", "to_disposition", _):
            return {"type": "stage_changed", "to_stage": "disposed"}
        case ("events", "from_condition", _):
            return {"type": "condition_changed", "to_condition": "failed"}
        case ("events", "to_condition", _):
            return {"type": "condition_changed"}
        case ("coverages", "end_basis", "calculated"):
            return {
                "starts_precision": "exact",
                "starts_on": date(2025, 2, 12),
                "starts_on_latest": date(2025, 2, 12),
                "duration_months": 12,
                "ends_precision": "exact",
                "ends_on": date(2026, 2, 12),
                "ends_on_latest": date(2026, 2, 12),
            }
        case ("coverages", "end_basis", _):
            return {
                "ends_precision": "exact",
                "ends_on": D1,
                "ends_on_latest": D1,
                "basis_note": "Confirmed in writing.",
            }
        case ("claims", "outcome", _):
            return {"status": "resolved"}
        case ("changesets", "status", "confirmed"):
            return {
                "confirmed_at": NOW,
                "result": {},
                "confirmed_by_principal_id": await _principal(rows),
            }
        case ("audit_log", "action", "update"):
            return {"before": {"name": "old"}}
        case ("audit_log", "action", "delete"):
            return {"before": {"name": "old"}, "after": None}
        case ("audit_log", "action", "confirm" | "discard"):
            return {"entity_type": "changesets", "after": None}
        case ("audit_log", "credential_kind", _):
            return {"principal_id": await _principal(rows), "credential_id": uuid.uuid4()}
        case ("audit_log", "entity_type", "changesets"):
            return {"after": None}
        case ("corrections", "entity_type", "items"):
            item_id = (await rows.add("items"))["id"]
            return {"entity_id": item_id, "item_id": item_id}
        case ("corrections", "kind", "removed"):
            return {"after": None}
        case ("asset_tags", "state", "reserved"):
            return {
                "item_id": None,
                "changeset_id": (await rows.add("changesets"))["id"],
                "changeset_local_id": "t1",
            }
        case ("asset_tags", "state", "retired"):
            return {"retired_at": NOW}
        case ("alert_states", "subject_type", _):
            return {"subject_id": uuid.uuid4()}
        case ("backup_runs", "status", status) if status != "running":
            return {"finished_at": NOW}
        case ("attachments", "storage", "linked"):
            return {
                "filename": None,
                "media_type": None,
                "byte_size": None,
                "sha256": None,
                "external_source": "paperless",
                "external_id": "27",
            }
        case ("attachments", "storage", status) if status != "stored":
            # Neither stored nor linked: a row with no file and no link, so that only the
            # vocabulary check has anything to refuse.
            return {"filename": None, "media_type": None, "byte_size": None, "sha256": None}
        case ("fields", "data_type", "select"):
            return {"options": ["one"]}
        case ("tenant_settings", _, _):
            tenant_id = uuid.uuid4()
            await rows.conn.execute(
                text("INSERT INTO tenant (id, name, is_default) VALUES (:id, 'Bare', false)"),
                {"id": tenant_id},
            )
            return {"tenant_id": tenant_id}
    return {}


def _cases() -> list[tuple[str, str, str, tuple[str, ...]]]:
    """`(table, column, vocabulary, values)` for every column Appendix A names, and the
    two lists of table names."""
    values = doc.vocabularies()
    out = [
        (table, column, vocabulary, values[vocabulary])
        for (table, column), vocabulary in sorted(doc.vocabulary_columns().items())
        if vocabulary != "token_scope"
    ]
    out.append(("audit_log", "entity_type", "audited tables", doc.audited_tables()))
    out.append(("corrections", "entity_type", "correctable tables", doc.correctable_tables()))
    return out


CASES = _cases()


async def test_appendix_a_is_read_whole():
    """The matrix covers every usage Appendix A lists: a parser that read nothing would
    otherwise leave an empty parametrize, which skips."""
    assert len(doc.vocabulary_columns()) == 67
    assert len(CASES) == 66 + 2


async def _write(rows: Rows, table: str, column: str, value: Any) -> tuple[str, dict]:
    if table == SINGLETON:
        return f"UPDATE instance_settings SET {column} = :v", {"v": value}
    extra = await _companions(rows, table, column, value)
    return rows.sql(table, await rows.values(table, **{column: value, **extra}))


@pytest.mark.parametrize(
    ("table", "column", "vocabulary", "values"), CASES, ids=[f"{c[0]}.{c[1]}" for c in CASES]
)
async def test_each_value_is_accepted_and_one_outside_is_refused(table, column, vocabulary, values):
    assert values, vocabulary
    async with database() as conn:
        rows = await Rows.default(conn)
        for value in values:
            sql, params = await _write(rows, table, column, value)
            await conn.execute(text(sql), params)
        sql, params = await _write(rows, table, column, OUTSIDE)
        error = await refused(conn, sql, params)
        assert (error.sqlstate, error.constraint_name) in _refusers(table, column)


def _refusers(table: str, column: str) -> set[tuple[str, str]]:
    """Who may refuse a value outside the vocabulary: its own check. On a dated fact's
    precision the shape check (`ck_<table>_<fact>_date_shape`) names each value too, and
    is evaluated first (Postgres checks a row's constraints in name order), so it speaks
    for both. That vocabulary check is shadowed: no row can reach it, and only the
    catalog test (`test_schema_catalog.py`) notices it gone."""
    out = {(CHECK, f"ck_{table}_{column}")}
    for fact in doc.dated_facts():
        if (fact.table, fact.precision) == (table, column):
            out.add((CHECK, fact.check))
    return out


@pytest.mark.parametrize(
    ("table", "column", "vocabulary", "values"), CASES, ids=[f"{c[0]}.{c[1]}" for c in CASES]
)
async def test_the_null_case(table, column, vocabulary, values):
    """Null on a nullable vocabulary column is "not applicable" or "unknown", and the
    check lets it through; a column that must hold a value refuses it by `NOT NULL`."""
    async with database() as conn:
        nullable = (
            await conn.execute(
                text(
                    "SELECT is_nullable = 'YES' FROM information_schema.columns "
                    "WHERE table_name = :t AND column_name = :c"
                ),
                {"t": table, "c": column},
            )
        ).scalar_one()
        rows = await Rows.default(conn)
        if table == SINGLETON:
            sql, params = f"UPDATE instance_settings SET {column} = NULL", {}
        else:
            # No companions: a null is the absence of the value, so nothing goes with it.
            # A tenant's settings row still needs a tenant of its own.
            extra = (
                await _companions(rows, table, column, None) if table == "tenant_settings" else {}
            )
            sql, params = rows.sql(table, await rows.values(table, **{**extra, column: None}))
        if nullable:
            await conn.execute(text(sql), params)
        else:
            error = await refused(conn, sql, params)
            assert (error.sqlstate, error.column_name) == (NOT_NULL, column)


SCOPES = ("read", "write", "admin", "sensitive")


async def test_token_scopes_hold_the_stored_list_to_the_vocabulary():
    """`token_scope` is held on the stored, comma-separated form
    (`ck_personal_access_token_scopes`): each identifier, alone and in a list, is
    accepted, and anything the code would not have written is refused."""
    assert doc.vocabularies()["token_scope"] == SCOPES
    async with database() as conn:
        rows = await Rows.default(conn)
        for scopes in [*SCOPES, "read,write", "read,sensitive", "read,write,admin,sensitive"]:
            await rows.add("personal_access_token", scopes=scopes)
        for bad in [
            "",
            "READ",
            "read,",
            ",read",
            "read write",
            "read;write",
            "delete",
            "read,delete",
            " read",
        ]:
            values = await rows.values("personal_access_token", scopes=bad)
            error = await refused(conn, *rows.sql("personal_access_token", values))
            assert (error.sqlstate, error.constraint_name) == (
                CHECK,
                "ck_personal_access_token_scopes",
            ), bad
        values = await rows.values("personal_access_token", scopes=None)
        error = await refused(conn, *rows.sql("personal_access_token", values))
        assert (error.sqlstate, error.column_name) == (NOT_NULL, "scopes")


# --- the whole accepted set --------------------------------------------------------
_DEFINITIONS = """
SELECT co.conname, pg_get_constraintdef(co.oid) FROM pg_constraint co
JOIN pg_namespace n ON n.oid = co.connamespace
WHERE co.contype = 'c' AND n.nspname = current_schema()
"""
_LITERAL = re.compile(r"'((?:[^']|'')*)'::(?:text|character varying)")


async def _definitions() -> dict[str, str]:
    async with database() as conn:
        return {r[0]: r[1] for r in (await conn.execute(text(_DEFINITIONS))).all()}


def _accepted(column: str, definition: str) -> list[str]:
    """The values a vocabulary check accepts, read from its definition. The check must
    be exactly "the column is one of these literals" (as `one_of` writes it, on a text
    column or on the template's varchar), so the literals are the whole accepted set:
    anything else in the expression fails here rather than being read past."""
    values = [v.replace("''", "'") for v in _LITERAL.findall(definition)]
    skeleton = re.sub(r"L(?:, L)*", "L", _LITERAL.sub("L", definition))
    assert skeleton in {
        f"CHECK (({column} = ANY (ARRAY[L])))",
        f"CHECK ((({column})::text = ANY ((ARRAY[L])::text[])))",
        f"CHECK (({column} = L))",
        f"CHECK ((({column})::text = L))",
    }, definition
    return values


@pytest.mark.parametrize(
    ("table", "column", "vocabulary", "values"), CASES, ids=[f"{c[0]}.{c[1]}" for c in CASES]
)
async def test_the_check_accepts_exactly_the_documents_list(table, column, vocabulary, values):
    """The check's whole accepted set is Appendix A's list: a value the document drops
    fails, and so does one the database has and the document does not. A count would
    not do it: a substituted value keeps the count."""
    accepted = _accepted(column, (await _definitions())[f"ck_{table}_{column}"])
    assert len(accepted) == len(set(accepted)), "a value twice"
    assert set(accepted) == set(values), vocabulary


async def test_token_scopes_check_accepts_exactly_the_documents_list():
    """`ck_personal_access_token_scopes` names the vocabulary twice, once for the first
    identifier and once for each after a comma, and both are Appendix A's list."""
    definition = (await _definitions())["ck_personal_access_token_scopes"]
    match = re.fullmatch(
        r"CHECK \(\(\(scopes\)::text ~ '\^\(([a-z|]+)\)\(,\(([a-z|]+)\)\)\*\$'::text\)\)",
        definition,
    )
    assert match is not None, definition
    first, rest = (group.split("|") for group in match.groups())
    assert first == rest
    assert set(first) == set(doc.vocabularies()["token_scope"])
    assert len(first) == len(set(first))


_FORM_KEYS = """
SELECT src.relname, sa.attname
FROM pg_constraint co
JOIN pg_class src ON src.oid = co.conrelid
JOIN pg_class dst ON dst.oid = co.confrelid
JOIN pg_namespace n ON n.oid = src.relnamespace
CROSS JOIN LATERAL unnest(co.conkey, co.confkey) AS k(src_n, dst_n)
JOIN pg_attribute sa ON sa.attrelid = co.conrelid AND sa.attnum = k.src_n
JOIN pg_attribute da ON da.attrelid = co.confrelid AND da.attnum = k.dst_n
WHERE co.contype = 'f' AND n.nspname = current_schema()
  AND dst.relname = 'items' AND da.attname = 'form'
"""


async def test_the_form_columns_are_exactly_the_keys_that_repeat_an_items_form():
    """Appendix A's five form columns are exactly the columns a foreign key holds to
    `items.form`, and none has a vocabulary check of its own: the key is what holds
    it to the five values."""
    async with database() as conn:
        keyed = {tuple(r) for r in (await conn.execute(text(_FORM_KEYS))).all()}
    assert keyed == set(doc.form_columns())
    definitions = await _definitions()
    assert {f"ck_{t}_{c}" for t, c in doc.form_columns()} & set(definitions) == set()
    assert set(doc.form_columns()) & set(doc.vocabulary_columns()) == set()


async def test_the_open_vocabularies_have_a_format_check_and_no_value_list():
    """Appendix A's open vocabularies are Conventions → *Vocabularies*' list, and each
    has a `ck_<table>_<column>_shape` check and no `ck_<table>_<column>`."""
    appendix, conventions = doc.open_vocabularies()
    assert appendix == conventions
    definitions = await _definitions()
    for table, column in appendix:
        assert f"ck_{table}_{column}_shape" in definitions, (table, column)
        assert f"ck_{table}_{column}" not in definitions, (table, column)
        assert (table, column) not in doc.vocabulary_columns()
