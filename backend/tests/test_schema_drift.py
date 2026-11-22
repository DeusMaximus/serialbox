"""Revision 001 is the only revision, and the models say what it says (#4).

`alembic history` shows exactly one revision, `001`, with nothing before it: the
starter template's provisional revision is gone, not kept. And the models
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


def test_alembic_history_is_exactly_revision_001():
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    revisions = list(script.walk_revisions())
    assert [r.revision for r in revisions] == ["001"]
    assert revisions[0].down_revision is None
    assert script.get_heads() == ["001"]


async def test_the_models_and_the_migrated_database_agree():
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine().connect() as conn:
        assert await conn.run_sync(diff) == []
