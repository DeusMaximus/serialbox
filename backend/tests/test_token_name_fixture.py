"""The access-token name rule against the fixture both suites read (#21; rule 16).

`frontend/src/lib/__fixtures__/token-names.json` holds token names and the
verdict both sides must give: the name the service stores, or the code it
refuses the name with. This file drives every row through the service
(`tokens.validate_name`) and through `POST /auth/tokens`;
`frontend/src/lib/tokenName.test.ts` drives the same rows through the
access-token form's check, which submits the stored form. The service is the
authority, so a row records what it does, and changing either side's rule alone
turns one suite red.

Rows come from the fixture, never from the code under test, and the guard below
fails on an empty or one-sided list rather than letting the parametrize skip.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app import error_codes
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.models import PersonalAccessToken
from app.services import tokens

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/lib/__fixtures__/token-names.json"
ROWS = json.loads(FIXTURE.read_text(encoding="utf-8"))["names"]
STORED = [row for row in ROWS if row["stored"] is not None]
REFUSED = [row for row in ROWS if row["stored"] is None]


def _id(row: dict) -> str:
    return row["why"].split(":")[0]


def test_the_fixture_has_rows_of_every_verdict_and_pasted_names_at_the_limit():
    assert {row["code"] for row in ROWS} == {
        None,
        error_codes.NAME_BLANK,
        error_codes.VALUE_OUT_OF_RANGE,
    }
    assert all((row["stored"] is None) != (row["code"] is None) for row in ROWS)
    # A name stored at the limit that arrives longer because of whitespace
    # around it: the value a `maxLength` used to cut before the trim.
    assert any(
        len(row["stored"]) == 100 and len(row["name"]) > 100 and row["name"][0].isspace()
        for row in STORED
    )
    names = [row["name"] for row in ROWS]
    assert len(set(names)) == len(ROWS), "a name appears twice"
    assert len({_id(row) for row in ROWS}) == len(ROWS), "two rows share a test id"


@pytest.mark.parametrize("row", STORED, ids=_id)
def test_the_service_stores_the_name_the_browser_submits(row):
    assert tokens.validate_name(row["name"]) == row["stored"], row["why"]
    # The form submits the stored form, so it must come back unchanged.
    assert tokens.validate_name(row["stored"]) == row["stored"]


@pytest.mark.parametrize("row", REFUSED, ids=_id)
def test_the_service_refuses_the_name_with_its_code(row):
    with pytest.raises(InvalidInputError) as refused:
        tokens.validate_name(row["name"])
    assert refused.value.code == row["code"], row["why"]


@pytest.mark.anyio
@pytest.mark.parametrize("row", ROWS, ids=_id)
async def test_minting_gives_the_same_verdict(client, admin, row):
    """The round trip the access-token form makes, with the name as typed."""
    resp = await client.post("/auth/tokens", json={"name": row["name"], "scopes": ["read"]})
    async with get_sessionmaker()() as session:
        stored = (await session.execute(select(PersonalAccessToken.name))).scalars().all()
    if row["stored"] is not None:
        assert resp.status_code == 201, resp.text
        assert resp.json()["name"] == row["stored"]
        assert stored == [row["stored"]]
        return
    assert resp.status_code == 422, resp.text
    # An empty name never reaches the service: the request schema's
    # `min_length` refuses it first, in FastAPI's list shape.
    if row["name"] == "":
        assert resp.json()["code"] == error_codes.REQUEST_VALIDATION
    else:
        assert resp.json()["code"] == row["code"], row["why"]
    assert stored == []
