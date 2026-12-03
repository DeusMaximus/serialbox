"""The reference currency's rule against the fixture both suites read (#58; rule 16).

`frontend/src/lib/__fixtures__/reference-currencies.json` holds codes as someone
might submit them at a first claim and the verdict both sides must give: the stored
form, or null for a refusal. This file drives every row through the service
(`tenant_settings.canonical_reference_currency`) and through `POST /auth/setup`;
`frontend/src/lib/referenceCurrency.test.ts` drives the same rows through the setup
screen's check. The service is the authority, so a row records what it does, and
changing either side's rule alone turns one suite red.

Rows come from the fixture, never from the code under test, and the guard below
fails on an empty or one-sided list rather than letting the parametrize skip.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app import error_codes
from app.db import get_sessionmaker
from app.exceptions import InvalidInputError
from app.models import AuditLog, PrincipalRecord
from app.services import tenant_settings
from tests.test_auth_local import ORIGIN, PASSWORD, _issue_setup_token

FIXTURE = (
    Path(__file__).resolve().parents[2] / "frontend/src/lib/__fixtures__/reference-currencies.json"
)
ROWS = json.loads(FIXTURE.read_text(encoding="utf-8"))["currencies"]
VALID = [row for row in ROWS if row["canonical"] is not None]
REFUSED = [row for row in ROWS if row["canonical"] is None]


#: The two refusals, as literals: what the service says whatever was submitted.
SENTENCES = {
    "Choose a reference currency: the first administrator sets it.",
    "A reference currency is a three-letter ISO 4217 code, such as EUR.",
}


def _id(row: dict) -> str:
    return json.dumps(row["code"])


def _blank(code: str) -> bool:
    return not code.strip()


def test_the_fixture_has_rows_of_both_verdicts_the_blank_and_the_recased_among_them():
    assert VALID and REFUSED
    codes = {row["code"] for row in ROWS}
    assert {"", "   ", "EUR", "eur", " usd ", "EURO", "EU", "XXX", "ısk", "﻿EUR"} <= codes
    assert len(codes) == len(ROWS), "a code appears twice"
    # A row the service changes on the way in, and one it stores as submitted.
    assert any(row["canonical"] != row["code"] for row in VALID)
    assert any(row["canonical"] == row["code"] for row in VALID)
    # Both refusals: nothing chosen, and not a code.
    assert any(_blank(row["code"]) for row in REFUSED)
    assert any(not _blank(row["code"]) for row in REFUSED)


@pytest.mark.parametrize("row", VALID, ids=_id)
def test_the_service_stores_the_canonical_form(row):
    assert tenant_settings.canonical_reference_currency(row["code"]) == row["canonical"], row["why"]
    # The browser submits the canonical form, so it must come back unchanged, and
    # it is a code the column's own check accepts.
    assert tenant_settings.canonical_reference_currency(row["canonical"]) == row["canonical"]
    assert len(row["canonical"]) == 3
    assert row["canonical"].isascii() and row["canonical"].isupper()


@pytest.mark.parametrize("row", REFUSED, ids=_id)
def test_the_service_refuses_the_code_and_names_the_field(row):
    with pytest.raises(InvalidInputError) as refused:
        tenant_settings.canonical_reference_currency(row["code"])
    expected = (
        error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED
        if _blank(row["code"])
        else error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID
    )
    assert refused.value.code == expected, row["why"]
    assert refused.value.params == {"field": "reference_currency"}
    # The rule in the server's own words, the same for every code it refuses: a
    # fixed sentence cannot carry the submitted one (rule 20).
    assert str(refused.value) in SENTENCES


def test_a_missing_code_is_refused_as_a_blank_one():
    with pytest.raises(InvalidInputError) as refused:
        tenant_settings.canonical_reference_currency(None)
    assert refused.value.code == error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED
    assert refused.value.params == {"field": "reference_currency"}


@pytest.mark.anyio
@pytest.mark.parametrize("row", ROWS, ids=_id)
async def test_setup_gives_the_same_verdict(anon_client, row):
    """The round trip the setup screen makes, with the code as submitted."""
    resp = await anon_client.post(
        "/auth/setup",
        json={
            "login_name": "admin",
            "token": _issue_setup_token(),
            "password": PASSWORD,
            "reference_currency": row["code"],
        },
        headers=ORIGIN,
    )
    async with get_sessionmaker()() as session:
        stored = (
            await session.execute(text("SELECT reference_currency FROM tenant_settings"))
        ).scalars()
        stored = list(stored)
        principals = (await session.execute(select(PrincipalRecord.id))).scalars().all()
        every = (await session.execute(select(AuditLog.entity_type))).scalars().all()
        audited = [entity for entity in every if entity == "tenant_settings"]
    if row["canonical"] is not None:
        assert resp.status_code == 200, resp.text
        assert stored == [row["canonical"]]
        assert len(principals) == len(audited) == 1
        return
    assert resp.status_code == 422, resp.text
    # The service speaks for every row, the empty one included: the request schema
    # holds no presence rule of its own, so one predicate gives one verdict.
    expected = (
        error_codes.SETTINGS_REFERENCE_CURRENCY_REQUIRED
        if _blank(row["code"])
        else error_codes.SETTINGS_REFERENCE_CURRENCY_INVALID
    )
    assert resp.json()["code"] == expected, row["why"]
    assert resp.json()["params"] == {"field": "reference_currency"}
    # A refused claim leaves the instance as it was: nobody's currency, nobody at all.
    assert stored == [None]
    assert principals == [] and every == []
