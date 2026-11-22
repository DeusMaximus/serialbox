"""The instance-settings singleton — the mechanism (#2).

The REST surface and the service semantics behind it. Which settings are
instance-scoped is *Schema design*'s call (#3); the template carries the three
presentation settings the brief does not name as tenant settings — interface
language, date style, hour cycle — and no tenant-scoped setting at all. The
bootstrap values asserted here are literals on purpose — asserting against
`instance_settings.DEFAULTS` would let a mutation of the defaults move the test
with it.

Value axes per the checklist: explicit null (refused — nothing is nullable),
empty and whitespace-only strings, the stored default restated, and a genuinely
different value. The state axis is which fields the PATCH carries.

`frontend/src/i18n/manifest.json` is a shared frontend file: the
interface-language catalogues ship there, and the parity test below holds
`SUPPORTED_INTERFACE_LANGUAGES` to exactly the manifest's enabled tags —
enabling a language means flipping `enabled` AND extending the tuple, one PR.
"""

import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy import text as sa_text

from app.db import get_sessionmaker, session_scope
from app.schemas.settings import InstanceSettingsUpdate
from app.services import instance_settings
from app.services.write_gate import write_gate_key

pytestmark = pytest.mark.anyio

_I18N_MANIFEST = json.loads(
    (Path(__file__).resolve().parents[2] / "frontend/src/i18n/manifest.json").read_text(
        encoding="utf-8"
    )
)


def test_supported_interface_languages_are_the_manifests_enabled_tags():
    """The membership test and the shipped catalogues cannot drift (upstream #22).

    `validate_interface_language` admits what this tuple holds; the browser can
    render what the manifest enables. If either moves alone, an owner can store
    a language no client can display, or a shipped catalogue no setting can
    reach — so this asserts equality, not subset, in both directions.
    """
    enabled = {entry["tag"] for entry in _I18N_MANIFEST["languages"] if entry["enabled"]}
    assert set(instance_settings.SUPPORTED_INTERFACE_LANGUAGES) == enabled
    # The unconditional fallback (upstream §6.1) may never be disabled.
    assert "en-AU" in enabled


async def test_meta_advertises_the_supported_interface_languages(client):
    """`GET /meta` names what a PATCH will accept (upstream #27), so a client can build a
    language selector without hardcoding the list. Held to the manifest — the
    same cross-layer fixture the parity test above reads — not to the tuple, so
    the wire claim and the shipped catalogues cannot drift apart either."""
    advertised = (await client.get("/meta")).json()["supported_interface_languages"]
    assert advertised == ["en-AU"]
    enabled = {entry["tag"] for entry in _I18N_MANIFEST["languages"] if entry["enabled"]}
    assert set(advertised) == enabled


#: What a fresh instance answers — the migration's seed, restated as literals.
BOOTSTRAP = {
    "interface_language": "en-AU",
    "date_style": "locale",
    "hour_cycle": "locale",
}

FIELDS = tuple(BOOTSTRAP)


async def read_settings(client) -> dict:
    resp = await client.get("/settings")
    assert resp.status_code == 200, resp.text
    return resp.json()


# --- reading --------------------------------------------------------------------


async def test_get_returns_the_bootstrap_row(client):
    settings = await read_settings(client)
    assert settings.pop("updated_at") is not None
    assert settings == BOOTSTRAP


async def test_a_missing_row_is_a_500_not_a_quiet_default(http_client):
    # Deployment breakage (nothing at runtime can delete the row), so the honest
    # answer is a server error naming the repair, not invented defaults.
    async with session_scope() as session:
        await session.execute(sa_text("DELETE FROM instance_settings"))
    assert (await http_client.get("/settings")).status_code == 500


# --- updating -------------------------------------------------------------------


async def test_patch_updates_only_the_supplied_fields(client):
    resp = await client.patch("/settings", json={"date_style": "long"})
    assert resp.status_code == 200, resp.text
    settings = await read_settings(client)
    assert settings["date_style"] == "long"
    for field, value in BOOTSTRAP.items():
        if field != "date_style":
            assert settings[field] == value


async def test_no_tenant_scoped_setting_is_an_instance_setting(client):
    """The brief names the formatting locale, time zone and reference currency
    as tenant settings; the template creates no tenant setting (#2), so none of
    them is here to be read or written."""
    settings = await read_settings(client)
    for tenant_setting in ("formatting_locale", "time_zone", "reference_currency"):
        assert tenant_setting not in settings
    refused = await client.patch("/settings", json={"time_zone": "UTC"})
    assert refused.status_code == 422


async def test_patch_with_no_fields_changes_nothing(client):
    assert (await client.patch("/settings", json={})).status_code == 200
    settings = await read_settings(client)
    settings.pop("updated_at")
    assert settings == BOOTSTRAP


async def test_restating_the_stored_value_succeeds_quietly(client):
    assert (
        await client.patch("/settings", json={"interface_language": "en-AU"})
    ).status_code == 200
    assert (await read_settings(client))["interface_language"] == "en-AU"


@pytest.mark.parametrize(
    ("payload", "canonical"),
    [
        ({"interface_language": "EN-AU"}, {"interface_language": "en-AU"}),
        ({"interface_language": " en-au "}, {"interface_language": "en-AU"}),
        ({"date_style": "medium"}, {"date_style": "medium"}),
        ({"hour_cycle": "h23"}, {"hour_cycle": "h23"}),
    ],
)
async def test_values_are_canonicalised_on_the_way_in(client, payload, canonical):
    resp = await client.patch("/settings", json=payload)
    assert resp.status_code == 200, resp.text
    settings = await read_settings(client)
    for field, value in canonical.items():
        assert settings[field] == value


@pytest.mark.parametrize(
    ("field", "value"),
    [
        # A well-formed tag for a language this build doesn't ship.
        ("interface_language", "fr-FR"),
        ("interface_language", "not a tag!"),
        ("interface_language", ""),
        ("interface_language", "   "),
        # Extension subtags would smuggle in a second hour-cycle/calendar setting.
        ("interface_language", "en-AU-u-hc-h23"),
        # `Intl` throws on both of these: a repeated variant, and a four-letter
        # language subtag (reserved in BCP 47).
        ("interface_language", "en-abcde-abcde"),
        ("interface_language", "abcd"),
        # Enum fields: membership is pydantic's, same 422 either way.
        ("date_style", "sideways"),
        ("hour_cycle", "h25"),
    ],
)
async def test_invalid_values_are_refused_and_nothing_changes(http_client, field, value):
    resp = await http_client.patch("/settings", json={field: value})
    assert resp.status_code == 422, resp.text
    settings = await read_settings(http_client)
    settings.pop("updated_at")
    assert settings == BOOTSTRAP


@pytest.mark.parametrize("field", FIELDS)
async def test_explicit_null_is_refused_for_every_field(http_client, field):
    # Omitting a field means "leave it"; null is an instruction the row can't
    # hold, and silently treating it as either reading would surprise someone.
    resp = await http_client.patch("/settings", json={field: None})
    assert resp.status_code == 422, resp.text
    assert "can't be cleared" in resp.json()["detail"]
    settings = await read_settings(http_client)
    settings.pop("updated_at")
    assert settings == BOOTSTRAP


async def test_unknown_fields_are_refused(http_client):
    # extra="forbid": a typo'd field name must not read as a successful no-op.
    assert (await http_client.patch("/settings", json={"timezone": "UTC"})).status_code == 422


async def test_concurrent_field_updates_land_without_overwriting_each_other():
    """A final-state control, not a serialization proof (upstream PR #159 review, P3-3):
    SQLAlchemy only UPDATEs dirty columns, so two per-field writers can't erase
    each other even unserialized — the review measured exactly that by removing
    both locks under this test's previous name. What it pins is that write
    shape: an `update_instance_settings` that ever grew a read-copy-writeback of
    the whole row would go red here. The serialization claim itself lives in
    `test_an_update_waits_its_turn_on_the_write_gate`, which observes the
    blocking edge directly."""

    async def set_fields(**fields):
        async with session_scope() as session:
            await instance_settings.update_instance_settings(
                session, InstanceSettingsUpdate(**fields)
            )

    await asyncio.gather(
        set_fields(date_style="long"),
        set_fields(hour_cycle="h23"),
    )
    async with session_scope() as session:
        row = await instance_settings.get_instance_settings(session)
        assert row.date_style == "long"
        assert row.hour_cycle == "h23"


async def test_an_update_waits_its_turn_on_the_write_gate():
    """Rule 18: the gate comes before the locked read, so a settings change
    serializes against *every* writer — including a later importer whose plan
    reads this row — not merely against another settings PATCH.

    The wait is observed as the exact blocking edge, never slept for and never
    counted: `pg_blocking_pids(updater)` must contain the holder's own backend
    pid. Counting advisory waiters database-wide let an unrelated waiter satisfy
    the assertion with the gate deleted (upstream PR #159 review, P3-3 — Codex parked a
    decoy on a different key and watched the stg-5 mutant survive five times).
    The row lock alone cannot pass this test either: the holder never touches
    the row, so only the gate can put the holder on the updater's blocker list.
    """
    loop = asyncio.get_running_loop()
    updater_pid: asyncio.Future[int] = loop.create_future()
    async with get_sessionmaker()() as holder:
        await holder.execute(
            sa_text("SELECT pg_advisory_xact_lock(:key)"), {"key": write_gate_key()}
        )
        holder_pid = await holder.scalar(sa_text("SELECT pg_backend_pid()"))

        async def update() -> None:
            async with session_scope() as session:
                updater_pid.set_result(await session.scalar(sa_text("SELECT pg_backend_pid()")))
                await instance_settings.update_instance_settings(
                    session, InstanceSettingsUpdate(hour_cycle="h12")
                )

        async def parked_behind_holder() -> bool:
            async with session_scope() as probe:
                return bool(
                    await probe.scalar(
                        sa_text("SELECT :holder = ANY(pg_blocking_pids(:waiter))"),
                        {"holder": holder_pid, "waiter": updater_pid.result()},
                    )
                )

        task = asyncio.create_task(update())
        await asyncio.wait_for(asyncio.shield(updater_pid), timeout=5)
        for _ in range(400):
            if task.done() or await parked_behind_holder():
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the update finished while the gate was held"
        assert await parked_behind_holder()
        await holder.rollback()  # the gate is transaction-scoped: this releases it
    await task
    async with session_scope() as session:
        row = await instance_settings.get_instance_settings(session)
        assert row.hour_cycle == "h12"


# --- every change is audited (rule 17; Codex on PR #7, finding 2) --------------------


async def _settings_events():
    from sqlalchemy import select

    from app.models import SecurityEvent

    async with get_sessionmaker()() as session:
        rows = await session.execute(
            select(SecurityEvent)
            .where(SecurityEvent.event_type == "settings.updated")
            .order_by(SecurityEvent.occurred_at)
        )
        return list(rows.scalars())


async def test_a_settings_change_is_audited_with_who_and_which_fields(client, admin):
    resp = await client.patch("/settings", json={"date_style": "long", "hour_cycle": "h23"})
    assert resp.status_code == 200, resp.text
    (event,) = await _settings_events()
    assert event.detail == "fields=date_style,hour_cycle"
    assert event.target == "/settings"
    assert event.principal_kind == "session"
    # The administrator who changed it, in its tenant (rules 15 and 17).
    assert (event.principal_id, event.tenant_id) == (admin.principal_id, admin.tenant_id)
    # Names only, never the values.
    assert "long" not in event.detail and "h23" not in event.detail


async def test_restating_or_refusing_records_nothing(client, http_client, admin):
    assert (await client.patch("/settings", json={"date_style": "locale"})).status_code == 200
    assert (await client.patch("/settings", json={})).status_code == 200
    refused = await http_client.patch("/settings", json={"date_style": None})
    assert refused.status_code == 422
    assert await _settings_events() == []


async def test_only_the_fields_that_changed_are_named(client, admin):
    resp = await client.patch("/settings", json={"date_style": "locale", "hour_cycle": "h12"})
    assert resp.status_code == 200
    (event,) = await _settings_events()
    assert event.detail == "fields=hour_cycle"
