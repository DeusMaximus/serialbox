"""The revisions are one line, 001 then 002 then 003 then 004, and the models say what they say
(#4, #38, #58).

`alembic history` shows exactly four revisions, `004` on `003` on `002` on `001`, with nothing
before `001` and one head: the starter template's provisional revision is gone, not kept, and
nothing has branched. And the models
(`app/models/`) and the migrated database agree, by Alembic's own comparison, which is
what `alembic check` runs: tables, columns, types, nullability, indexes, unique
constraints, foreign keys and named check constraints. So the next
`alembic revision --autogenerate` starts from nothing to undo. Vocabularies are plain
text columns with an explicit named check, so the comparison has no enum to misread
(the false positive PR #7 found came from non-native enum types).
"""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.db import get_engine
from app.models import Base

pytestmark = pytest.mark.anyio


def test_alembic_history_is_revision_001_then_002_then_003_then_004_with_one_head():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    revisions = list(script.walk_revisions())
    assert [(r.revision, r.down_revision) for r in revisions] == [
        ("004", "003"),
        ("003", "002"),
        ("002", "001"),
        ("001", None),
    ]
    assert script.get_heads() == ["004"]


async def test_the_models_and_the_migrated_database_agree():
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine().connect() as conn:
        assert await conn.run_sync(diff) == []
