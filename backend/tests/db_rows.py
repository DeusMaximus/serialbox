"""Minimal valid rows, written straight into the database (#4).

Revision 001's tests prove what the database refuses, so they bypass the service
layer: `Rows.add(table, **values)` inserts one row that satisfies every constraint,
creating whatever rows it needs to point at in the same tenant, and returns its
values. A test then changes one value and asserts which constraint spoke.

`database()` yields a connection inside a transaction that is always rolled back, so
nothing a test writes outlives it, and `refused()` runs a statement under a savepoint,
so the transaction carries on after a refusal.

Every value here is a placeholder (rule 23): no real person, business or domain.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import asyncpg
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import get_engine

#: Columns of type jsonb: their values travel as JSON text and are cast on the way in.
JSONB = {
    ("corrections", "before"),
    ("corrections", "after"),
    ("changesets", "manifest"),
    ("changesets", "result"),
    ("audit_log", "before"),
    ("audit_log", "after"),
    ("fields", "options"),
}
#: Tables with no `id` column of their own.
NO_ID = {"tenant_settings", "instance_settings"}
#: The instance-scoped tables a test writes: they carry no tenant key.
INSTANCE = {
    "principal",
    "credential",
    "session",
    "personal_access_token",
    "security_event",
    "oidc_login",
    "backup_runs",
    "tenant",
}

#: The forms a link type runs between, `from` then `to`, where its type names them
#: (`docs/schema.md` → *What may go in what*). A type not listed names none, and takes
#: anything but an accessory.
LINK_ENDS = {
    "used_with": ("accessory", "device"),
    "attached_to": ("expansion", "device"),
    "reserved_for": ("part", "assembly"),
}

#: SQLSTATEs of the refusals the tests expect (PostgreSQL → *Error codes*).
CHECK, UNIQUE, FOREIGN_KEY, NOT_NULL, RESTRICT = "23514", "23505", "23503", "23502", "23001"

_counter = itertools.count(1)


def n() -> int:
    """A number unique within the test run, for names that must not collide."""
    return next(_counter)


@contextlib.asynccontextmanager
async def database() -> AsyncIterator[AsyncConnection]:
    """A connection in a transaction that is rolled back whatever happens."""
    async with get_engine().connect() as conn:
        transaction = await conn.begin()
        try:
            yield conn
        finally:
            await transaction.rollback()


class Refusal(AssertionError):
    pass


async def refused(
    conn: AsyncConnection, sql: str, params: dict | None = None
) -> asyncpg.PostgresError:
    """Run `sql` under a savepoint and return the database's refusal. Fails if the
    statement is accepted, so a probe can never pass by having nothing to refuse."""
    savepoint = await conn.begin_nested()
    try:
        await conn.execute(text(sql), params or {})
    except DBAPIError as exc:
        await savepoint.rollback()
        cause = exc.orig.__cause__ if exc.orig is not None else None
        if not isinstance(cause, asyncpg.PostgresError):
            raise
        return cause
    await savepoint.rollback()
    raise Refusal(f"accepted: {sql} {params}")


def _insert_sql(table: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cols, marks, params = [], [], {}
    for key, value in values.items():
        cols.append(key)
        if (table, key) in JSONB:
            marks.append(f"CAST(:{key} AS jsonb)")
            params[key] = None if value is None else json.dumps(value)
        else:
            marks.append(f":{key}")
            params[key] = value
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(marks)})"
    return sql, params


class Rows:
    """Rows of one tenant. `add` fills every required column with a value that meets
    every constraint, and the caller's values win."""

    def __init__(self, conn: AsyncConnection, tenant_id: uuid.UUID) -> None:
        self.conn = conn
        self.tenant_id = tenant_id
        self._section: dict | None = None

    @classmethod
    async def default(cls, conn: AsyncConnection) -> Rows:
        """Rows of the default tenant, which revision 001 seeds."""
        tenant_id = (
            await conn.execute(text("SELECT id FROM tenant WHERE is_default"))
        ).scalar_one()
        return cls(conn, tenant_id)

    @classmethod
    async def second(cls, conn: AsyncConnection) -> Rows:
        """The second-tenant fixture (`.agents/testing-and-review.md` → *Fixtures*): a
        tenant beside the default one, with its own settings row, inside the test's
        transaction."""
        tenant_id = uuid.uuid4()
        await conn.execute(
            text("INSERT INTO tenant (id, name, is_default) VALUES (:id, :name, false)"),
            {"id": tenant_id, "name": f"Second {n()}"},
        )
        rows = cls(conn, tenant_id)
        await rows.add("tenant_settings", tenant_id=tenant_id, reference_currency="AUD")
        return rows

    async def insert(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        sql, params = _insert_sql(table, values)
        await self.conn.execute(text(sql), params)
        return values

    def sql(self, table: str, values: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return _insert_sql(table, values)

    async def values(self, table: str, **overrides: Any) -> dict[str, Any]:
        """A valid row for `table`, with `overrides`, not yet written."""
        row: dict[str, Any] = {}
        if table not in NO_ID:
            row["id"] = uuid.uuid4()
        if table not in INSTANCE and table not in NO_ID:
            row["tenant_id"] = self.tenant_id
        builder = getattr(self, f"_{table}", None)
        if builder is not None:
            row.update(await builder(overrides))
        row.update(overrides)
        return row

    async def add(self, table: str, **overrides: Any) -> dict[str, Any]:
        return await self.insert(table, await self.values(table, **overrides))

    # --- shared parents ----------------------------------------------------------
    async def section(self) -> dict:
        """The tenant's Devices section: the seeded one for the default tenant."""
        if self._section is None:
            found = (
                await self.conn.execute(
                    text("SELECT id FROM sections WHERE tenant_id = :t AND key = 'devices'"),
                    {"t": self.tenant_id},
                )
            ).scalar_one_or_none()
            if found is not None:
                self._section = {"id": found, "tenant_id": self.tenant_id}
            else:
                self._section = await self.add("sections", key="devices", name="Devices")
        return self._section

    async def event(self, item_id: uuid.UUID, **overrides: Any) -> dict:
        return await self.add("events", item_id=item_id, **overrides)

    async def _need(self, overrides: dict, column: str, table: str, **kw: Any) -> uuid.UUID:
        if column in overrides:
            return overrides[column]
        return (await self.add(table, **kw))["id"]

    async def _item_and_event(self, overrides: dict, item_column: str = "item_id") -> dict:
        item_id = await self._need(overrides, item_column, "items")
        out = {item_column: item_id}
        if "opened_event_id" not in overrides:
            out["opened_event_id"] = (await self.event(item_id))["id"]
        return out

    # --- builders, one per table: the required columns --------------------------
    async def _tenant_settings(self, o):
        return {"tenant_id": self.tenant_id, "reference_currency": "AUD"}

    async def _backup_runs(self, o):
        # Started at a pinned time, so a test's finishing time is not raced against the
        # database clock.
        return {"status": "running", "started_at": datetime(2026, 11, 22, 2, 0, tzinfo=UTC)}

    async def _principal(self, o):
        return {"login_name": f"principal-{n()}"}

    async def _membership(self, o):
        return {
            "principal_id": await self._need(o, "principal_id", "principal"),
            "role": "administrator",
        }

    async def _credential(self, o):
        return {
            "principal_id": await self._need(o, "principal_id", "principal"),
            "secret_hash": "$argon2id$placeholder",
            "algorithm": "argon2id",
        }

    async def _session(self, o):
        return {
            "principal_id": await self._need(o, "principal_id", "principal"),
            "token_hash": f"digest-{n()}",
            "auth_mode": "local",
        }

    async def _personal_access_token(self, o):
        return {
            "principal_id": await self._need(o, "principal_id", "principal"),
            "token_prefix": f"prefix{n()}",
            "secret_hash": "digest",
            "name": "token",
            "scopes": "read",
        }

    async def _oidc_login(self, o):
        return {
            "state_hash": f"state-{n()}",
            "binding_hash": "binding",
            "nonce": "nonce",
            "code_verifier": "verifier",
            "claiming": False,
            "expires_at": datetime.now(UTC) + timedelta(minutes=10),
        }

    async def _security_event(self, o):
        return {"event_type": "auth.login_failed"}

    async def _people(self, o):
        return {"name": f"Person {n()}"}

    async def _places(self, o):
        return {"name": f"Place {n()}", "kind": "site"}

    async def _sections(self, o):
        return {
            "key": f"section-{n()}",
            "name": f"Section {n()}",
            "system_features": True,
            "default_primary_assignee": "person",
        }

    async def _categories(self, o):
        section_id = o.get("section_id") or (await self.section())["id"]
        return {"section_id": section_id, "name": f"Category {n()}"}

    async def _parties(self, o):
        return {"name": f"Party {n()}"}

    async def _products(self, o):
        return {"name": f"Product {n()}"}

    async def _product_slots(self, o):
        return {"product_id": await self._need(o, "product_id", "products"), "name": f"Slot {n()}"}

    async def _fields(self, o):
        return {
            "key": f"field_{n()}",
            "label": "Field",
            "description": "A field.",
            "target": "product",
            "data_type": "text",
        }

    async def _product_field_values(self, o):
        data_type = o.get("data_type", "text")
        field_id = o.get("field_id")
        if field_id is None:
            field_type = (
                data_type if data_type in ("number", "yes_no", "date", "select") else "text"
            )
            options = ["one"] if field_type == "select" else None
            field_id = (await self.add("fields", data_type=field_type, options=options))["id"]
        value = {
            "text": {"value_text": "value"},
            "select": {"value_text": "one"},
            "number": {"value_number": 4},
            "yes_no": {"value_bool": True},
            "date": {"value_date": date(2025, 2, 12)},
        }.get(data_type, {"value_text": "value"})
        return {
            "product_id": await self._need(o, "product_id", "products"),
            "field_id": field_id,
            "data_type": data_type,
            **value,
        }

    async def _items(self, o):
        # A part by default: the one form that can be installed, and can have something
        # installed in it, so an installation of two default items is valid.
        section_id = o.get("section_id") or (await self.section())["id"]
        return {"section_id": section_id, "form": "part", "stage": "in_service"}

    async def _form_of(self, item_id: uuid.UUID) -> str:
        """The form of an item, whichever tenant it is in, for the columns that repeat it.
        A row that names no such item still needs a value: a part's."""
        found = await self.conn.execute(
            text("SELECT form FROM items WHERE id = :id"), {"id": item_id}
        )
        return found.scalar_one_or_none() or "part"

    async def _item_slots(self, o):
        return {"item_id": await self._need(o, "item_id", "items"), "name": f"Slot {n()}"}

    async def _asset_tags(self, o):
        out = {"tag": f"LAB{n():05d}", "state": "assigned", "origin": "explicit"}
        if o.get("state", "assigned") != "reserved":
            out["item_id"] = await self._need(o, "item_id", "items")
        return out

    async def _events(self, o):
        out = {"type": "note", "notes": "A note.", "operation_id": uuid.uuid4()}
        if "item_id" not in o:
            out["item_id"] = (await self.add("items"))["id"]
        return out

    async def _corrections(self, o):
        return {
            "entity_type": "events",
            "entity_id": uuid.uuid4(),
            "kind": "amended",
            "reason": "Recorded against the wrong item.",
            "before": {"notes": "old"},
            "after": {"notes": "new"},
            "operation_id": uuid.uuid4(),
        }

    async def _installations(self, o):
        out = await self._item_and_event(o)
        out["parent_item_id"] = await self._need(o, "parent_item_id", "items")
        # The repeated forms say what the items are, unless the test says otherwise.
        out["item_form"] = await self._form_of(o.get("item_id", out.get("item_id")))
        out["parent_form"] = await self._form_of(out["parent_item_id"])
        return out

    async def _placements(self, o):
        out = await self._item_and_event(o)
        out["place_id"] = await self._need(o, "place_id", "places")
        return out

    async def _links(self, o):
        # `connected_to` by default: the type with no rule about the forms at its ends.
        # A type that has one gets items of those forms, where the test names none.
        kind = o.get("type", "connected_to")
        from_form, to_form = LINK_ENDS.get(kind, ("part", "part"))
        from_id = await self._need(o, "from_item_id", "items", form=from_form)
        out = {"type": kind, "from_item_id": from_id}
        if "opened_event_id" not in o:
            out["opened_event_id"] = (await self.event(from_id))["id"]
        out["to_item_id"] = await self._need(o, "to_item_id", "items", form=to_form)
        out["from_form"] = await self._form_of(from_id)
        out["to_form"] = await self._form_of(out["to_item_id"])
        return out

    async def _lineage(self, o):
        return {
            "type": "replacement_for",
            "item_id": await self._need(o, "item_id", "items"),
            "predecessor_item_id": await self._need(o, "predecessor_item_id", "items"),
        }

    async def _ownerships(self, o):
        out = await self._item_and_event(o)
        out["person_id"] = await self._need(o, "person_id", "people")
        return out

    async def _assignments(self, o):
        out = {"kind": "primary", **await self._item_and_event(o)}
        if "place_id" not in o:
            out["person_id"] = await self._need(o, "person_id", "people")
        return out

    async def _support_periods(self, o):
        return await self._item_and_event(o)

    async def _role_periods(self, o):
        # A role is for a system, so the item is a device where the test names none.
        item_id = await self._need(o, "item_id", "items", form="device")
        out = {"role": "server", "item_id": item_id, "item_form": await self._form_of(item_id)}
        if "opened_event_id" not in o:
            out["opened_event_id"] = (await self.event(item_id))["id"]
        return out

    async def _disposals(self, o):
        item_id = await self._need(o, "item_id", "items")
        event_id = o.get("event_id") or (await self.event(item_id))["id"]
        return {"item_id": item_id, "event_id": event_id}

    async def _acquisitions(self, o):
        return {"kind": "purchase", "currency": "AUD"}

    async def _acquisition_lines(self, o):
        return {
            "acquisition_id": await self._need(o, "acquisition_id", "acquisitions"),
            "position": n(),
            "kind": "item",
            "amount_minor": 37900,
        }

    async def _acquisition_line_items(self, o):
        return {
            "line_id": await self._need(o, "line_id", "acquisition_lines"),
            "item_id": await self._need(o, "item_id", "items"),
        }

    async def _coverage_templates(self, o):
        return {"name": f"Template {n()}", "type": "manufacturer_warranty"}

    async def _coverages(self, o):
        return {"type": "manufacturer_warranty"}

    async def _coverage_items(self, o):
        return {
            "coverage_id": await self._need(o, "coverage_id", "coverages"),
            "item_id": await self._need(o, "item_id", "items"),
        }

    async def _coverage_usage_limits(self, o):
        out = {"metric": "data_written", "limit_value": 600, "unit": "TB"}
        if "template_id" not in o:
            out["coverage_id"] = await self._need(o, "coverage_id", "coverages")
        return out

    async def _cases(self, o):
        return {
            "item_id": await self._need(o, "item_id", "items"),
            "kind": "failure",
            "title": "Drive failed",
        }

    async def _claims(self, o):
        return {"case_id": await self._need(o, "case_id", "cases")}

    async def _case_entries(self, o):
        return {
            "case_id": await self._need(o, "case_id", "cases"),
            "kind": "note",
            "body": "Called the supplier.",
        }

    async def _case_costs(self, o):
        return {
            "case_id": await self._need(o, "case_id", "cases"),
            "description": "Return postage",
            "currency": "AUD",
            "amount_minor": 1200,
        }

    async def _changesets(self, o):
        return {"source": "mcp", "manifest": {"version": 1, "operations": []}}

    async def _changeset_files(self, o):
        return {
            "changeset_id": await self._need(o, "changeset_id", "changesets"),
            "local_id": f"f{n()}",
            "filename": "receipt.pdf",
            "media_type": "application/pdf",
            "byte_size": 0,
            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        }

    async def _external_references(self, o):
        out = {"source": "sheet", "external_id": f"row/{n()}", "matched_by": "import"}
        targets = ("item_id", "product_id", "place_id", "person_id", "acquisition_id")
        if not any(t in o for t in targets):
            out["item_id"] = (await self.add("items"))["id"]
        return out

    async def _attachments(self, o):
        return {
            "kind": "photo",
            "storage": "stored",
            "filename": "front.jpg",
            "media_type": "image/jpeg",
            "byte_size": 1024,
            "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        }

    async def _attachment_links(self, o):
        out = {"attachment_id": await self._need(o, "attachment_id", "attachments")}
        targets = (
            "item_id",
            "product_id",
            "acquisition_id",
            "coverage_id",
            "case_id",
            "case_entry_id",
        )
        if not any(t in o for t in targets):
            out["item_id"] = (await self.add("items"))["id"]
        return out

    async def _notification_targets(self, o):
        return {
            "name": f"Target {n()}",
            "url_ciphertext": "ciphertext",
            "url_hint": "https://ntfy.example.com",
        }

    async def _alert_states(self, o):
        # Its own basis, since an occurrence with no subject is unique by its rule and basis.
        return {"rule": "data_debt", "basis_key": f"basis-{n()}"}

    async def _alert_deliveries(self, o):
        return {
            "alert_state_id": await self._need(o, "alert_state_id", "alert_states"),
            "target_id": await self._need(o, "target_id", "notification_targets"),
            "outcome": "sent",
        }

    async def _audit_log(self, o):
        return {
            "source": "ui",
            "operation_id": uuid.uuid4(),
            "entity_type": "items",
            "entity_id": uuid.uuid4(),
            "action": "create",
            "summary": "Created an item.",
            "after": {"name": "ATLAS"},
        }
