"""Reference records (#258). One gated path for creation, edits and archiving."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Never
from uuid import UUID, uuid4

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import error_codes
from app.auth import Principal
from app.exceptions import ConflictError, InvalidInputError, NotFoundError
from app.models import (
    Category,
    Field,
    Party,
    Person,
    Place,
    Product,
    ProductFieldValue,
    ProductSlot,
    Section,
)
from app.schemas import records as schema
from app.services import audit_log, tenancy, visibility
from app.services.write_gate import acquire_write_gate

# The request type determines the table. The client never supplies a table or column name.
_TABLES = {
    schema.NewPerson: Person,
    schema.EditPerson: Person,
    schema.NewParty: Party,
    schema.EditParty: Party,
    schema.NewPlace: Place,
    schema.EditPlace: Place,
    schema.NewCategory: Category,
    schema.EditCategory: Category,
    schema.NewProduct: Product,
    schema.EditProduct: Product,
    schema.NewSlot: ProductSlot,
    schema.EditSlot: ProductSlot,
    schema.NewField: Field,
}
_IDENTITY = {"name", "kind", "model_number", "manufacturer_party_id", "slot_type"}
_REQUIRED = {"name", "kind", "sort_order", "archived", "key", "label", "description"}


def _invalid(field: str, detail: str) -> Never:
    raise InvalidInputError(detail, code=error_codes.RECORD_INVALID, params={"field": field})


def _check_rename(payload):
    """Only a new name can bypass the identity correction path."""
    if "rename" in payload.model_fields_set:
        if not payload.rename:
            _invalid("rename", "rename cannot be blank or null.")
        if "name" in payload.model_fields_set:
            _invalid("rename", "Supply either name for a correction or rename for a new name.")


def _missing(field: str) -> Never:
    raise NotFoundError(
        f"{field} must name an available record.",
        code=error_codes.RECORD_MISSING,
        params={"field": field},
    )


async def _one(session, principal, model, key, field="id", *, current=False):
    query = visibility.visible(principal, model).where(model.id == key)
    if current:
        query = query.where(model.archived_at.is_(None))
    row = await session.scalar(query.execution_options(populate_existing=True))
    if row is None:
        _missing(field)
    return row


async def _products(session, principal, products):
    """Load a whole page's specifications with one more scoped query."""
    by_product = {row.id: [] for row in products}
    if by_product:
        query = (
            visibility.visible(principal, ProductFieldValue)
            .where(ProductFieldValue.product_id.in_(by_product))
            .order_by(ProductFieldValue.field_id)
        )
        for value in await session.scalars(query):
            by_product[value.product_id].append(value)
    return [
        schema.Product.model_validate({**vars(row), "specifications": by_product[row.id]})
        for row in products
    ]


async def read(session: AsyncSession, principal: Principal, model, key: UUID):
    row = await _one(session, principal, model, key)
    if model is Product:
        return (await _products(session, principal, [row]))[0]
    return row


async def page(
    session: AsyncSession,
    principal: Principal,
    model,
    *,
    offset: int,
    limit: int,
    include_archived: bool,
    product_id: UUID | None = None,
):
    query = visibility.visible(principal, model)
    if not include_archived:
        query = query.where(model.archived_at.is_(None))
    if product_id is not None:
        await _one(session, principal, Product, product_id, "product_id")
        query = query.where(ProductSlot.product_id == product_id)
    if model is ProductSlot:
        query = query.order_by(ProductSlot.sort_order)
    name = Field.label if model is Field else model.name
    query = query.order_by(func.lower(name), model.id).offset(offset).limit(limit + 1)
    rows = list(await session.scalars(query))
    items = rows[:limit]
    if model is Product:
        items = await _products(session, principal, items)
    return dict(items=items, offset=offset, limit=limit, has_more=len(rows) > limit)


def _day(field, value):
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        _invalid(field, f"{field} must be a calendar date.")


def _end_of_life(values):
    """One atomic dated fact. An omitted upper bound on a supplied day means exact."""
    if "end_of_life_on" not in values:
        if "end_of_life_on_latest" in values:
            _invalid("end_of_life_on", "end_of_life_on must accompany the latest date.")
        return
    start = _day("end_of_life_on", values["end_of_life_on"])
    end = _day(
        "end_of_life_on_latest", values.get("end_of_life_on_latest", values["end_of_life_on"])
    )
    if (start is None) != (end is None) or (start and end < start):
        _invalid("end_of_life_on_latest", "End of life needs an ordered date range or two nulls.")
    values.update(
        end_of_life_on=start,
        end_of_life_on_latest=end,
        end_of_life_precision="unknown"
        if not start
        else "exact"
        if start == end
        else "approximate",
    )


async def _place_parent(session, principal, place_id, parent_id):
    # Walk up under the gate. An archived ancestor still belongs to the tree.
    seen = {place_id}
    direct = True
    while parent_id is not None:
        if parent_id in seen:
            _invalid("parent_id", "S13: parent_id must not form a place loop.")
        parent = await _one(session, principal, Place, parent_id, "parent_id", current=direct)
        direct = False
        seen.add(parent_id)
        parent_id = parent.parent_id


def _definition(values):
    values["target"] = "product"
    options = values.get("options")
    if values["data_type"] == "select":
        if not options or not all(options) or len(set(options)) != len(options):
            _invalid("options", "options must list distinct nonblank choices for a select field.")
    elif options is not None:
        _invalid("options", "options are only valid for a select field.")
    if values.get("unit") and values["data_type"] != "number":
        _invalid("unit", "unit is only valid for a number field.")


async def _prepare(session, principal, model, row, values):
    """Check links before changing the row. Unchanged historical links stay valid."""
    if model is Field:
        _definition(values)
    if model is Category and row is None:
        query = visibility.visible(principal, Section).where(Section.archived_at.is_(None))
        section = values.get("section_id")
        query = query.where(Section.id == section if section else Section.key == "devices")
        found = await session.scalar(query)
        if found is None:
            _missing("section_id")
        values["section_id"] = found.id
    if model is Place and "parent_id" in values:
        if row is None or values["parent_id"] != row.parent_id:
            await _place_parent(session, principal, row.id if row else None, values["parent_id"])
    if model is ProductSlot and row is None:
        await _one(session, principal, Product, values["product_id"], "product_id", current=True)
    if model is Product:
        _end_of_life(values)
        for field, target in (("manufacturer_party_id", Party), ("default_category_id", Category)):
            if values.get(field) and values[field] != getattr(row, field, None):
                await _one(session, principal, target, values[field], field, current=True)


async def _save(session, principal, model, row, values):
    """Flush once and capture the stored defaults, including updated_at, before auditing."""
    before = audit_log.image(row) if row else None
    if row is None:
        row = model(tenant_id=principal.tenant_id, **values)
        session.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        field = "key" if model is Field else "name"
        raise ConflictError(
            f"{field} conflicts with an existing record, including archived records.",
            code=error_codes.RECORD_CONFLICT,
            params={"field": field},
        ) from None
    # Even on insert Postgres can normalise a value (for example, negative zero).
    row = await _one(session, principal, model, row.id)
    after = audit_log.image(row)
    if before == after:
        return row, None
    identity = dict(
        tenant_id=row.tenant_id,
        entity_type=model.__tablename__,
        entity_id=row.id,
        after=after,
    )
    if before is None:
        return row, audit_log.created(**identity, summary=f"{model.__name__} created")
    return row, audit_log.updated(**identity, summary=f"{model.__name__} updated", before=before)


_VALUE = {
    "select": "value_text",
    "text": "value_text",
    "yes_no": "value_bool",
    "date": "value_date",
    "number": "value_number",
}


async def _specifications(session, principal, product, specifications):
    writes = []
    seen = set()
    for spec in specifications:
        key = spec.pop("field_id")
        if key in seen:
            _invalid("field_id", "A specification field_id can appear only once.")
        seen.add(key)
        field = await _one(session, principal, Field, key, "field_id", current=True)
        expected = _VALUE[field.data_type]
        provided = {k for k in _VALUE.values() if spec.get(k) is not None}
        if provided != {expected}:
            _invalid(
                "specifications", f"specifications must supply only {expected} for this field."
            )
        if field.data_type == "select" and spec["value_text"] not in field.options:
            _invalid("value_text", "S15: value_text must be one of the field's options.")
        if field.data_type == "date":
            spec["value_date"] = _day("value_date", spec["value_date"])
        if field.data_type == "number":
            spec["value_number"] = Decimal(spec["value_number"])
        elif spec.get("value_unit") is not None:
            _invalid("value_unit", "value_unit is only valid for a number.")
        existing = await session.scalar(
            visibility.visible(principal, ProductFieldValue).where(
                ProductFieldValue.product_id == product.id, ProductFieldValue.field_id == key
            )
        )
        if existing is None:
            spec.update(product_id=product.id, field_id=key, data_type=field.data_type)
        _, write = await _save(session, principal, ProductFieldValue, existing, spec)
        if write:
            writes.append(write)
    return writes


async def write(
    session: AsyncSession, principal: Principal, payload: schema.Input, key: UUID | None = None
):
    """One REST operation. The gate precedes even the read of the row being edited."""
    actor = audit_log.rest_actor(principal)
    await acquire_write_gate(session, tenant_id=principal.tenant_id)
    model = _TABLES[type(payload)]
    if isinstance(payload, schema.Edit) != (key is not None):
        raise ValueError("Only an edit takes a record id")
    row = await _one(session, principal, model, key) if key else None
    values = payload.model_dump(exclude_unset=True)
    reason = values.pop("reason", None)
    specs = values.pop("specifications", [])
    for fields in (values, *specs):
        for field, value in fields.items():
            if value == "":
                fields[field] = None
    for field in _REQUIRED.intersection(values):
        if values[field] is None:
            _invalid(field, f"{field} cannot be blank or null.")
    _check_rename(payload)
    await _prepare(session, principal, model, row, values)
    correction = row is not None and any(
        getattr(row, field) is not None and getattr(row, field) != values[field]
        for field in _IDENTITY.intersection(values)
    )
    if "rename" in values:
        values["name"] = values.pop("rename")
    if "archived" in values:
        archived = values.pop("archived")
        if archived != (row.archived_at is not None):
            values["archived_at"] = datetime.now(UTC) if archived else None
    row, change = await _save(session, principal, model, row, values)
    if model is Person and (key is None or {"membership_id", "archived_at"}.intersection(values)):
        if await tenancy.memberships_without_a_person(
            session, principal.tenant_id, principal=principal
        ):
            field = "membership_id" if "membership_id" in values else "archived"
            raise ConflictError(
                f"S12: {field} must leave every membership linked to an active person.",
                code=error_codes.RECORD_CONFLICT,
                params={"field": field},
            )
    operation_id = uuid4()
    writes = [change] if change else []
    if correction:
        writes.append(
            await audit_log.amended(session, change, operation_id=operation_id, reason=reason)
        )
    if specs:
        writes.extend(await _specifications(session, principal, row, specs))
    if writes:
        await audit_log.record(session, actor, *writes, operation_id=operation_id)
    result = (await _products(session, principal, [row]))[0] if model is Product else row
    await session.commit()
    return result
