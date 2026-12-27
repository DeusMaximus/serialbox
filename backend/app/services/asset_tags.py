"""The tenant's tag ledger. All decisions about a new tag use the final item."""

import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func

from app import error_codes
from app.auth import Scope
from app.exceptions import ConflictError, ForbiddenError
from app.models import AssetTag, Section, TenantSettings
from app.refusals import ITEM_RULES
from app.schemas import items as schema
from app.services import visibility
from app.services.operations import Operation
from app.services.records import _invalid, _missing, _one
from app.services.text import refuse_unstorable_text

# Only canonical UUIDs are ids. In particular a 32-digit label stays a label.
_ID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


async def settings(session, principal):
    row = await session.scalar(
        visibility.visible(principal, TenantSettings).execution_options(populate_existing=True)
    )
    if row is None:
        _missing("asset_tag_settings")
    return row


async def read_settings(session, principal):
    row = await settings(session, principal)
    sections = await session.scalars(
        visibility.visible(principal, Section)
        .where(Section.archived_at.is_(None))
        .order_by(Section.sort_order, Section.id)
    )
    return schema.TagSettings.model_validate(
        {
            **vars(row),
            "sections": [
                dict(section_id=s.id, asset_tags_in_use=s.asset_tags_in_use) for s in sections
            ],
        }
    )


def _segment(value, field):
    if not value.isascii() or not value.isprintable() or "/" in value or "\\" in value:
        _invalid(field, ITEM_RULES[field])
    value = value.strip(" ")
    if value in (".", "..") or _ID.fullmatch(value):
        _invalid(field, f"{field} must be a single path segment distinct from a UUID.")
    return value


def _candidate(prefix, digits, number):
    if number >= 2**63 - 1:
        _invalid("asset_tag_next", "asset_tag_next has no room for the next number.")
    return prefix + str(number).zfill(digits)


async def configure(op: Operation, payload: schema.EditTags):
    if not op.principal.has_scope(Scope.ADMIN):
        raise ForbiddenError("Administrator access is required.", code=error_codes.AUTH_FORBIDDEN)
    values = payload.model_dump(exclude_unset=True, exclude={"section"})
    for key, value in values.items():
        if value is None:
            _invalid(key, f"{key} cannot be null.")
    if values.get("asset_tag_prefix"):
        values["asset_tag_prefix"] = _segment(values["asset_tag_prefix"], "asset_tag_prefix")
    config = await settings(op.session, op.principal)
    if {"asset_tag_prefix", "asset_tag_digits", "asset_tag_next"}.intersection(
        values
    ) or values.get("asset_tag_auto"):
        first = _candidate(
            values.get("asset_tag_prefix", config.asset_tag_prefix),
            values.get("asset_tag_digits", config.asset_tag_digits),
            values.get("asset_tag_next", config.asset_tag_next),
        )
        # Decimal digits cannot supply a hyphen. If the sequence ever spells a UUID,
        # its prefix already contains all four and only the last group can grow.
        if _ID.fullmatch(first.ljust(36, "0")):
            _invalid("asset_tag_prefix", "asset_tag_prefix must not generate a UUID.")
    await op.update(config, **values)
    if payload.section:
        section = await _one(
            op.session,
            op.principal,
            Section,
            payload.section.section_id,
            "section_id",
            current=True,
        )
        await op.update(section, asset_tags_in_use=payload.section.asset_tags_in_use)
    return await read_settings(op.session, op.principal)


def enabled(item, category, section, config):
    if category is not None and category.asset_tags_in_use is not None:
        return category.asset_tags_in_use
    if section.asset_tags_in_use is not None:
        return section.asset_tags_in_use
    return {
        "assembly": config.asset_tags_systems,
        "device": config.asset_tags_systems,
        "part": config.asset_tags_parts,
        "accessory": config.asset_tags_accessories,
        "expansion": config.asset_tags_expansions,
    }[item.form]


async def current(session, principal, item):
    return await session.scalar(
        visibility.visible(principal, AssetTag).where(
            AssetTag.item_id == item.id, AssetTag.state == "assigned"
        )
    )


async def _lookup(session, principal, tag):
    # Compare with the index's own folding, including for non-ASCII labels.
    return await session.scalar(
        visibility.visible(principal, AssetTag).where(func.lower(AssetTag.tag) == func.lower(tag))
    )


async def resolve(session, principal, reference: str | UUID, *, field="id"):
    if isinstance(reference, UUID):
        return reference
    if not reference.isascii():
        _missing(field)
    refuse_unstorable_text(field, reference)
    if _ID.fullmatch(reference):
        return UUID(reference)
    tag = await _lookup(session, principal, reference)
    if tag is None:
        _missing(field)
    if tag.state == "reserved":
        _conflict("asset_tag is held by a draft.")
    return tag.item_id


def _conflict(detail):
    raise ConflictError(detail, code=error_codes.RECORD_CONFLICT, params={"field": "asset_tag"})


async def assign(op: Operation, item, category, section, payload, *, creating):
    config = await settings(op.session, op.principal)
    allowed = enabled(item, category, section, config)
    explicit = "asset_tag" in payload.model_fields_set
    if not explicit and not (creating and allowed and config.asset_tag_auto):
        return
    old = await current(op.session, op.principal, item)
    if explicit:
        tag = _segment(payload.asset_tag, "asset_tag") if payload.asset_tag else None
        if not tag and old is None:
            return
        match = await _lookup(op.session, op.principal, tag) if tag else None
        if match and old and match.id == old.id:
            return
        if not allowed:
            _invalid("asset_tag", "asset_tag is read-only when this kind does not use tags.")
        if match:
            _conflict("asset_tag has already been assigned or reserved.")
    else:
        number = config.asset_tag_next
        while True:
            tag = _candidate(config.asset_tag_prefix, config.asset_tag_digits, number)
            tag = _segment(tag, "asset_tag")
            if not await _lookup(op.session, op.principal, tag):
                break
            number += 1
        await op.update(config, asset_tag_next=number + 1)
    if old:
        await op.update(old, state="retired", retired_at=datetime.now(UTC))
    if tag:
        await op.insert(
            AssetTag,
            item_id=item.id,
            tag=tag,
            state="assigned",
            origin="explicit" if explicit else "auto",
        )
