"""Receipt writes, persisted costs, and corrections (#261)."""

import asyncio
import re
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.auth import Scope, administrator
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import session_scope
from app.main import app
from app.models import (
    Acquisition,
    AcquisitionLine,
    AcquisitionLineItem,
    AssetTag,
    AuditLog,
    Correction,
    Event,
    Item,
    Ownership,
    Role,
    Section,
)
from app.services.write_gate import acquire_write_gate
from tests.conftest import claim_principal, mint_bearer, second_tenant
from tests.test_records import (
    SECRET,
    _create,
    _get,
    _image,
    _patch,
    _post,
    _refused,
    _rows,
)
from tests.test_records import (
    writer as writer,
)

pytestmark = pytest.mark.anyio
PATH = "/acquisitions"
DEVICE = dict(form="device", stage="ordered")
NEW = dict(new_item=DEVICE)


def receipt(*lines, **fields):
    return dict(kind="purchase", currency="USD", lines=list(lines), **fields)


def bundle(*allocations, amount="10", **fields):
    return dict(
        kind="item", amount=amount, shares=[dict(**NEW, allocated=a) for a in allocations], **fields
    )


def change(line, **fields):
    return dict(id=line["id"], **fields)


async def cost(client, share):
    return (await _get(client, "/items/" + share["item_id"]))["cost"]


async def receipt_updates():
    return [
        a for a in await _rows(AuditLog, action="update") if a.entity_type.startswith("acquisition")
    ]


async def test_receipt_and_operation(writer):
    seller = await _create(writer, "parties", "Example seller")
    market = await _create(writer, "parties", "Example market")
    body = receipt(
        bundle("4", None, snapshot=dict(currency="AUD", amount="13.01")),
        dict(kind="coverage"),
        dict(kind="untracked", amount="3"),
        dict(kind="discount", amount="1"),
        dict(kind="shipping", amount="2.50"),
        seller_party_id=seller["id"],
        marketplace_party_id=market["id"],
        seller_type="private",
        condition="used",
        acquired_on="2022-01-01",
        acquired_on_latest="2022-01-31",
        order_reference="Example",
        notes="Receipt",
    )
    result = await _post(writer, "acquisitions", **body)
    assert await _get(writer, PATH + "/" + result["id"]) == result
    assert (await _get(writer, PATH + "?limit=1"))["items"] == [
        {k: v for k, v in result.items() if k != "lines"}
    ]
    assert result["acquired_precision"] == "approximate"
    assert all(result[k] == v for k, v in body.items() if k != "lines")
    lines = result["lines"]
    assert [line["position"] for line in lines] == [1, 2, 3, 4, 5]
    assert [line["amount_minor"] for line in lines] == [1000, None, 300, 100, 250]
    assert [line["kind"] for line in lines] == [
        "item",
        "coverage",
        "untracked",
        "discount",
        "shipping",
    ]
    assert lines[0]["unallocated_minor"] == 600
    events = sorted(await _rows(Event), key=lambda e: e.seq)
    assert [e.seq for e in events] == list(range(6))
    assert all(e.occurred_at is None for e in events)
    audits = [a for a in await _rows(AuditLog) if a.entity_type != "parties"]
    assert (
        {a.operation_id for a in audits}
        == {e.operation_id for e in events}
        == {events[0].operation_id}
    )
    assert len(audits) == 8 + 2 * 8
    for a in audits:
        assert a.source == "ui" and a.credential_kind == "session"
        if a.entity_type.startswith("acquisition"):
            assert a.before is None
            assert a.after == {**await _image(a.entity_type, str(a.entity_id)), "currency": "USD"}


async def test_unknown_costs(writer):
    loose = await _post(writer, "items", **DEVICE)
    assert loose["cost"]["reason"] == "no_acquisition" and loose["cost"]["amount_minor"] is None
    assembly = await _post(writer, "items", form="assembly", stage="building")
    assert assembly["cost"]["reason"] == "assembly"
    result = await _post(
        writer,
        "acquisitions",
        **receipt(
            bundle("0", None, "1.23"),
            bundle(None, amount=None),
            dict(kind="item", amount="7", shares=[dict(item_id=loose["asset_tag"])]),
        ),
    )
    mixed, unknown, single = result["lines"]
    assert unknown["amount"] is unknown["amount_minor"] is unknown["unallocated_minor"] is None
    assert unknown["shares"][0]["allocated_minor"] is None
    # Shares have no position. Identify the three items by their allocated tags.
    by_item = {s["item_id"]: s for s in mixed["shares"]}
    mixed["shares"] = [by_item[(await _get(writer, f"/items/{i:05}"))["id"]] for i in (3, 4, 5)]
    assert mixed["shares"][1]["allocated"] is mixed["shares"][1]["allocated_minor"] is None
    for share, amount, reason in zip(
        mixed["shares"] + unknown["shares"] + single["shares"],
        [0, None, 123, None, 700],
        [None, "unknown_share", None, "unknown_line", None],
        strict=True,
    ):
        view = await cost(writer, share)
        assert (view["amount_minor"], view["reason"]) == (amount, reason)
        assert view["acquisition_id"] == result["id"] and view["currency"] == "USD"
    assert (await _patch(writer, "/items/" + loose["id"], notes="kept"))["cost"]["amount"] == "7.00"


@pytest.mark.parametrize(
    "code,amount,minor",
    [
        ("JPY", "123", 123),
        ("AUD", "123.40", 12340),
        ("BHD", "123.004", 123004),
        ("CLF", "1.0001", 10001),
        ("USD", "92233720368547758.07", 2**63 - 1),
    ],
)
async def test_money_roundtrip(writer, code, amount, minor):
    body = receipt(dict(kind="item", amount=amount, shares=[NEW]))
    body["currency"] = code
    result = await _post(writer, "acquisitions", **body)
    line = (await _get(writer, PATH + "/" + result["id"]))["lines"][0]
    assert (line["amount_minor"], line["amount"]) == (minor, amount)
    [share] = line["shares"]
    assert (share["allocated_minor"], share["allocated"]) == (minor, amount)
    view = await cost(writer, share)
    assert (view["amount_minor"], view["currency"], view["amount"]) == (minor, code, amount)
    assert (await _rows(AcquisitionLineItem))[0].allocated_minor == minor


async def test_no_floating_point():
    root = Path(__file__).parents[1] / "app"
    for path in (
        "services/acquisitions.py",
        "services/costs.py",
        "services/money.py",
        "schemas/acquisitions.py",
        "schemas/items.py",
        "schemas/money.py",
    ):
        assert not re.search(r"\bfloat\b|\b[0-9]+\.[0-9]+\b", (root / path).read_text()), path


@pytest.mark.parametrize(
    "code,value,field",
    [
        ("JPY", "1.0", "amount"),
        ("AUD", "1.230", "amount"),
        ("BHD", "0.0001", "amount"),
        ("ZZZ", "1", "currency"),
        ("XXX", "1", "currency"),
        ("UſD", "1", "currency"),
        ("USD", "-1", "amount"),
        ("USD", "1e2", "amount"),
        ("USD", "", "amount"),
        ("USD", "   ", "amount"),
        ("USD", "９", "amount"),
        ("USD", "1.", "amount"),
        ("USD", "92233720368547758.08", "amount"),
        ("USD", "1" * 5000, "amount"),
    ],
)
async def test_invalid_money(writer, code, value, field):
    body = receipt(dict(kind="shipping", amount=value))
    body["currency"] = code
    _refused(await writer.post(PATH, json=body), 422, field)
    assert not await _rows(Acquisition)


async def test_share_limits(writer):
    for line in [bundle("6", "4.01"), bundle("0", None, amount=None)]:
        _refused(await writer.post(PATH, json=receipt(line)), 422, "allocated", "S8")
    assert not await _rows(Acquisition)
    result = await _post(writer, "acquisitions", **receipt(bundle("6", "4")))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    for fields in (
        dict(amount="9.99"),
        dict(amount=None),
        dict(shares=[change(line["shares"][0], allocated="6.01")]),
    ):
        _refused(
            await writer.patch(path, json=dict(reason="price", lines=[change(line, **fields)])),
            422,
            "allocated",
            "S8",
        )
    assert await _get(writer, path) == result
    assert not await _rows(Correction)


async def test_corrections(writer):
    result = await _post(
        writer,
        "acquisitions",
        **receipt(bundle("6", "4", snapshot=dict(currency="AUD", amount="12")), condition="used"),
    )
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    share = next(s for s in line["shares"] if s["allocated_minor"] == 600)
    edits = dict(
        condition="refurbished",
        lines=[change(line, amount="8", shares=[change(share, allocated="3")])],
    )
    for reason in [None, "", "  "]:
        _refused(await writer.patch(path, json=dict(**edits, reason=reason)), 422, "reason")
        assert await _get(writer, path) == result
    tables = {"acquisitions": result, "acquisition_lines": line, "acquisition_line_items": share}
    before = {t: await _image(t, r["id"]) for t, r in tables.items()}
    updated = await _patch(writer, path, **edits, reason="  misread  ")
    assert updated == await _get(writer, path)
    assert updated["lines"][0]["amount_minor"] == 800 and updated["lines"][0]["snapshot"] is None
    assert (await cost(writer, share))["amount_minor"] == 300
    assert await _patch(writer, path, **edits) == updated
    corrections = await _rows(Correction)
    assert len(corrections) == 3 and {c.entity_type for c in corrections} == tables.keys()
    audits = await _rows(AuditLog, operation_id=corrections[0].operation_id)
    assert len(audits) == 6
    for c in corrections:
        assert c.reason == "misread" and c.kind == "amended"
        assert c.before == dict(before[c.entity_type], currency="USD")
        assert c.after == dict(await _image(c.entity_type, str(c.entity_id)), currency="USD")
        [update] = [a for a in audits if a.entity_id == c.entity_id]
        assert (update.before, update.after) == (c.before, c.after)
        [logged] = [a for a in audits if a.entity_id == c.id]
        assert logged.after == await _image("corrections", str(c.id))
        if c.entity_type == "acquisition_line_items":
            assert str(c.item_id) == share["item_id"]


async def test_snapshot(writer):
    snap = dict(currency="AUD", amount="10.01")
    result = await _post(
        writer, "acquisitions", **receipt(bundle("1", "2", amount="3", snapshot=snap))
    )
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    share = next(s for s in line["shares"] if s["allocated_minor"] == 100)
    assert line["snapshot"] == dict(**snap, amount_minor=1001)
    view = await cost(writer, share)
    assert view["snapshot"] == dict(currency="AUD", amount="3.33", amount_minor=333)
    original = await _image("acquisition_lines", line["id"])
    async with session_scope() as s:
        await s.execute(text("UPDATE tenant_settings SET reference_currency='JPY'"))
        await s.commit()
    assert await _get(writer, path) == result and await cost(writer, share) == view
    assert await _image("acquisition_lines", line["id"]) == original

    async def amend(**fields):
        response = await _patch(writer, path, lines=[change(line, **fields)], reason="price")
        return response["lines"][0]["snapshot"]

    assert await amend(description="change") == line["snapshot"]
    assert await amend(snapshot=None) is None
    assert await amend(snapshot=dict(currency="JPY", amount="500")) == dict(
        currency="JPY", amount="500", amount_minor=500
    )
    assert await amend(amount="4") is None


async def test_snapshot_invariants(writer):
    for amount, code, value, field, rule in [
        ("1", "USD", "1", "snapshot", "S16"),
        ("1", "EUR", "1", "snapshot", "reference"),
        (None, "AUD", "0", "snapshot", "amount"),
        ("0", "AUD", "1", "snapshot", "zero"),
        ("1", "AUD", "1.001", "snapshot", "decimal"),
    ]:
        line = bundle(None, None, amount=amount, snapshot=dict(currency=code, amount=value))
        _refused(await writer.post(PATH, json=receipt(line)), 422, field, rule)
    result = await _post(
        writer,
        "acquisitions",
        **receipt(bundle("0", amount="0", snapshot=dict(currency="AUD", amount="0"))),
    )
    [line] = result["lines"]
    assert (await cost(writer, line["shares"][0]))["snapshot"]["amount_minor"] == 0
    _refused(
        await writer.patch(
            PATH + "/" + result["id"],
            json=dict(
                reason="wrong", lines=[change(line, snapshot=dict(currency="USD", amount="0"))]
            ),
        ),
        422,
        "snapshot",
        "S16",
    )


async def test_currency_correction(writer):
    result = await _post(
        writer,
        "acquisitions",
        **receipt(bundle("2", None, snapshot=dict(currency="AUD", amount="15"))),
    )
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    edit = dict(currency="JPY", reason="wrong currency")
    _refused(await writer.patch(path, json=edit), 422, "amount")
    _refused(
        await writer.patch(path, json=dict(**edit, lines=[change(line, amount="1000")])),
        422,
        "allocated",
    )
    share = next(s for s in line["shares"] if s["allocated_minor"] == 200)
    fixed = await _patch(
        writer,
        path,
        **edit,
        lines=[change(line, amount="1000", shares=[change(share, allocated="200")])],
    )
    assert fixed["currency"] == "JPY" and fixed["lines"][0]["snapshot"] is None
    assert (await cost(writer, share))["amount"] == "200"
    for row in [result, line, share]:
        [created] = await _rows(AuditLog, entity_id=UUID(row["id"]), action="create")
        [c] = await _rows(Correction, entity_id=UUID(row["id"]))
        assert created.after["currency"] == c.before["currency"] == "USD"
        assert c.after["currency"] == "JPY"


async def test_funding(writer):
    assembly = await _post(writer, "items", form="assembly", stage="building")
    for share in [
        dict(item_id=assembly["id"]),
        dict(new_item=dict(form="assembly", stage="building")),
    ]:
        _refused(
            await writer.post(PATH, json=receipt(dict(kind="item", shares=[share]))),
            422,
            "item_id",
            "S10",
        )
    for kind in ["coverage", "shipping", "discount", "untracked"]:
        _refused(
            await writer.post(PATH, json=receipt(dict(kind=kind, amount="1", shares=[NEW]))),
            422,
            "shares",
            "S10",
        )
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    [line] = result["lines"]
    _refused(
        await writer.patch(
            PATH + "/" + result["id"],
            json=dict(reason="oops", lines=[change(line, kind="coverage")]),
        ),
        422,
        "shares",
        "S10",
    )
    assert await _get(writer, PATH + "/" + result["id"]) == result


async def test_rollback_and_duplicates(writer):
    item = await _post(writer, "items", **DEVICE, asset_tag="a" * 32)
    link = dict(item_id="A" * 32)
    body = receipt(dict(kind="item", amount="1", shares=[link]))
    before = await _get(writer, "/asset-tag-settings")
    count = len(await _rows(AuditLog))
    _refused(
        await writer.post(
            PATH,
            json=receipt(
                bundle("10"), body["lines"][0], dict(kind="item", shares=[dict(item_id=item["id"])])
            ),
        ),
        409,
        "item_id",
    )
    assert not await _rows(Acquisition) and not await _rows(AcquisitionLine)
    assert not await _rows(AcquisitionLineItem)
    assert len(await _rows(Item)) == len(await _rows(AssetTag)) == len(await _rows(Ownership)) == 1
    assert len(await _rows(Event)) == 3 and len(await _rows(AuditLog)) == count
    assert await _get(writer, "/asset-tag-settings") == before
    await _post(writer, "acquisitions", **body)
    _refused(await writer.post(PATH, json=body), 409, "item_id")


async def test_scopes(anon_client):
    token, credential = await mint_bearer()
    anon_client.headers["Authorization"] = "Bearer " + token
    body = receipt(bundle("10"))
    result = await _post(anon_client, "acquisitions", **body)
    for row in await _rows(AuditLog):
        assert (row.source, row.credential_kind, row.credential_id) == ("api", "pat", credential.id)
    token, _ = await mint_bearer([Scope.READ])
    anon_client.headers["Authorization"] = "Bearer " + token
    path = PATH + "/" + result["id"]
    assert await _get(anon_client, path) == result
    assert (await anon_client.post(PATH, json=body)).status_code == 403
    assert (await anon_client.patch(path, json={})).status_code == 403


async def test_isolation(writer, admin):
    party = await _create(writer, "parties")
    result = await _post(
        writer, "acquisitions", **receipt(bundle("10"), seller_party_id=party["id"])
    )
    item_id = result["lines"][0]["shares"][0]["item_id"]
    path = PATH + "/" + result["id"]
    setattr(
        app.state, INJECTED_PRINCIPAL_ATTR, replace(admin, role=Role.USER, scopes=frozenset(Scope))
    )
    for target in [path, PATH, "/items/" + item_id]:
        response = await writer.get(target)
        assert response.status_code == 403 and item_id not in response.text
    tenant = await second_tenant()
    pid, _ = await claim_principal(tenant_id=tenant, login_name="other")
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(principal_id=pid, tenant_id=tenant, subject=str(uuid4())),
    )
    _refused(await writer.get(path), 404, "id")
    _refused(await writer.patch(path, json=dict(reason="test", notes="test")), 404, "id")
    assert (await _get(writer, PATH))["items"] == []
    for key in ["seller_party_id", "marketplace_party_id"]:
        _refused(
            await writer.post(PATH, json=receipt(dict(kind="coverage"), **{key: party["id"]})),
            404,
            key,
        )
    _refused(
        await writer.post(PATH, json=receipt(dict(kind="item", shares=[dict(item_id=item_id)]))),
        404,
        "id",
    )


async def test_bad_receipts(writer):
    for kind in ["harvest", "warranty_replacement", SECRET]:
        _refused(await writer.post(PATH, json={**receipt(bundle("10")), "kind": kind}), 422, "kind")
    for kind in ["shipping", "untracked", "discount"]:
        _refused(await writer.post(PATH, json=receipt(dict(kind=kind))), 422, "amount")
    extra = dict(kind="untracked", amount="1")
    _refused(await writer.post(PATH, json=receipt(extra, extra)), 422, "kind")
    for fields in [dict(condition=None), dict(seller_type=SECRET), dict(acquired_on="2023-02-29")]:
        _refused(await writer.post(PATH, json=receipt(extra, **fields)), 422, next(iter(fields)))
    for share in [{}, dict(**NEW, item_id="tag")]:
        _refused(
            await writer.post(PATH, json=receipt(dict(kind="item", shares=[share]))), 422, "item_id"
        )
    for line in [
        dict(kind="item", amount=1.1),
        dict(kind="item", shares=[dict(**NEW, allocated=False)]),
        dict(kind="item", shares=[dict(new_item=dict(**DEVICE, serial=SECRET + "\x00"))]),
        dict(kind="shipping", snapshot=dict(amount=SECRET)),
    ]:
        response = await writer.post(PATH, json=receipt(line))
        assert response.status_code == 422 and response.json()["code"] == "request.validation"
        assert SECRET not in response.text
    assert not await _rows(Acquisition)


async def _race_patches(writer, receipt_row, bodies):
    path = PATH + "/" + receipt_row["id"]
    async with session_scope() as holder:
        await acquire_write_gate(holder)
        pid = await holder.scalar(text("SELECT pg_backend_pid()"))
        tasks = [asyncio.create_task(writer.patch(path, json=body)) for body in bodies]
        try:
            async with asyncio.timeout(10):
                while not any(t.done() for t in tasks):
                    if (
                        await holder.scalar(
                            text(
                                "SELECT count(*) FROM pg_locks WHERE NOT granted "
                                "AND locktype='advisory' AND :pid=ANY(pg_blocking_pids(pid))"
                            ),
                            dict(pid=pid),
                        )
                        == 2
                    ):
                        break
                    await asyncio.sleep(0.01)
                assert not any(t.done() for t in tasks)
                assert await _get(writer, path) == receipt_row
        finally:
            await holder.commit()
            responses = await asyncio.wait_for(asyncio.gather(*tasks), 10)
    return responses


async def test_concurrent_allocations(writer):
    receipt_row = await _post(writer, "acquisitions", **receipt(bundle(None, None)))
    path = PATH + "/" + receipt_row["id"]
    [line] = receipt_row["lines"]
    responses = await _race_patches(
        writer,
        receipt_row,
        [
            dict(reason="share", lines=[change(line, shares=[change(share, allocated="6")])])
            for share in line["shares"]
        ],
    )
    accepted, refused = sorted(responses, key=lambda r: r.status_code)
    assert accepted.status_code == 200 and accepted.json() == await _get(writer, path)
    _refused(refused, 422, "allocated", "S8")
    [entry] = await receipt_updates()
    assert entry.before["allocated_minor"] is None and entry.after["allocated_minor"] == 600
    assert not await _rows(Correction)


async def test_line_changes(writer):
    seller = await _create(writer, "parties")
    body = receipt(
        dict(kind="shipping", amount="1"),
        dict(kind="untracked", amount="2"),
        dict(kind="coverage"),
        seller_party_id=seller["id"],
    )
    result = await _post(writer, "acquisitions", **{**body, "kind": "gift"})
    assert result["condition"] == result["seller_type"] == result["acquired_precision"] == "unknown"
    path = PATH + "/" + result["id"]
    shipping, extra, coverage = result["lines"]
    await _patch(writer, "/parties/" + seller["id"], archived=True)
    for edit, field, status in [
        (dict(kind="harvest"), "kind", 422),
        (dict(kind="warranty_replacement"), "kind", 422),
        (dict(marketplace_party_id=seller["id"]), "marketplace_party_id", 404),
        (dict(lines=[change(shipping, kind="untracked")]), "kind", 422),
        (dict(lines=[change(coverage, kind="shipping")]), "amount", 422),
        (dict(lines=[change(coverage, kind="item")]), "shares", 422),
        (dict(lines=[change(extra), change(extra)]), "lines", 422),
        (dict(lines=[dict(id=str(uuid4()))]), "lines", 404),
        (
            dict(lines=[change(extra, shares=[dict(id=str(uuid4()), allocated=None)])]),
            "shares",
            404,
        ),
    ]:
        _refused(await writer.patch(path, json=dict(reason="wrong", **edit)), status, field)
    assert await _get(writer, path) == result
    corrected = await _patch(
        writer,
        path,
        kind="trade",
        seller_party_id=None,
        acquired_on="2021-01-01",
        reason="receipt",
        lines=[change(shipping, kind="untracked"), change(extra, kind="discount")],
    )
    assert corrected["kind"] == "trade" and corrected["seller_party_id"] is None
    assert corrected["acquired_precision"] == "exact"
    assert [line["kind"] for line in corrected["lines"]] == ["untracked", "discount", "coverage"]
    assert len(await _rows(Correction)) == 3


async def test_reference_required(writer):
    async with session_scope() as s:
        await s.execute(text("UPDATE tenant_settings SET reference_currency=NULL"))
        await s.commit()
    _refused(await writer.post(PATH, json=receipt(bundle("10"))), 422, "reference_currency", "S17")
    assert not await _rows(Acquisition)


async def test_same_currency_snapshot(writer):
    line = dict(kind="shipping", amount="1", snapshot=dict(currency="AUD", amount="2"))
    _refused(
        await writer.post(PATH, json={**receipt(line), "currency": "aud"}), 422, "snapshot", "S16"
    )
    assert not await _rows(Acquisition)


async def test_unknown_share_amendment(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle(None, None)))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    a, b = line["shares"]
    for value, expected in [("0", 0), ("2", 200), (None, None)]:
        await _patch(
            writer, path, reason="split", lines=[change(line, shares=[change(a, allocated=value)])]
        )
        assert (await cost(writer, a))["amount_minor"] == expected
        assert (await cost(writer, b))["reason"] == "unknown_share"
    assert len(await _rows(Correction)) == 2


async def test_edit_single(writer):
    result = await _post(
        writer, "acquisitions", **receipt(dict(kind="item", amount="1", shares=[NEW]))
    )
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    [share] = line["shares"]
    for fields in (dict(amount="2"), dict(shares=[change(share, allocated=None)])):
        _refused(
            await writer.patch(path, json=dict(reason="price", lines=[change(line, **fields)])),
            422,
            "allocated",
            "single",
        )
    await _patch(
        writer,
        path,
        reason="price",
        lines=[change(line, amount="2", shares=[change(share, allocated="2")])],
    )
    assert (await cost(writer, share))["amount_minor"] == 200


async def test_item_cost_mask(writer, monkeypatch):
    from app.services import visibility

    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    [share] = result["lines"][0]["shares"]
    path = "/items/" + share["item_id"]
    monkeypatch.setattr(visibility, "can_read_costs", lambda principal: False)
    assert "cost" not in await _get(writer, path)
    assert "cost" not in await _patch(writer, path, notes="Updated")


async def test_receipt_range_patch(writer):
    first, last = "2022-01-01", "2022-01-31"
    result = await _post(
        writer,
        "acquisitions",
        **receipt(
            dict(kind="coverage"), acquired_on=first, acquired_on_latest=last, notes="Original"
        ),
    )
    path = PATH + "/" + result["id"]
    repeated = await _patch(writer, path, acquired_on=first, notes="Corrected", reason="Notes")
    stored = await _get(writer, path)
    assert stored == repeated
    assert (stored["acquired_on_latest"], stored["acquired_precision"]) == (last, "approximate")
    [correction] = await _rows(Correction)
    assert correction.before["acquired_on_latest"] == correction.after["acquired_on_latest"] == last
    assert await _patch(writer, path, acquired_on=first) == repeated
    moved = await _patch(writer, path, acquired_on="2022-01-07", reason="Narrow range")
    assert moved["acquired_on_latest"] == last and moved["acquired_precision"] == "approximate"
    for day in (None, "2022-02-01"):
        _refused(
            await writer.patch(path, json=dict(acquired_on=day, reason="Range")),
            422,
            "acquired_on_latest",
        )
        assert await _get(writer, path) == moved
    exact = await _patch(writer, path, acquired_on=first, acquired_on_latest=first, reason="Exact")
    assert exact["acquired_precision"] == "exact"
    shifted = await _patch(writer, path, acquired_on=last, reason="Move day")
    assert shifted["acquired_on"] == shifted["acquired_on_latest"] == last
    await _patch(writer, path, acquired_on=first, acquired_on_latest=last, reason="Range")
    cleared = await _patch(
        writer, path, acquired_on=None, acquired_on_latest=None, reason="Unknown"
    )
    assert cleared["acquired_on"] is cleared["acquired_on_latest"] is None
    assert cleared["acquired_precision"] == "unknown"
    assert len(await _rows(Correction)) == 6


async def test_receipt_range_order(writer):
    first = "2022-01-01"
    # Force id order to disagree with latest-date order across a page boundary.
    ids = sorted(
        [
            (
                await _post(
                    writer, "acquisitions", **receipt(dict(kind="coverage"), acquired_on=first)
                )
            )["id"]
            for _ in range(2)
        ]
    )
    await _patch(
        writer,
        PATH + "/" + ids[1],
        acquired_on=first,
        acquired_on_latest="2022-01-31",
        reason="Range",
    )
    await _post(writer, "acquisitions", **receipt(dict(kind="coverage")))
    page = await _get(writer, PATH + "?limit=1")
    assert page["items"][0]["id"] == ids[1] and page["has_more"]
    rest = await _get(writer, PATH + "?offset=1")
    assert [r["acquired_on_latest"] for r in rest["items"]] == [first, None]


@pytest.mark.parametrize(
    "code,amount,ref,converted", [("JPY", "500", "AUD", "5.25"), ("AUD", "5.25", "JPY", "500")]
)
async def test_snapshot_rendering(writer, code, amount, ref, converted):
    async with session_scope() as s:
        await s.execute(text("UPDATE tenant_settings SET reference_currency=:ref"), {"ref": ref})
        await s.commit()
    snapshot = dict(currency=ref, amount=converted)
    body = receipt(bundle(amount, amount=amount, snapshot=snapshot))
    body["currency"] = code
    created = await _post(writer, "acquisitions", **body)
    async with session_scope() as s:
        await s.execute(text("UPDATE tenant_settings SET reference_currency='BHD'"))
        await s.commit()
    stored = await _get(writer, PATH + "/" + created["id"])
    [line] = stored["lines"]
    [share] = line["shares"]
    view = await cost(writer, share)
    assert stored["currency"] == view["currency"] == code
    assert line["amount"] == share["allocated"] == view["amount"] == amount
    for rendered in (line["snapshot"], view["snapshot"]):
        assert (rendered["currency"], rendered["amount"]) == (ref, converted)


@pytest.mark.parametrize("field", ["notes", "share"])
async def test_first_entry(writer, field):
    result = await _post(writer, "acquisitions", **receipt(bundle(None, None)))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    share = line["shares"][0]
    if field == "notes":
        edit = dict(notes="Example")
        target, column, expected = result, "notes", "Example"
    else:
        edit = dict(lines=[change(line, shares=[change(share, allocated="0")])])
        target, column, expected = share, "allocated_minor", 0
    updated = await _patch(writer, path, **edit)
    assert updated == await _get(writer, path)
    [audit] = await _rows(AuditLog, entity_id=UUID(target["id"]), action="update")
    assert audit.before[column] is None and audit.after[column] == expected
    assert not await _rows(Correction)


async def test_first_entries_across_receipt(writer):
    seller = await _create(writer, "parties", "Example seller")
    market = await _create(writer, "parties", "Example market")
    result = await _post(
        writer, "acquisitions", **receipt(bundle(None, amount=None), dict(kind="coverage"))
    )
    path = PATH + "/" + result["id"]
    line, coverage = result["lines"]
    [share] = line["shares"]
    rows = [result, line, coverage, share]
    before = {}
    for row in rows:
        [created] = await _rows(AuditLog, entity_id=UUID(row["id"]), action="create")
        before[row["id"]] = created.after
    edit = dict(
        seller_party_id=seller["id"],
        marketplace_party_id=market["id"],
        seller_type="private",
        condition="used",
        acquired_on="2022-01-01",
        acquired_on_latest="2022-01-31",
        order_reference="Example",
        notes="unknown",
        lines=[
            change(
                line, description="Example line", amount="3", shares=[change(share, allocated="3")]
            ),
            change(coverage, amount="0"),
        ],
    )
    filled = await _patch(writer, path, **edit)
    assert filled == await _get(writer, path)
    assert all(filled[k] == v for k, v in edit.items() if k != "lines")
    assert filled["acquired_precision"] == "approximate"
    item, cover = filled["lines"]
    assert (item["description"], item["amount"], cover["amount"]) == (
        "Example line",
        "3.00",
        "0.00",
    )
    assert (await cost(writer, share))["amount"] == "3.00"
    assert await _patch(writer, path, **edit) == filled
    audits = await receipt_updates()
    assert len(audits) == 4 and len({a.operation_id for a in audits}) == 1
    assert {str(a.entity_id): a.before for a in audits} == before
    for a in audits:
        assert a.after == dict(await _image(a.entity_type, str(a.entity_id)), currency="USD")
    snapshot = dict(currency="AUD", amount="4.00")
    await _patch(writer, path, lines=[change(line, snapshot=snapshot)], reason="Extra detail")
    assert (await cost(writer, share))["snapshot"] == dict(**snapshot, amount_minor=400)
    assert not await _rows(Correction)
    # A literal note saying "unknown" is a recorded value, unlike the vocabulary defaults.
    for amendment in [
        dict(notes=" "),
        dict(seller_type="unknown"),
        dict(condition="new"),
        dict(acquired_on="2022-01-01", acquired_on_latest="2022-01-02"),
        dict(lines=[change(line, snapshot=None)]),
        dict(lines=[change(coverage, amount="1")]),
    ]:
        _refused(await writer.patch(path, json=amendment), 422, "reason")
    assert len(await receipt_updates()) == 5
    assert not await _rows(Correction)


@pytest.mark.parametrize("replacement", ["2", None], ids=["change", "clear"])
async def test_recorded_share(writer, replacement):
    result = await _post(writer, "acquisitions", **receipt(bundle("0", None)))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    known, missing = sorted(line["shares"], key=lambda s: s["allocated"] is None)
    edit = dict(
        notes="Example",
        lines=[
            change(
                line,
                description="Example",
                shares=[change(known, allocated=replacement), change(missing, allocated="1")],
            )
        ],
    )
    _refused(await writer.patch(path, json=edit), 422, "reason")
    assert await _get(writer, path) == result
    assert not await receipt_updates()
    assert not await _rows(Correction)
    updated = await _patch(writer, path, reason="Allocation", **edit)
    assert updated == await _get(writer, path)
    [correction] = await _rows(Correction)
    assert correction.entity_id == UUID(known["id"]) and correction.reason == "Allocation"
    assert correction.before["allocated_minor"] == 0
    assert correction.after["allocated_minor"] == (200 if replacement else None)
    updates = await _rows(AuditLog, action="update", operation_id=correction.operation_id)
    assert {str(a.entity_id) for a in updates} == {r["id"] for r in (result, line, known, missing)}
    [audit] = [a for a in updates if a.entity_id == correction.entity_id]
    assert (audit.before, audit.after) == (correction.before, correction.after)


# Repairs to a recorded receipt (#278).
async def _spending():
    # Inventory spending reads item lines only. M1d builds the totals service.
    async with session_scope() as session:
        return await session.scalar(
            text("SELECT SUM(amount_minor) FROM acquisition_lines WHERE kind='item'")
        )


def _repoint(line, share, target, **fields):
    return [change(line, shares=[change(share, item_id=target, **fields)])]


@pytest.mark.parametrize("allocated", ["4", "0", None])
async def test_repoint_cost(writer, allocated):
    result = await _post(
        writer,
        "acquisitions",
        **receipt(bundle(allocated, "3", snapshot=dict(currency="AUD", amount="15"))),
    )
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    old = next(s for s in line["shares"] if s["allocated"] != "3.00")
    new = await _post(writer, "items", **DEVICE, asset_tag="TARGET")
    original = await cost(writer, old)
    before = await _image("acquisition_line_items", old["id"])
    events = {e.id for e in await _rows(Event)}
    assert await _spending() == 1000
    fixed = await _patch(writer, path, lines=_repoint(line, old, "target"), reason="  wrong tag  ")
    assert fixed == await _get(writer, path)
    moved = dict(old, item_id=new["id"])
    assert fixed["lines"] == [dict(line, shares=[moved if s == old else s for s in line["shares"]])]
    assert (await cost(writer, old))["reason"] == "no_acquisition"
    assert await cost(writer, moved) == original
    assert await _spending() == 1000
    assert await _patch(writer, path, lines=_repoint(line, old, new["id"])) == fixed
    [c] = await _rows(Correction)
    assert (c.kind, c.reason, c.item_id) == ("amended", "wrong tag", UUID(new["id"]))
    assert c.entity_type == "acquisition_line_items" and c.entity_id == UUID(old["id"])
    assert c.before == dict(before, currency="USD")
    assert c.after == dict(await _image(c.entity_type, old["id"]), currency="USD")
    [update] = await receipt_updates()
    assert (update.operation_id, update.before, update.after) == (c.operation_id, c.before, c.after)
    [logged] = await _rows(AuditLog, entity_id=c.id)
    assert logged.operation_id == c.operation_id and logged.after == await _image(
        "corrections", str(c.id)
    )
    assert {e.id for e in await _rows(Event)} == events


async def test_repoint_reason(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle(None, None)))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    target = await _post(writer, "items", **DEVICE)
    lines = _repoint(line, line["shares"][0], target["id"])
    for fields in [{}, dict(reason=None), dict(reason=""), dict(reason="  ")]:
        _refused(
            await writer.patch(path, json=dict(lines=lines, **fields)), 422, "reason", "required"
        )
    assert await _get(writer, path) == result
    assert not await receipt_updates() and not await _rows(Correction)


async def test_repoint_funding(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle("1", "2")))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    first, second = line["shares"]
    other = await _post(writer, "acquisitions", **receipt(bundle("10")))
    free = await _post(writer, "items", **DEVICE, asset_tag="Free")
    assembly = await _post(writer, "items", form="assembly", stage="building")
    for target, status, rule in [
        (second["item_id"], 409, "only once"),
        (other["lines"][0]["shares"][0]["item_id"], 409, "only once"),
        (assembly["id"], 422, "S10"),
        (None, 422, "item_id"),
        ("", 404, "available"),
        ("  ", 404, "available"),
        (SECRET, 404, "available"),
    ]:
        body = dict(reason="tag", lines=_repoint(line, first, target))
        _refused(await writer.patch(path, json=body), status, "item_id", rule)
    both = [change(first, item_id=free["id"]), change(second, item_id="FREE")]
    body = dict(reason="tag", lines=[change(line, shares=both)])
    _refused(await writer.patch(path, json=body), 409, "item_id", "only once")
    assert await _get(writer, path) == result
    assert not await _rows(Correction)


async def test_repoint_other_tenant(writer):
    foreign = await _post(writer, "items", **DEVICE)
    tenant = await second_tenant()
    pid, _ = await claim_principal(tenant_id=tenant, login_name="other")
    async with session_scope() as session:
        session.add(
            Section(
                tenant_id=tenant,
                key="devices",
                name="Devices",
                system_features=True,
                default_primary_assignee="person",
            )
        )
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(principal_id=pid, tenant_id=tenant, subject=str(uuid4())),
    )
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    body = dict(reason="tag", lines=_repoint(line, line["shares"][0], foreign["id"]))
    _refused(await writer.patch(path, json=body), 404, "item_id", "available")
    assert await _get(writer, path) == result
    assert not await _rows(Correction)


async def test_concurrent_repoints(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    [line] = result["lines"]
    [old] = line["shares"]
    targets = [(await _post(writer, "items", **DEVICE))["id"] for _ in range(2)]
    responses = await _race_patches(
        writer,
        result,
        [dict(reason="tag", lines=_repoint(line, old, target)) for target in targets],
    )
    for reply, target in zip(responses, targets, strict=True):
        assert reply.status_code == 200, reply.text
        assert reply.json()["lines"][0]["shares"] == [dict(old, item_id=target)]
    stored = await _get(writer, PATH + "/" + result["id"])
    [final] = stored["lines"][0]["shares"]
    assert final["item_id"] in targets
    [row] = await _rows(AcquisitionLineItem)
    assert row.id == UUID(old["id"]) and str(row.item_id) == final["item_id"]
    first, last = sorted(
        await _rows(Correction), key=lambda c: c.before["item_id"] != old["item_id"]
    )
    assert first.before["item_id"] == old["item_id"] and first.after == last.before
    assert last.after["item_id"] == final["item_id"]
    assert {first.after["item_id"], last.after["item_id"]} == set(targets)


async def test_append_lines(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    path = PATH + "/" + result["id"]
    item = await _post(writer, "items", **DEVICE)
    assert await _spending() == 1000
    added = await _patch(
        writer,
        path,
        add_lines=[
            dict(kind="shipping", amount="2"),
            dict(kind="item", amount="7", shares=[dict(item_id=item["id"])]),
            bundle("2", None, amount="3"),
        ],
    )
    assert added == await _get(writer, path)
    old, shipping, single, mixed = added["lines"]
    assert old == result["lines"][0]
    assert [entry["position"] for entry in added["lines"]] == [1, 2, 3, 4]
    assert shipping["amount_minor"] == 200 and not shipping["shares"]
    assert (await cost(writer, single["shares"][0]))["amount_minor"] == 700
    assert mixed["unallocated_minor"] == 100
    assert await _spending() == 2000
    assert not await _rows(Correction) and not await receipt_updates()
    entries = [shipping, single, mixed, *single["shares"], *mixed["shares"]]
    writes = [a for a in await _rows(AuditLog) if str(a.entity_id) in {r["id"] for r in entries}]
    assert len(writes) == 6 and len({a.operation_id for a in writes}) == 1
    for a in writes:
        assert a.action == "create" and a.after == dict(
            await _image(a.entity_type, str(a.entity_id)), currency="USD"
        )
    assert len(await _rows(Event, operation_id=writes[0].operation_id)) == 6


async def test_append_limits(writer):
    result = await _post(writer, "acquisitions", **receipt(dict(kind="untracked", amount="1")))
    path = PATH + "/" + result["id"]
    for line, field, rule in [
        (bundle("6", "4.01"), "allocated", "S8"),
        (bundle("0", None, amount=None), "allocated", "S8"),
        (bundle(None), "allocated", "single"),
        (dict(kind="shipping", amount="1", shares=[NEW]), "shares", "S10"),
        (dict(kind="untracked", amount="1"), "kind", "untracked"),
    ]:
        _refused(await writer.patch(path, json=dict(add_lines=[line])), 422, field, rule)
    assert await _get(writer, path) == result
    assert not await _rows(Item)


async def test_repair_rollback(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    path = PATH + "/" + result["id"]
    [line] = result["lines"]
    target = await _post(writer, "items", **DEVICE)
    tags = await _get(writer, "/asset-tag-settings")
    count = len(await _rows(AuditLog))
    body = dict(
        reason="tag",
        lines=_repoint(line, line["shares"][0], target["id"]),
        add_lines=[bundle("10"), dict(kind="item", shares=[dict(item_id=target["id"])])],
    )
    _refused(await writer.patch(path, json=body), 409, "item_id", "only once")
    assert await _get(writer, path) == result
    assert await _get(writer, "/asset-tag-settings") == tags
    assert len(await _rows(Item)) == 2 and len(await _rows(AuditLog)) == count
    assert not await _rows(Correction)


async def test_repair_currency(writer):
    result = await _post(writer, "acquisitions", **receipt(bundle("10")))
    [line] = result["lines"]
    [share] = line["shares"]
    target = await _post(writer, "items", **DEVICE)
    updated = await _patch(
        writer,
        PATH + "/" + result["id"],
        currency="JPY",
        reason="receipt",
        lines=[
            change(line, amount="8", shares=[change(share, item_id=target["id"], allocated="8")])
        ],
        add_lines=[
            dict(
                kind="item", amount="9", shares=[NEW], snapshot=dict(currency="AUD", amount="1.20")
            )
        ],
    )
    edited, added = updated["lines"]
    assert await _spending() == 17
    assert (await cost(writer, edited["shares"][0]))["amount"] == "8"
    assert (await cost(writer, added["shares"][0]))["snapshot"]["amount_minor"] == 120
    [correction] = await _rows(Correction, entity_id=UUID(share["id"]))
    assert (correction.before["currency"], correction.after["currency"]) == ("USD", "JPY")
    [created] = await _rows(AuditLog, entity_id=UUID(added["id"]))
    assert created.after["currency"] == "JPY" and created.after["amount_minor"] == 9
    assert created.operation_id == correction.operation_id


async def test_append_capacity(writer):
    # A subsequent currency correction must be able to address every line.
    line = dict(kind="shipping", amount="1")
    result = await _post(writer, "acquisitions", **receipt(*([line] * 99)))
    path = PATH + "/" + result["id"]
    full = await _patch(writer, path, add_lines=[line])
    assert full["lines"][-1]["position"] == 100
    _refused(await writer.patch(path, json=dict(add_lines=[line])), 422, "add_lines", "100")
    assert await _get(writer, path) == full


async def _set_reference(tenant_id, code):
    async with session_scope() as session:
        await session.execute(
            text("UPDATE tenant_settings SET reference_currency = :code WHERE tenant_id = :t"),
            dict(code=code, t=tenant_id),
        )


async def test_reference_currency(writer, admin):
    """The receipt form's conversion target (#265): the tenant's code, and whether a
    snapshot can be entered in it. Read as receipts are read, never wider."""
    route = "/tenant-settings"
    assert await _get(writer, route) == dict(reference_currency="AUD", supported=True)
    # A code the scale table does not list, and no code at all: nothing to convert into.
    for code, expected in [("XAU", "XAU"), (None, None), ("JPY", "JPY")]:
        await _set_reference(admin.tenant_id, code)
        assert await _get(writer, route) == dict(
            reference_currency=expected, supported=code == "JPY"
        )
    # Another tenant reads its own, never this one's.
    tenant = await second_tenant()
    pid, _ = await claim_principal(tenant_id=tenant, login_name="other")
    other = administrator(principal_id=pid, tenant_id=tenant, subject=str(uuid4()))
    setattr(app.state, INJECTED_PRINCIPAL_ATTR, other)
    assert await _get(writer, route) == dict(reference_currency="AUD", supported=True)
    # A user may not read costs, so the code is refused and not named.
    setattr(
        app.state, INJECTED_PRINCIPAL_ATTR, replace(admin, role=Role.USER, scopes=frozenset(Scope))
    )
    response = await writer.get(route)
    assert response.status_code == 403 and "JPY" not in response.text
    assert response.json()["code"] == "auth.forbidden"


async def test_reference_currency_credentials(anon_client):
    """A read-only token reads it, as it reads receipts; no credential is refused."""
    route = "/tenant-settings"
    assert (await anon_client.get(route)).status_code == 401
    token, _ = await mint_bearer([Scope.READ])
    anon_client.headers["Authorization"] = "Bearer " + token
    assert await _get(anon_client, route) == dict(reference_currency="AUD", supported=True)
