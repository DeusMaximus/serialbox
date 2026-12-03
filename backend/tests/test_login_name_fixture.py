"""The sign-in name rule against the fixture both suites read (#10; rule 16).

`frontend/src/lib/__fixtures__/login-names.json` holds sign-in names and the
verdict both sides must give: the stored form, or null for a refusal. This file
drives every row through the service (`tenancy.canonical_login_name`) and through
`POST /auth/setup`; `frontend/src/lib/loginName.test.ts` drives the same rows
through the setup screen's check. The service is the authority, so a row records
what it does, and changing either side's rule alone turns one suite red.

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
from app.models import PrincipalRecord
from app.services import tenancy
from tests.test_auth_local import ORIGIN, PASSWORD, _issue_setup_token

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/lib/__fixtures__/login-names.json"
ROWS = json.loads(FIXTURE.read_text(encoding="utf-8"))["names"]
VALID = [row for row in ROWS if row["canonical"] is not None]
REFUSED = [row for row in ROWS if row["canonical"] is None]


def _id(row: dict) -> str:
    return json.dumps(row["name"])


def test_the_fixture_has_rows_of_both_verdicts_the_defaults_among_them():
    assert VALID and REFUSED
    names = {row["name"] for row in ROWS}
    assert {"", "admin", "e2e-admin", "_admin", ".admin", "-admin"} <= names
    assert len(names) == len(ROWS), "a name appears twice"


@pytest.mark.parametrize("row", VALID, ids=_id)
def test_the_service_stores_the_canonical_form(row):
    assert tenancy.canonical_login_name(row["name"]) == row["canonical"], row["why"]
    # The browser submits the canonical form (AuthGate's setup screen), so it
    # must come back unchanged.
    assert tenancy.canonical_login_name(row["canonical"]) == row["canonical"]


@pytest.mark.parametrize("row", REFUSED, ids=_id)
def test_the_service_refuses_the_name_and_names_the_field(row):
    with pytest.raises(InvalidInputError) as refused:
        tenancy.canonical_login_name(row["name"])
    assert refused.value.code == error_codes.AUTH_LOGIN_NAME_INVALID, row["why"]
    assert refused.value.params == {"field": "login_name"}


@pytest.mark.anyio
@pytest.mark.parametrize("row", ROWS, ids=_id)
async def test_setup_gives_the_same_verdict(anon_client, row):
    """The round trip the setup screen makes, with the name as typed."""
    resp = await anon_client.post(
        "/auth/setup",
        json={
            "login_name": row["name"],
            "token": _issue_setup_token(),
            "password": PASSWORD,
            "reference_currency": "AUD",
        },
        headers=ORIGIN,
    )
    async with get_sessionmaker()() as session:
        stored = (await session.execute(select(PrincipalRecord.login_name))).scalars().all()
    if row["canonical"] is not None:
        assert resp.status_code == 200, resp.text
        assert stored == [row["canonical"]]
        return
    assert resp.status_code == 422, resp.text
    # An empty name never reaches the service: the request schema's `min_length`
    # refuses it first, in FastAPI's list shape.
    if row["name"] == "":
        assert resp.json()["code"] == error_codes.REQUEST_VALIDATION
    else:
        assert resp.json()["code"] == error_codes.AUTH_LOGIN_NAME_INVALID, row["why"]
    assert stored == []
