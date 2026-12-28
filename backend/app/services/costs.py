"""An item's own share. M1c adds lineage here."""

from app.models import Acquisition, AcquisitionLine, AcquisitionLineItem
from app.schemas.money import Cost
from app.services import money, visibility
from app.services.records import _one


async def own(session, principal, item) -> Cost:
    if item.form == "assembly":
        return Cost(reason="assembly")
    share = await session.scalar(
        visibility.visible(principal, AcquisitionLineItem)
        .where(AcquisitionLineItem.item_id == item.id)
        .execution_options(populate_existing=True)
    )
    if share is None:
        return Cost(reason="no_acquisition")
    line = await _one(session, principal, AcquisitionLine, share.line_id)
    receipt = await _one(session, principal, Acquisition, line.acquisition_id)
    origin = dict(acquisition_id=receipt.id, line_id=line.id, currency=receipt.currency)
    if line.amount_minor is None:
        return Cost(**origin, reason="unknown_line")
    minor = share.allocated_minor
    if minor is None:
        return Cost(**origin, reason="unknown_share")
    snapshot = None
    if line.ref_minor is not None:
        part = minor * line.ref_minor // line.amount_minor if line.amount_minor else 0
        snapshot = money.amount(part, line.ref_currency)
    return Cost(
        **origin,
        amount_minor=minor,
        amount=money.render(minor, receipt.currency),
        snapshot=snapshot,
    )
