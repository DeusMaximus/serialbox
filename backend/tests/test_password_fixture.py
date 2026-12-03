"""The password rule against the fixture both suites read (#21; rule 16).

`frontend/src/lib/__fixtures__/passwords.json` holds passwords and the verdict
both sides must give: the service's refusal code, or null for a password it
accepts. This file drives every row through the service (`auth.validate_password`)
and through `POST /auth/setup`; `frontend/src/lib/password.test.ts` drives the
same rows through the setup screen's check. The service is the authority, so a
row records what it does, and changing either side's rule alone turns one suite
red. The rows that tell the two counts apart are the ones outside the Basic
Multilingual Plane: the service counts characters, and the browser's
`minLength` counted UTF-16 units.

Rows come from the fixture, never from the code under test, and the guard below
fails on an empty or one-sided list rather than letting the parametrize skip.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app import error_codes
from app.auth import credentials
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.models import Credential
from app.services import auth
from tests.test_auth_local import ORIGIN, _issue_setup_token

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/lib/__fixtures__/passwords.json"
ROWS = json.loads(FIXTURE.read_text(encoding="utf-8"))["passwords"]
ACCEPTED = [row for row in ROWS if row["code"] is None]
REFUSED = [row for row in ROWS if row["code"] is not None]
PARAMS = {
    error_codes.AUTH_PASSWORD_TOO_SHORT: {"min": 12},
    error_codes.AUTH_PASSWORD_TOO_LONG: {"max": 1024},
}


def _id(row: dict) -> str:
    return row["why"].split(":")[0]


def test_the_fixture_has_rows_of_every_verdict_the_issues_two_among_them():
    assert {row["code"] for row in ROWS} == {None, *PARAMS}
    passwords = [row["password"] for row in ROWS]
    assert "\U0001f600" * 6 in passwords, "six emoji (#21)"
    assert "a" * 1025 in passwords, "1025 characters (#21)"
    assert len(set(passwords)) == len(ROWS), "a password appears twice"
    assert len({_id(row) for row in ROWS}) == len(ROWS), "two rows share a test id"


@pytest.mark.parametrize("row", ACCEPTED, ids=_id)
def test_the_service_accepts_the_password(row):
    auth.validate_password(row["password"])


@pytest.mark.parametrize("row", REFUSED, ids=_id)
def test_the_service_refuses_the_password_with_its_code(row):
    with pytest.raises(InvalidInputError) as refused:
        auth.validate_password(row["password"])
    assert refused.value.code == row["code"], row["why"]
    assert refused.value.params == PARAMS[row["code"]]


@pytest.mark.anyio
@pytest.mark.parametrize("row", ROWS, ids=_id)
async def test_setup_gives_the_same_verdict(anon_client, row):
    """The round trip the setup screen makes, with the password as typed."""
    resp = await anon_client.post(
        "/auth/setup",
        json={
            "login_name": "admin",
            "token": _issue_setup_token(),
            "password": row["password"],
            "reference_currency": "AUD",
        },
        headers=ORIGIN,
    )
    async with get_sessionmaker()() as session:
        stored = (await session.execute(select(Credential.secret_hash))).scalars().all()
    if row["code"] is None:
        assert resp.status_code == 200, resp.text
        # Stored exactly as typed: nothing trimmed or cut on the way in.
        assert len(stored) == 1
        assert credentials.verify_password(stored[0], row["password"])
        return
    assert resp.status_code == 422, resp.text
    # An empty password never reaches the service: the request schema's
    # `min_length` refuses it first, in FastAPI's list shape.
    if row["password"] == "":
        assert resp.json()["code"] == error_codes.REQUEST_VALIDATION
    else:
        assert resp.json()["code"] == row["code"], row["why"]
    assert stored == []
