"""What the models write is what the schema tests write (#4; rule 6).

The schema tests bind values straight into SQL, where Python `None` is SQL `NULL`. A
model writes through SQLAlchemy's types, and plain `JSONB` turns `None` into the JSON
value `null`, which the database does not read as null. So every JSON document column
a model maps is held here through the ORM: `None` on a nullable one is stored as SQL
`NULL` and passes the checks that read `IS NULL`; `None` on a `NOT NULL` one is
refused by `NOT NULL`, not slipped past it as JSON `null`. The list is a literal,
compared with the catalog so that a new JSON column without a case here fails.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_engine
from app.models import AuditLog, Changeset, Correction, Field
from tests.db_rows import NOT_NULL, Rows

pytestmark = pytest.mark.anyio

#: (table, column, nullable). The template's `mcp_oauth_state.value` is not a model's:
#: its storage library writes it.
JSON_COLUMNS = {
    ("audit_log", "before", True),
    ("audit_log", "after", True),
    ("changesets", "manifest", False),
    ("changesets", "result", True),
    ("corrections", "before", False),
    ("corrections", "after", True),
    ("fields", "options", True),
}


async def test_the_json_columns_are_exactly_these():
    async with get_engine().connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT table_name, column_name, is_nullable = 'YES' "
                "FROM information_schema.columns WHERE table_schema = 'public' "
                "AND data_type = 'jsonb' AND table_name <> 'mcp_oauth_state'"
            )
        )
        assert {tuple(r) for r in rows} == JSON_COLUMNS


def _valid(table: str, tenant_id: uuid.UUID) -> Any:
    """A valid model of `table`, needing no other row."""
    common = {"tenant_id": tenant_id}
    return {
        "audit_log": lambda: AuditLog(
            **common,
            source="ui",
            operation_id=uuid.uuid4(),
            entity_type="items",
            entity_id=uuid.uuid4(),
            action="update",
            summary="Renamed.",
            before={"name": "old"},
            after={"name": "new"},
        ),
        "changesets": lambda: Changeset(
            **common, source="mcp", manifest={"version": 1, "operations": []}
        ),
        "corrections": lambda: Correction(
            **common,
            entity_type="events",
            entity_id=uuid.uuid4(),
            kind="amended",
            reason="Wrong item.",
            before={"notes": "old"},
            after={"notes": "new"},
            operation_id=uuid.uuid4(),
        ),
        "fields": lambda: Field(
            **common,
            key=f"field_{uuid.uuid4().hex[:8]}",
            label="Field",
            description="A field.",
            target="product",
            data_type="select",
            options=["one"],
        ),
    }[table]()


#: What else a valid row must say when the column is absent: a created row has no
#: before-image, a deleted one no after-image, a removed correction no after-image, a
#: field that is not a select no options.
_ABSENT = {
    ("audit_log", "before"): {"action": "create"},
    ("audit_log", "after"): {"action": "delete"},
    ("corrections", "after"): {"kind": "removed"},
    ("fields", "options"): {"data_type": "text"},
}


@pytest.mark.parametrize(
    ("table", "column", "nullable"),
    sorted(JSON_COLUMNS),
    ids=[f"{t}.{c}" for t, c, _ in sorted(JSON_COLUMNS)],
)
async def test_none_through_the_orm_is_sql_null(table, column, nullable):
    async with get_engine().connect() as conn:
        transaction = await conn.begin()
        try:
            tenant_id = (await Rows.default(conn)).tenant_id
            session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
            row = _valid(table, tenant_id)
            for key, value in _ABSENT.get((table, column), {}).items():
                setattr(row, key, value)
            setattr(row, column, None)
            session.add(row)
            if nullable:
                await session.flush()
                stored = (
                    await conn.execute(
                        text(f"SELECT {column} IS NULL FROM {table} WHERE id = :id"),
                        {"id": row.id},
                    )
                ).scalar_one()
                assert stored is True
            else:
                with pytest.raises(IntegrityError) as caught:
                    await session.flush()
                error = caught.value.orig.__cause__
                assert (error.sqlstate, error.column_name) == (NOT_NULL, column)
        finally:
            await transaction.rollback()
