"""An item's own share. M1c adds lineage here."""

from app.models import Acquisition, AcquisitionLine, AcquisitionLineItem
from app.schemas.money import Cost
from app.services import money, visibility


async def own_by_item(session, principal, items):
    """One visibility decision and one query for either a detail or a page."""
    if not visibility.can_read_costs(principal):
        return {}
    keys = [item.id for item in items if item.form != "assembly"]
    shares = {}
    if keys:
        lines = visibility.visible(principal, AcquisitionLine).subquery()
        receipts = visibility.visible(principal, Acquisition).subquery()
        query = (
            visibility.visible(principal, AcquisitionLineItem)
            .join(lines, lines.c.id == AcquisitionLineItem.line_id)
            .join(receipts, receipts.c.id == lines.c.acquisition_id)
            .where(AcquisitionLineItem.item_id.in_(keys))
            .with_only_columns(
                AcquisitionLineItem.item_id,
                AcquisitionLineItem.allocated_minor,
                lines.c.id.label("line_id"),
                lines.c.amount_minor,
                lines.c.ref_minor,
                lines.c.ref_currency,
                receipts.c.id.label("acquisition_id"),
                receipts.c.currency,
            )
        )
        shares = {row.item_id: row for row in await session.execute(query)}
    return {item.id: _own(item, shares.get(item.id)) for item in items}


def _own(item, share) -> Cost:
    if item.form == "assembly":
        return Cost(reason="assembly")
    if share is None:
        return Cost(reason="no_acquisition")
    origin = dict(
        acquisition_id=share.acquisition_id, line_id=share.line_id, currency=share.currency
    )
    if share.amount_minor is None:
        return Cost(**origin, reason="unknown_line")
    minor = share.allocated_minor
    if minor is None:
        return Cost(**origin, reason="unknown_share")
    snapshot = None
    if share.ref_minor is not None:
        part = minor * share.ref_minor // share.amount_minor if share.amount_minor else 0
        snapshot = money.amount(part, share.ref_currency)
    return Cost(
        **origin,
        amount_minor=minor,
        amount=money.render(minor, share.currency),
        snapshot=snapshot,
    )
