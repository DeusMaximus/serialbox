"""Receipts and amendments. The caller owns the operation and transaction."""

from collections import defaultdict
from dataclasses import dataclass

from app import error_codes
from app.exceptions import ConflictError, NotFoundError
from app.models import (
    VOCABULARIES,
    Acquisition,
    Item,
    Party,
    TenantSettings,
)
from app.models import (
    AcquisitionLine as Line,
)
from app.models import (
    AcquisitionLineItem as Share,
)
from app.refusals import ACQUISITION_RULES as RULES
from app.schemas import acquisitions as schema
from app.schemas.records import Page
from app.services import audit_log, items, money, visibility
from app.services.operations import Dates, Operation
from app.services.records import _invalid, _missing, _one


async def page(session, principal, offset, limit):
    query = (
        visibility.visible(principal, Acquisition)
        .order_by(
            Acquisition.acquired_on.desc().nulls_last(),
            Acquisition.acquired_on_latest.desc().nulls_last(),
            Acquisition.id,
        )
        .offset(offset)
        .limit(limit + 1)
    )
    rows = (await session.scalars(query)).all()
    return Page[schema.Header](
        items=rows[:limit], offset=offset, limit=limit, has_more=len(rows) > limit
    )


async def reference(session, principal):
    """The code a new snapshot must be in, for whoever may read receipts (#265)."""
    settings = await session.scalar(visibility.visible(principal, TenantSettings))
    code = settings.reference_currency if settings is not None else None
    return schema.ReferenceCurrency(reference_currency=code, supported=money.supported(code))


async def _lines(session, principal, receipt):
    lines = (
        await session.scalars(
            visibility.visible(principal, Line)
            .where(Line.acquisition_id == receipt.id)
            .order_by(Line.position)
            .execution_options(populate_existing=True)
        )
    ).all()
    by_line = defaultdict(list)
    for share in await session.scalars(
        visibility.visible(principal, Share)
        .where(Share.line_id.in_([line.id for line in lines]))
        .order_by(Share.id)
        .execution_options(populate_existing=True)
    ):
        by_line[share.line_id].append(share)
    return [(line, by_line[line.id]) for line in lines]


def _line_view(line, shares, code):
    remaining = None
    if line.kind == "item" and line.amount_minor is not None:
        remaining = line.amount_minor - sum(
            s.allocated_minor for s in shares if s.allocated_minor is not None
        )
    return schema.Line(
        id=line.id,
        position=line.position,
        kind=line.kind,
        description=line.description,
        amount_minor=line.amount_minor,
        amount=money.render(line.amount_minor, code),
        snapshot=money.amount(line.ref_minor, line.ref_currency)
        if line.ref_minor is not None
        else None,
        unallocated_minor=remaining,
        unallocated=money.render(remaining, code),
        shares=[
            schema.Share(
                id=s.id,
                item_id=s.item_id,
                allocated_minor=s.allocated_minor,
                allocated=money.render(s.allocated_minor, code),
            )
            for s in shares
        ],
    )


async def read(session, principal, key):
    receipt = await _one(session, principal, Acquisition, key)
    rows = await _lines(session, principal, receipt)
    return schema.Acquisition(
        **schema.Header.model_validate(receipt).model_dump(),
        lines=[_line_view(line, shares, receipt.currency) for line, shares in rows],
    )


async def _header(op, payload, row=None):
    values = payload.model_dump(exclude={"lines", "add_lines", "reason"}, exclude_unset=True)
    if "kind" in values and values["kind"] not in ("purchase", "gift", "trade"):
        _invalid("kind", "Choose a purchase, gift or trade.")
    for field, vocab in (("seller_type", "seller_type"), ("condition", "acquisition_condition")):
        if field in values and values[field] not in VOCABULARIES[vocab]:
            _invalid(field, f"Choose a recognised acquisition {field}.")
    if "acquired_on" in values or "acquired_on_latest" in values:
        # A range has an independent upper bound. Only a single day should
        # follow the lower bound automatically when the day changes.
        if row is not None and row.acquired_precision == "approximate":
            values.setdefault("acquired_on_latest", row.acquired_on_latest.isoformat())
        dates = Dates.take(values, "acquired_on")
        values.update(
            acquired_on=dates.earliest,
            acquired_on_latest=dates.latest,
            acquired_precision=dates.precision,
        )
    for field in ("seller_party_id", "marketplace_party_id"):
        if values.get(field) and (row is None or values[field] != getattr(row, field)):
            await _one(op.session, op.principal, Party, values[field], field, current=True)
    for field in ("order_reference", "notes"):
        if field in values:
            values[field] = values[field] or None
    if "currency" in values:
        values["currency"] = money.currency(values["currency"])
    return values


@dataclass(frozen=True)
class _Currencies:
    code: str
    reference: str
    previous: str | None

    @property
    def changed(self):
        return self.previous is not None and self.previous != self.code

    def parse(self, payload, field, old):
        if payload is not None and field in payload.model_fields_set:
            return money.parse(getattr(payload, field), self.code, field)
        if self.changed and old is not None:
            _invalid(field, "Re-enter each known amount and share when correcting currency.")
        return old


async def _currencies(op, code, previous=None):
    settings = await op.session.scalar(op.visible(TenantSettings))
    if settings is None or not settings.reference_currency:
        _invalid("reference_currency", RULES["reference"])
    return _Currencies(code, settings.reference_currency, previous)


def _line_values(currencies, payload, line=None):
    supplied = payload.model_fields_set if payload else set()
    kind = payload.kind if "kind" in supplied else line.kind
    if kind not in VOCABULARIES["acquisition_line_kind"]:
        _invalid("kind", "Choose a recognised line kind.")
    old = line.amount_minor if line else None
    amount = currencies.parse(payload, "amount", old)
    if amount is None and kind not in ("item", "coverage"):
        _invalid("amount", "Shipping, discount and untracked lines need an amount.")
    values = dict(kind=kind, amount_minor=amount)
    if "description" in supplied:
        values["description"] = payload.description or None
    # An omitted snapshot survives unrelated edits, including after a settings change.
    if "snapshot" in supplied or currencies.changed or amount != old:
        snapshot = payload.snapshot if payload else None
        values.update(ref_minor=None, ref_currency=None)
        if snapshot is not None:
            ref = money.currency(snapshot.currency, "snapshot")
            if ref == currencies.code:
                _invalid("snapshot", RULES["snapshot"])
            if ref != currencies.reference:
                _invalid("snapshot", "Use the current reference currency for a new snapshot.")
            if amount is None:
                _invalid("snapshot", "A snapshot requires a known amount.")
            converted = money.parse(snapshot.amount, ref, "snapshot")
            if amount == 0 and converted != 0:
                _invalid("snapshot", "A zero amount requires a zero snapshot.")
            values.update(ref_minor=converted, ref_currency=ref)
    return values


def _check_lines(kinds):
    if len(kinds) > 100:
        _invalid("add_lines", "A receipt can have at most 100 lines.")
    if kinds.count("untracked") > 1:
        _invalid("kind", "An acquisition has at most one untracked line.")


def _check_shares(values, allocations):
    if (values["kind"] == "item") != bool(allocations):
        _invalid("shares", RULES["funding"])
    amount = values["amount_minor"]
    explicit = [a for a in allocations if a is not None]
    if explicit and (amount is None or sum(explicit) > amount):
        _invalid("allocated", RULES["shares"])
    if len(allocations) == 1 and allocations[0] != amount:
        _invalid("allocated", "A single item takes the whole line.")


def _fundable(item):
    if item.form == "assembly":
        _invalid("item_id", RULES["assembly"])


async def _existing_target(op, reference, *, current=None, claimed=()):
    if reference is None:
        _invalid("item_id", "item_id cannot be cleared.")
    try:
        item = await items.resolve(op.session, op.principal, reference)
    except NotFoundError:
        if current is None:
            raise
        _missing("item_id")
    _fundable(item)
    if item.id != current and (
        item.id in claimed
        or await op.session.scalar(op.visible(Share).where(Share.item_id == item.id))
    ):
        raise ConflictError(
            "An item can be funded only once.",
            code=error_codes.RECORD_CONFLICT,
            params={"field": "item_id"},
        )
    return item.id


async def _target(op, share):
    if (share.item_id is None) == (share.new_item is None):
        _invalid("item_id", "Supply exactly one of item_id and new_item.")
    if share.new_item is not None:
        _fundable(share.new_item)
        item = await items.create(op, share.new_item)
        return item.id
    return await _existing_target(op, share.item_id)


async def _append_lines(op, receipt, currencies, entries, last_position):
    extra = {"currency": currencies.code}
    for position, entry in enumerate(entries, last_position + 1):
        if position > 2**31 - 1:
            _invalid("add_lines", "The new position must fit a signed integer.")
        values = _line_values(currencies, entry)
        allocations = [currencies.parse(s, "allocated", None) for s in entry.shares]
        if len(entry.shares) == 1 and "allocated" not in entry.shares[0].model_fields_set:
            allocations[0] = values["amount_minor"]
        _check_shares(values, allocations)
        line = await op.insert(
            Line, image_extra=extra, acquisition_id=receipt.id, position=position, **values
        )
        for share, minor in zip(entry.shares, allocations, strict=True):
            item_id = await _target(op, share)
            await op.insert(
                Share, image_extra=extra, line_id=line.id, item_id=item_id, allocated_minor=minor
            )


async def create(op: Operation, payload: schema.NewAcquisition):
    header = await _header(op, payload)
    currencies = await _currencies(op, header["currency"])
    _check_lines([line.kind for line in payload.lines])
    receipt = await op.insert(Acquisition, **header)
    await _append_lines(op, receipt, currencies, payload.lines, 0)
    return await read(op.session, op.principal, receipt.id)


def _changes(edits, rows, field):
    by_id = {edit.id: edit for edit in edits}
    if len(by_id) != len(edits):
        _invalid(field, "Supply each correction target once.")
    if by_id.keys() - {row.id for row in rows}:
        _missing(field)
    return by_id


def _replaces_fact(field, old, new):
    if old is None or old == new:
        return False
    # Only vocabulary fields use a sentinel. A note can literally say "unknown".
    return not (field in ("seller_type", "condition", "acquired_precision") and old == "unknown")


async def _amend(op, row, reason, values, currencies=None):
    context = {}
    if currencies:
        context = dict(
            before_extra={"currency": currencies.previous},
            after_extra={"currency": currencies.code},
        )
    change = await op.update(row, **context, **values)
    # Compare the submitted facts and their currency, never bookkeeping like updated_at.
    if change and any(
        _replaces_fact(key, change.before[key], change.after[key])
        for key in values.keys() | {"currency"}
    ):
        op.writes.append(
            await audit_log.amended(
                op.session,
                change,
                operation_id=op.id,
                reason=reason,
                item_id=row.item_id if isinstance(row, Share) else None,
            )
        )


async def edit(op: Operation, key, payload: schema.EditAcquisition):
    receipt = await _one(op.session, op.principal, Acquisition, key)
    if receipt.kind in ("harvest", "warranty_replacement"):
        _invalid("kind", "This kind of acquisition cannot be corrected here.")
    header = await _header(op, payload, receipt)
    currencies = await _currencies(op, header.get("currency", receipt.currency), receipt.currency)
    rows = await _lines(op.session, op.principal, receipt)
    edits = _changes(payload.lines, [line for line, _ in rows], "lines")
    last_position = rows[-1][0].position if rows else 0
    # Release the partial unique key before making another line untracked.
    rows.sort(key=lambda pair: pair[0].kind != "untracked")
    prepared = []
    # Resolve against the original funding rows, before any amendment releases
    # a key. Two proposed targets may also name the same loose item by tag and id.
    targets = {}
    claimed = set()
    for line, shares in rows:
        entry = edits.get(line.id)
        values = _line_values(currencies, entry, line)
        changes = _changes(entry.shares if entry else [], shares, "shares")
        allocations = [
            currencies.parse(changes.get(s.id), "allocated", s.allocated_minor) for s in shares
        ]
        _check_shares(values, allocations)
        for share in shares:
            change = changes.get(share.id)
            if change and "item_id" in change.model_fields_set:
                target = await _existing_target(
                    op, change.item_id, current=share.item_id, claimed=claimed
                )
                targets[share.id] = target
                claimed.add(target)
            else:
                _fundable(await _one(op.session, op.principal, Item, share.item_id))
        prepared.append((line, values, shares, allocations))
    _check_lines(
        [values["kind"] for _, values, _, _ in prepared] + [line.kind for line in payload.add_lines]
    )
    await _amend(op, receipt, payload.reason, header)
    for line, values, shares, allocations in prepared:
        await _amend(op, line, payload.reason, values, currencies)
        for share, minor in zip(shares, allocations, strict=True):
            facts = dict(allocated_minor=minor, item_id=targets.get(share.id, share.item_id))
            await _amend(op, share, payload.reason, facts, currencies)
    await _append_lines(op, receipt, currencies, payload.add_lines, last_position)
    return await read(op.session, op.principal, key)
