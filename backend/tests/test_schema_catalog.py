"""Revision 001's catalog against the literal lists in `docs/schema.md` (#4).

Every comparison runs in both directions: anything the database has that the
document does not fails, as well as anything the document names that the database
lacks. The expected side is read from the document (`tests/schema_doc.py`), never
from the models or the migration, so a table, key or check dropped from both of them
together is still caught. Rules 4, 6, 7, 13, 15 and 19 (`docs/schema.md` → *The rule
map*, the "001" column).
"""

import re
from collections import Counter

import pytest
from sqlalchemy import text

from app.db import get_engine
from tests import schema_doc as doc

pytestmark = pytest.mark.anyio


async def _rows(sql: str) -> list[tuple]:
    async with get_engine().connect() as conn:
        return [tuple(r) for r in (await conn.execute(text(sql))).all()]


_TABLES = """
SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relname <> 'alembic_version'
"""

_COLUMNS = """
SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
       pg_get_expr(d.adbin, d.adrelid)
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
  AND c.relname <> 'alembic_version'
"""

_FOREIGN_KEYS = """
SELECT co.conname, src.relname,
       array(SELECT a.attname FROM unnest(co.conkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute a ON a.attrelid = co.conrelid AND a.attnum = k.n ORDER BY k.i),
       dst.relname,
       array(SELECT a.attname FROM unnest(co.confkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute a ON a.attrelid = co.confrelid AND a.attnum = k.n ORDER BY k.i),
       co.confdeltype::text, co.condeferrable, co.condeferred
FROM pg_constraint co
JOIN pg_class src ON src.oid = co.conrelid
JOIN pg_class dst ON dst.oid = co.confrelid
JOIN pg_namespace n ON n.oid = src.relnamespace
WHERE co.contype = 'f' AND n.nspname = 'public'
"""

_NAMES = """
SELECT cl.relname, co.conname FROM pg_constraint co
JOIN pg_class cl ON cl.oid = co.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace
WHERE n.nspname = 'public' AND cl.relname <> 'alembic_version'
UNION
SELECT tablename, indexname FROM pg_indexes
WHERE schemaname = 'public' AND tablename <> 'alembic_version'
"""


async def test_the_tables_are_exactly_the_documents_and_no_systems_table_exists():
    """Rules 13 and 15: the database's tables are exactly Appendix B's two lists, so a
    second table for systems, or a table with no place in either list, fails."""
    tenant, instance = set(doc.tenant_owned_tables()), set(doc.instance_tables())
    assert not tenant & instance
    actual = {r[0] for r in await _rows(_TABLES)}
    assert actual - (tenant | instance) == set(), "tables the document does not list"
    assert (tenant | instance) - actual == set(), "tables the document lists and 001 lacks"


async def test_only_alembic_version_sits_beside_them():
    actual = {r[0] for r in await _rows(_TABLES.replace("AND c.relname <> 'alembic_version'", ""))}
    assert actual - set(doc.tenant_owned_tables()) - set(doc.instance_tables()) == {
        "alembic_version"
    }


async def test_every_tenant_owned_table_has_a_not_null_tenant_key_and_no_other_does():
    """Rule 15: `tenant_id uuid NOT NULL` on each of the 45; on the instance tables
    only `security_event` has one, and it is nullable (Appendix B → *Tables*)."""
    columns = {(r[0], r[1]): (r[2], r[3]) for r in await _rows(_COLUMNS)}
    for table in doc.tenant_owned_tables():
        assert columns.get((table, "tenant_id")) == ("uuid", True), table
    with_key = {t for t in doc.instance_tables() if (t, "tenant_id") in columns}
    assert with_key == {"security_event"}
    assert columns[("security_event", "tenant_id")] == ("uuid", False)


async def test_the_foreign_keys_between_tenant_owned_tables_are_exactly_the_list():
    """Rule 15: Appendix B's 100 keys between tenant-owned tables, column for column,
    and every one starts with the tenant key on both sides. Named by the convention
    `fk_<table>_<column>_<target>`."""
    tenant = set(doc.tenant_owned_tables())
    actual = {
        (r[1], tuple(r[2]), r[3], tuple(r[4])): r[0]
        for r in await _rows(_FOREIGN_KEYS)
        if r[1] in tenant and r[3] in tenant
    }
    expected = {
        (k.table, k.columns, k.references, k.referenced_columns): k.name
        for k in doc.tenant_foreign_keys()
    }
    assert set(actual) - set(expected) == set(), "keys the document does not list"
    assert set(expected) - set(actual) == set(), "keys the document lists and 001 lacks"
    for shape, name in actual.items():
        assert shape[1][0] == "tenant_id" and shape[3][0] == "tenant_id", name
        assert name == expected[shape]


async def test_the_other_foreign_keys_are_exactly_the_list():
    """Appendix B → *Other foreign keys*: the 55 that touch an instance-scoped table,
    each a single column to its `id`."""
    tenant = set(doc.tenant_owned_tables())
    actual = {
        (r[1], tuple(r[2]), r[3], tuple(r[4])): r[0]
        for r in await _rows(_FOREIGN_KEYS)
        if not (r[1] in tenant and r[3] in tenant)
    }
    expected = {
        (k.table, k.columns, k.references, k.referenced_columns): k.name
        for k in doc.other_foreign_keys()
    }
    assert set(actual) - set(expected) == set()
    assert set(expected) - set(actual) == set()
    for shape, name in actual.items():
        assert name == expected[shape]


async def test_every_key_restricts_except_the_listed_cascades_and_one_is_deferred():
    """Rule 4: every foreign key is `ON DELETE RESTRICT` except Appendix B's four
    cascades from disposable rows. "It is the one deferred key in the schema": the key
    from `audit_log` to a confirmed changeset (*The audit log*)."""
    rows = await _rows(_FOREIGN_KEYS)
    cascades = {(r[1], r[2][-1], r[3]) for r in rows if r[5] == "c"}
    assert cascades == set(doc.cascades())
    assert Counter(r[5] for r in rows) == {"r": len(rows) - len(cascades), "c": len(cascades)}
    assert {r[0] for r in rows if r[6]} == {"fk_audit_log_changeset_id_changesets"}
    assert {r[0] for r in rows if r[7]} == {"fk_audit_log_changeset_id_changesets"}


async def test_the_keys_that_follow_a_corrected_form_are_exactly_the_list():
    """Appendix B → *Keys that follow a corrected form*: the five keys that repeat an
    item's form are `ON UPDATE CASCADE`, and no other key in the schema acts on an
    update at all."""
    found = await _rows(
        "SELECT conname FROM pg_constraint co JOIN pg_namespace n ON n.oid = co.connamespace "
        "WHERE co.contype = 'f' AND n.nspname = current_schema() AND co.confupdtype <> 'a'"
    )
    cascading = await _rows(
        "SELECT conname FROM pg_constraint co JOIN pg_namespace n ON n.oid = co.connamespace "
        "WHERE co.contype = 'f' AND n.nspname = current_schema() AND co.confupdtype = 'c'"
    )
    expected = {f"fk_{table}_{column}_{target}" for table, column, target in doc.update_cascades()}
    assert len(expected) == 5
    assert {r[0] for r in cascading} == expected
    assert {r[0] for r in found} == expected


def _expected_names() -> dict[str, set[str]]:
    """Every name the document gives a table's keys, checks and indexes: the ones its
    section lists, and the ones its conventions imply (`pk_<table>`, the tenant-key
    target `uq_<table>_tenant_id_id`, a vocabulary's `ck_<table>_<column>`, a dated
    fact's shape check, and each foreign key)."""
    names = {table: set(found) for table, found in doc.named_objects().items()}
    for table in names:
        names[table].add(f"pk_{table}")
        if table in doc.tenant_owned_tables() and "id" in doc.standard_columns()[table]:
            names[table].add(f"uq_{table}_tenant_id_id")
    for table, column in doc.vocabulary_columns():
        names[table].add(f"ck_{table}_{column}")
    names["audit_log"].add("ck_audit_log_entity_type")
    names["corrections"].add("ck_corrections_entity_type")
    for fact in doc.dated_facts():
        names[fact.table].add(fact.check)
    for key in doc.tenant_foreign_keys() + doc.other_foreign_keys():
        names[key.table].add(key.name)
    return names


async def test_every_key_check_and_index_is_named_as_the_document_names_it():
    """Each table's constraints and indexes are exactly the names its section gives,
    with those its conventions imply. A constraint removed, renamed or added without
    the document saying so fails here (rules 1, 8, 14, 15, 17 and 19 all lean on a
    named object)."""
    expected = _expected_names()
    actual: dict[str, set[str]] = {}
    for table, name in await _rows(_NAMES):
        actual.setdefault(table, set()).add(name)
    assert set(actual) == set(expected)
    extra = {t: actual[t] - expected[t] for t in actual if actual[t] - expected[t]}
    missing = {t: expected[t] - actual[t] for t in expected if expected[t] - actual[t]}
    assert extra == {}, "named in the database and not in the document"
    assert missing == {}, "named in the document and not in the database"


async def test_the_money_columns_are_exactly_the_list_all_bigint_and_none_has_a_default():
    """Rules 6 and 7: every column named `…_minor` is an amount in Appendix B's list, is
    `bigint`, and has no default, because an unknown amount is never 0. The currency
    each is read in exists beside it."""
    columns = {(r[0], r[1]): (r[2], r[4]) for r in await _rows(_COLUMNS)}
    minor = {k for k in columns if k[1].endswith("_minor")}
    assert minor == set(doc.money_columns())
    for amount, currency in doc.money_columns().items():
        assert columns[amount] == ("bigint", None), amount
        assert columns[currency][0] in ("text", "character varying"), currency


async def test_the_numeric_and_floating_point_columns_are_exactly_the_three_measurements():
    """Rule 7: no amount is `numeric` or floating point. The only such columns are the
    three Conventions → Money lists, each with its type."""
    columns = await _rows(_COLUMNS)
    actual = {
        (r[0], r[1]): r[2]
        for r in columns
        if r[2] in ("numeric", "double precision", "real") or r[2].startswith("numeric(")
    }
    assert actual == doc.numeric_columns()


async def test_every_dated_fact_is_two_dates_and_a_precision_defaulting_to_unknown():
    """Rules 5 and 6: Appendix B → *Dated fact columns* is every `…_precision` column,
    each with its two `date` columns and defaulting to `unknown`."""
    columns = {(r[0], r[1]): (r[2], r[3], r[4]) for r in await _rows(_COLUMNS)}
    precision = {k for k in columns if k[1].endswith("_precision")}
    assert precision == {(f.table, f.precision) for f in doc.dated_facts()}
    for fact in doc.dated_facts():
        assert columns[(fact.table, fact.precision)] == ("text", True, "'unknown'::text")
        assert columns[(fact.table, fact.lower)][:2] == ("date", False), fact
        assert columns[(fact.table, fact.upper)][:2] == ("date", False), fact


async def test_no_table_has_an_is_draft_column_or_a_status_on_items():
    """Rules 3 and 4, and the settled decision on changesets: no live table carries a
    draft flag, and no column of `items` is named `status`."""
    columns = await _rows(_COLUMNS)
    assert [c for c in columns if c[1] == "is_draft"] == []
    assert [c for c in columns if "draft" in c[1]] == []
    assert [c for c in columns if c[0] == "items" and c[1] == "status"] == []


async def test_no_native_enum_no_trigger_and_no_stored_function():
    """Rule 19, and *Three kinds of mechanism*: vocabularies are text with a check, and
    the schema has no triggers and no stored functions."""
    assert await _rows("SELECT typname FROM pg_type WHERE typtype = 'e'") == []
    assert await _rows("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal") == []
    assert (
        await _rows(
            "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public'"
        )
        == []
    )


async def test_every_vocabulary_column_is_text():
    """Rule 19: a vocabulary column is text (or the template's unbounded varchar), never
    an enum type or a bounded string a longer value would not fit."""
    columns = {(r[0], r[1]): r[2] for r in await _rows(_COLUMNS)}
    for table_column in doc.vocabulary_columns():
        assert columns[table_column] in ("text", "character varying"), table_column
    assert columns[("audit_log", "entity_type")] == "text"
    assert columns[("corrections", "entity_type")] == "text"


# --- every column row ------------------------------------------------------------
#: How Postgres spells a type the document spells another way (`format_type`).
_PG_TYPE = {"timestamptz": "timestamp with time zone", "time": "time without time zone"}


def _pg_type(column: doc.Column) -> set[str]:
    """What the catalog may say for the document's type. `text` and an unbounded
    `varchar` are one thing to Postgres, and only the starter template's tables declare
    the latter (Conventions → *Text and timestamps*)."""
    if column.type == "text":
        return {"text", "character varying"} if column.table in doc.template_tables() else {"text"}
    bounded = re.fullmatch(r"varchar\((\d+)\)", column.type)
    if bounded:
        return {f"character varying({bounded.group(1)})"}
    return {_PG_TYPE.get(column.type, column.type)}


async def _catalog_columns() -> dict[tuple[str, str], tuple[str, bool, str | None]]:
    """`(table, column)` -> `(type, nullable, default expression)`, from the catalog."""
    return {(r[0], r[1]): (r[2], not r[3], r[4]) for r in await _rows(_COLUMNS)}


async def test_the_columns_are_exactly_the_documents_column_rows():
    """Every table section's column rows, its dated facts' three columns and its
    standard columns are the database's columns, in both directions: a column row
    deleted from the document fails as well as a column the revision drops or adds."""
    expected = set(doc.columns())
    actual = set(await _catalog_columns())
    assert actual - expected == set(), "columns the document does not give"
    assert expected - actual == set(), "columns the document gives and the database lacks"


async def test_each_column_has_the_documented_type():
    actual = await _catalog_columns()
    wrong = {
        key: (column.type, actual[key][0])
        for key, column in doc.columns().items()
        if key in actual and actual[key][0] not in _pg_type(column)
    }
    assert wrong == {}, "(document, database)"


async def test_each_column_has_the_documented_nullability():
    actual = await _catalog_columns()
    wrong = {
        key: column.nullable
        for key, column in doc.columns().items()
        if key in actual and actual[key][1] != column.nullable
    }
    assert wrong == {}, "the document's nullability, where the database differs"


async def test_each_column_has_the_documented_default_and_no_other_column_has_one():
    """A column the document gives no default has none in the database (rule 6: a
    default nobody chose is a fact nobody recorded), and a documented default is the
    database's. The two are compared by value, cast to the column's type, so `'03:00'`
    and `'03:00:00'::time without time zone` agree and `'daily'` and `'weekly'` do not.
    `now()` is the transaction's clock on both sides."""
    actual = await _catalog_columns()
    present = {key: column for key, column in doc.columns().items() if key in actual}
    missing_or_extra = {
        key: (column.default, actual[key][2])
        for key, column in present.items()
        if (column.default is None) != (actual[key][2] is None)
    }
    assert missing_or_extra == {}, "(document, database)"
    compared = [(key, column) for key, column in present.items() if column.default is not None]
    assert compared, "no documented default read"
    terms = [
        f"(CAST(({column.default}) AS {actual[key][0]}) IS NOT DISTINCT FROM ({actual[key][2]}))"
        for key, column in compared
    ]
    (row,) = await _rows(f"SELECT {', '.join(terms)}")
    wrong = {
        key: (column.default, actual[key][2])
        for (key, column), same in zip(compared, row, strict=True)
        if not same
    }
    assert wrong == {}, "(document, database)"


async def test_each_text_column_names_the_vocabulary_appendix_a_gives_it():
    """A type cell that names a vocabulary or a list of table names agrees with
    Appendix A's "Used by", in both directions, so a column row that names another
    vocabulary, or none, fails even though its type is still `text`."""
    lists = {
        "audited tables": "ck_audit_log_entity_type",
        "correctable tables": "ck_corrections_entity_type",
    }
    named = {key: c.held_to for key, c in doc.columns().items() if c.held_to is not None}
    vocabularies = {key: v for key, v in named.items() if v not in lists}
    assert vocabularies == doc.vocabulary_columns()
    assert {f"ck_{t}_{c}": held for (t, c), held in named.items() if held in lists} == {
        check: name for name, check in lists.items()
    }
