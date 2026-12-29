"""An item's history (#264): the events read, through REST against Postgres."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.auth import Scope, administrator
from app.auth.resolver import INJECTED_PRINCIPAL_ATTR
from app.db import get_engine, session_scope
from app.main import app
from app.models import Role, Section
from app.services import visibility
from tests.conftest import claim_principal, second_tenant
from tests.test_items import _new
from tests.test_records import SECRET, _create, _get, _post, _refused

pytestmark = pytest.mark.anyio
A, B, C = ("2025-01-01", "2025-02-01", "2025-03-01")


@pytest.fixture
async def api(http_client, admin):
    setattr(
        app.state,
        INJECTED_PRINCIPAL_ATTR,
        administrator(
            principal_id=admin.principal_id, tenant_id=admin.tenant_id, subject=str(uuid4())
        ),
    )
    return http_client


async def _events(api, item, **params):
    query = "&".join(f"{key}={value}" for key, value in params.items())
    return await _get(api, f"/items/{item}/events" + ("?" + query if query else ""))


async def _build(api):
    """ATLAS: a case in it, a board in the case, a drive in slot A of the board,
    then moved to slot B and removed to a shelf."""
    shelf = (await _post(api, "places", name="Spares shelf", kind="shelf"))["id"]
    product = (await _create(api, "products", name="Board model"))["id"]
    for name in ("M.2 slot 1", "M.2 slot 2"):
        await _post(api, "product-slots", product_id=product, name=name)
    atlas = await _new(api, "assembly", name="ATLAS", stage="building")
    case = await _new(api, "part", name="Case", stage="in_hand")
    board = await _new(api, "part", name="Board", stage="in_hand", product_id=product)
    drive = await _new(
        api, "part", name="Drive", stage="in_hand", serial="SN-EXAMPLE-1", place_id=shelf
    )
    one, two = (await _get(api, f"/items/{board['id']}/slots"))[:2]
    await _post(api, f"items/{case['id']}/install", parent_item_id=atlas["id"], occurred_at=A)
    await _post(api, f"items/{board['id']}/install", parent_item_id=case["id"], occurred_at=A)
    await _post(
        api,
        f"items/{drive['id']}/install",
        parent_item_id=board["id"],
        slot_id=one["id"],
        occurred_at=A,
    )
    await _post(
        api,
        f"items/{drive['id']}/move",
        parent_item_id=board["id"],
        slot_id=two["id"],
        occurred_at=B,
        occurred_at_latest=C,
    )
    await _post(api, f"items/{drive['id']}/remove", place_id=shelf, position="Box 2", occurred_at=C)
    return dict(
        shelf=shelf,
        product=product,
        atlas=atlas,
        case=case,
        board=board,
        drive=drive,
        one=one,
        two=two,
    )


async def test_an_item_history_names_what_each_event_did(api):
    built = await _build(api)
    page = await _events(api, built["drive"]["id"])
    assert page["has_more"] is False and (page["offset"], page["limit"]) == (0, 50)
    rows = page["items"]
    assert "tenant_id" not in str(rows)
    assert all(row["item"]["item_id"] == built["drive"]["id"] for row in rows)
    kinds = [row["type"] for row in rows]
    # Newest first by the latest bound; the creation's unknown date goes last.
    assert kinds[: kinds.index("installed") + 1][-1] == "installed"
    removal = next(row for row in rows if row["type"] == "removed")
    board, slot_two = built["board"], built["two"]
    # An item is linked with its tag and its product's name, for one with no name.
    assert removal["removed_from"] == dict(
        item_id=board["id"],
        name="Board",
        asset_tag=None,
        product="Board model",
        slot_id=slot_two["id"],
        slot="M.2 slot 2",
    )
    assert removal["installed_in"] is None
    atlas = built["atlas"]
    assert atlas.get("asset_tag"), "a system takes a tag by default"
    assert removal["system"] == dict(
        item_id=atlas["id"],
        name="ATLAS",
        form="assembly",
        asset_tag=atlas["asset_tag"],
        product=None,
    )
    assert (removal["occurred_at"], removal["occurred_precision"]) == (C, "exact")
    placed = [row for row in rows if row["placed_at"]]
    assert {(r["placed_at"]["name"], r["placed_at"]["position"]) for r in placed} >= {
        ("Spares shelf", "Box 2"),
        ("Spares shelf", None),
    }
    move = next(row for row in rows if row["type"] == "moved")
    assert move["removed_from"]["slot"] == "M.2 slot 1"
    assert move["installed_in"]["slot"] == "M.2 slot 2"
    assert (move["occurred_at"], move["occurred_at_latest"], move["occurred_precision"]) == (
        B,
        C,
        "approximate",
    )
    install = next(row for row in rows if row["type"] == "installed")
    assert install["left_place"]["name"] == "Spares shelf"
    # Rule 6: the creation's date was never given, and reads as unknown.
    first = rows[-1]
    assert first["occurred_at"] is None and first["occurred_precision"] == "unknown"
    assert all(row["recorded_at"] for row in rows)
    owner = next(row for row in rows if row["type"] == "ownership_changed")
    assert owner["owner"]["name"] and owner["owner"]["person_id"]
    stage = next(row for row in rows if row["type"] == "stage_changed")
    assert (stage["from_stage"], stage["to_stage"]) == (None, "in_hand")
    # Unknown dates sort last; known ones newest first.
    dated = [row["occurred_at_latest"] for row in rows if row["occurred_at_latest"]]
    assert dated == sorted(dated, reverse=True)
    assert rows.index(removal) < rows.index(move) < rows.index(install)
    assert all(row["occurred_at"] is None for row in rows[rows.index(install) + 1 :])
    assert "cost" not in str(rows) and "acquisition" not in str(rows)


async def test_a_system_history_includes_what_was_recorded_against_it(api):
    built = await _build(api)
    rows = (await _events(api, built["atlas"]["id"]))["items"]
    by_item = {(row["item"]["name"], row["type"]) for row in rows}
    assert {("Drive", "installed"), ("Drive", "moved"), ("Drive", "removed")} <= by_item
    assert {("Case", "installed"), ("Board", "installed"), ("ATLAS", "stage_changed")} <= by_item
    assert ("ATLAS", "assignment_changed") in by_item
    assignment = next(row for row in rows if row["type"] == "assignment_changed")
    assert assignment["assignee"]["person_id"] and assignment["assignee"]["place_id"] is None
    # The drive's placement is not ATLAS's: an event of the drive's own while
    # loose names no system.
    assert all(row["system"] is None for row in rows if row["item"]["name"] == "ATLAS")
    # A part is never another's system: the case's history is its own.
    case_rows = (await _events(api, built["case"]["id"]))["items"]
    assert {row["item"]["name"] for row in case_rows} == {"Case"}


async def test_paged_and_by_tag(api):
    built = await _build(api)
    drive = built["drive"]["id"]
    whole = (await _events(api, drive))["items"]
    pages = []
    for offset in range(len(whole)):
        page = await _events(api, drive, offset=offset, limit=1)
        assert page["has_more"] is (offset + 1 < len(whole))
        pages += page["items"]
    assert pages == whole
    settings = await api.patch("/asset-tag-settings", json={"asset_tags_parts": True})
    assert settings.status_code == 200, settings.text
    tagged = await api.patch(f"/items/{drive}", json={"asset_tag": "Example-7"})
    assert tagged.status_code == 200, tagged.text
    # A tag is no event: the history is the same rows, read by the tag, and
    # each now names the drive by it.
    tagged_rows = (await _events(api, "example-7"))["items"]
    assert [row["id"] for row in tagged_rows] == [row["id"] for row in whole]
    assert {row["item"]["asset_tag"] for row in whole} == {None}
    assert {row["item"]["asset_tag"] for row in tagged_rows} == {"Example-7"}
    for key, value in (("limit", 0), ("limit", 101), ("offset", -1)):
        response = await api.get(f"/items/{drive}/events?{key}={value}")
        assert response.status_code == 422
    _refused(await api.get(f"/items/{uuid4()}/events"), 404, "id")
    _refused(await api.get("/items/no-such-tag/events"), 404, "id")


async def test_archived_items_keep_their_history(api):
    built = await _build(api)
    drive = built["drive"]["id"]
    async with get_engine().begin() as conn:
        await conn.execute(
            text("UPDATE items SET stage = 'retired' WHERE id = :id"), {"id": UUID(drive)}
        )
    assert len((await _events(api, drive))["items"]) > 3
    rows = (await _events(api, built["atlas"]["id"]))["items"]
    assert any(row["item"]["name"] == "Drive" for row in rows)


async def test_hidden_records_are_masked(api, monkeypatch):
    built = await _build(api)
    original = visibility.visible
    hidden = {UUID(built["board"]["id"])}

    def restrict(principal, model):
        return original(principal, model).where(model.id.not_in(hidden))

    monkeypatch.setattr(visibility, "visible", restrict)
    rows = (await _events(api, built["drive"]["id"]))["items"]
    move = next(row for row in rows if row["type"] == "moved")
    masked = dict(item_id=None, name=None, asset_tag=None, product=None, slot_id=None, slot=None)
    assert move["installed_in"] == masked and move["removed_from"] == masked
    assert "Board model" not in str(rows)
    hidden.add(UUID(built["atlas"]["id"]))
    hidden.add(UUID(built["shelf"]))
    rows = (await _events(api, built["drive"]["id"]))["items"]
    removal = next(row for row in rows if row["type"] == "removed")
    assert removal["system"] == dict(
        item_id=None, name=None, form=None, asset_tag=None, product=None
    )
    placed = next(row for row in rows if row["placed_at"])
    assert placed["placed_at"] == dict(place_id=None, name=None, position=None)
    assert "ATLAS" not in str(rows) and "Spares shelf" not in str(rows) and "Board" not in str(rows)
    owner = next(row for row in rows if row["owner"])
    hidden.add(UUID(owner["owner"]["person_id"]))
    rows = (await _events(api, built["drive"]["id"]))["items"]
    assert next(row for row in rows if row["owner"])["owner"] == dict(person_id=None, name=None)
    # A product the caller cannot see is masked on an item it can.
    hidden.clear()
    hidden.add(UUID(built["product"]))
    rows = (await _events(api, built["drive"]["id"]))["items"]
    move = next(row for row in rows if row["type"] == "moved")
    assert move["installed_in"]["item_id"] == built["board"]["id"]
    assert move["installed_in"]["name"] == "Board" and move["installed_in"]["product"] is None
    assert "Board model" not in str(rows)


async def test_every_read_of_a_page_goes_through_the_visibility_rule(api, monkeypatch):
    """The events, what each opened and closed, and a link's tag are each read
    through `visibility.visible`, not beside it. Another tenant's rows cannot
    reach these reads (their keys include the tenant), so the rule is held by
    a predicate that hides one more kind of row each time (rule 11)."""
    from app.models import AssetTag, Event, Placement

    built = await _build(api)
    drive = built["drive"]["id"]
    original = visibility.visible
    hide = {}

    def restrict(principal, model):
        query = original(principal, model)
        return query.where(hide[model]) if model in hide else query

    monkeypatch.setattr(visibility, "visible", restrict)
    whole = (await _events(api, drive))["items"]
    moved = next(row for row in whole if row["type"] == "moved")
    removal = next(row for row in whole if row["type"] == "removed")
    assert removal["system"]["asset_tag"], "the system's tag is read"
    assert any(row["placed_at"] for row in whole)

    # An event the rule hides is not on the page.
    hide[Event] = Event.id != UUID(moved["id"])
    rows = (await _events(api, drive))["items"]
    assert moved["id"] not in {row["id"] for row in rows} and len(rows) == len(whole) - 1
    del hide[Event]

    # A placement the rule hides is not named, nor its place.
    hide[Placement] = Placement.item_id != UUID(drive)
    rows = (await _events(api, drive))["items"]
    assert not any(row["placed_at"] or row["left_place"] for row in rows)
    assert "Spares shelf" not in str(rows) and "Box 2" not in str(rows)
    del hide[Placement]

    # A tag the rule hides is left off a link to an item the caller can see.
    hide[AssetTag] = AssetTag.item_id != UUID(built["atlas"]["id"])
    rows = (await _events(api, drive))["items"]
    system = next(row for row in rows if row["type"] == "removed")["system"]
    assert system["item_id"] == built["atlas"]["id"] and system["name"] == "ATLAS"
    assert system["asset_tag"] is None
    # A tag is short and could sit inside a UUID, so each link is checked, not the text.
    links = [row[key] for row in rows for key in ("item", "system") if row[key]]
    atlas = built["atlas"]["id"]
    assert {link["asset_tag"] for link in links if link["item_id"] == atlas} == {None}


async def test_users_and_other_tenants_read_nothing(api, admin):
    built = await _build(api)
    drive = built["drive"]["id"]
    setattr(
        app.state, INJECTED_PRINCIPAL_ATTR, replace(admin, role=Role.USER, scopes=frozenset(Scope))
    )
    response = await api.get(f"/items/{drive}/events")
    assert response.status_code == 403 and "Drive" not in response.text
    tenant = await second_tenant()
    principal, _ = await claim_principal(login_name="other", tenant_id=tenant)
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
        administrator(principal_id=principal, tenant_id=tenant, subject=str(uuid4())),
    )
    response = await api.get(f"/items/{drive}/events")
    _refused(response, 404, "id")
    assert SECRET not in response.text and "Drive" not in response.text


def test_the_browser_reads_the_containment_rules_as_registered():
    """The browser's copy (`containment-rules.json`) is the server's list, sentence for sentence."""
    import json
    from pathlib import Path

    from app.refusals import CONTAINMENT_RULES

    fixture = Path(__file__).parents[2] / "frontend/src/lib/__fixtures__/containment-rules.json"
    assert json.loads(fixture.read_text())["rules"] == dict(CONTAINMENT_RULES)
