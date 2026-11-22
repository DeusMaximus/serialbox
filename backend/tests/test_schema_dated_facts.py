"""Every dated fact's three shapes, against the database (#4; rules 5 and 6).

`docs/schema.md` → *Dated facts*: a fact is a date, the latest it can have been, and a
precision. `ck_<table>_<fact>_date_shape` allows exactly three shapes: unknown (both
dates null), exact (both equal) and approximate (a range, the first before the
second). It names both dates in every branch, so it is "made total": a known precision
with either date missing is refused, not waved through as unknown. For every fact in
Appendix B → *Dated fact columns* (the literal list), each shape is accepted and each
broken one is refused by that fact's own check.
"""

from __future__ import annotations

from datetime import date

import pytest

from tests import schema_doc as doc
from tests.db_rows import CHECK, Rows, database, refused

pytestmark = pytest.mark.anyio

D1, D2 = date(2018, 3, 1), date(2018, 3, 31)

#: (label, precision, lower, upper)
ACCEPTED = [
    ("unknown", "unknown", None, None),
    ("exact", "exact", D1, D1),
    ("approximate", "approximate", D1, D2),
]
REFUSED = [
    ("exact-with-no-date", "exact", None, None),
    ("exact-upper-missing", "exact", D1, None),
    ("exact-lower-missing", "exact", None, D1),
    ("exact-ends-differ", "exact", D1, D2),
    ("approximate-upper-missing", "approximate", D1, None),
    ("approximate-lower-missing", "approximate", None, D2),
    ("approximate-ends-equal", "approximate", D1, D1),
    ("approximate-reversed", "approximate", D2, D1),
    ("unknown-with-a-date", "unknown", D1, None),
    ("unknown-with-a-range", "unknown", D1, D2),
]

FACTS = doc.dated_facts()


def _beside(fact: doc.DatedFact, precision: str) -> dict:
    """The one other column a known date needs on its row: a coverage end says where it
    comes from, and only a resolved case has a resolution date."""
    if precision == "unknown":
        return {}
    if (fact.table, fact.precision) == ("coverages", "ends_precision"):
        return {"end_basis": "recorded"}
    if (fact.table, fact.precision) == ("cases", "resolved_precision"):
        return {"status": "resolved"}
    return {}


async def test_appendix_b_lists_eleven_dated_facts():
    assert len(FACTS) == 11


@pytest.mark.parametrize("fact", FACTS, ids=lambda f: f"{f.table}.{f.base}")
@pytest.mark.parametrize(
    ("label", "precision", "lower", "upper"), ACCEPTED, ids=[c[0] for c in ACCEPTED]
)
async def test_each_shape_is_accepted(fact, label, precision, lower, upper):
    async with database() as conn:
        rows = await Rows.default(conn)
        row = await rows.add(
            fact.table,
            **{fact.precision: precision, fact.lower: lower, fact.upper: upper},
            **_beside(fact, precision),
        )
        assert row[fact.precision] == precision


@pytest.mark.parametrize("fact", FACTS, ids=lambda f: f"{f.table}.{f.base}")
@pytest.mark.parametrize(
    ("label", "precision", "lower", "upper"), REFUSED, ids=[c[0] for c in REFUSED]
)
async def test_each_broken_shape_is_refused_by_the_facts_own_check(
    fact, label, precision, lower, upper
):
    async with database() as conn:
        rows = await Rows.default(conn)
        values = await rows.values(
            fact.table,
            **{fact.precision: precision, fact.lower: lower, fact.upper: upper},
            **_beside(fact, precision),
        )
        error = await refused(conn, *rows.sql(fact.table, values))
        assert (error.sqlstate, error.constraint_name) == (CHECK, fact.check)


@pytest.mark.parametrize("fact", FACTS, ids=lambda f: f"{f.table}.{f.base}")
async def test_a_new_row_records_nothing_as_unknown(fact):
    """Rule 6: nothing recorded is unknown, never a date someone has to have chosen."""
    async with database() as conn:
        rows = await Rows.default(conn)
        row = await rows.add(fact.table)
        stored = (
            await conn.exec_driver_sql(
                f"SELECT {fact.precision}, {fact.lower}, {fact.upper} FROM {fact.table} "
                f"WHERE id = $1",
                (row["id"],),
            )
        ).one()
        assert tuple(stored) == ("unknown", None, None)
