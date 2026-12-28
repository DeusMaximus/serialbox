"""Rule 11. Start every inventory read, including link resolution, here."""

from sqlalchemy import select

from app import error_codes
from app.auth.principal import Principal, Scope
from app.exceptions import ForbiddenError
from app.models import Role

ARCHIVED_STAGES = frozenset({"retired", "disposed"})


def can_read_costs(principal: Principal) -> bool:
    """Never expose even the presence of a receipt to a user with item access."""
    return principal.role == Role.ADMINISTRATOR and principal.has_scope(Scope.READ)


def visible(principal: Principal, model):
    """A SELECT restricted to the caller's membership. Archive state is a list
    filter, never a barrier to reading the history behind a link."""
    if (
        principal.role != Role.ADMINISTRATOR
        or principal.principal_id is None
        or principal.tenant_id is None
        or not principal.has_scope(Scope.READ)
    ):
        raise ForbiddenError("Inventory read access is required.", code=error_codes.AUTH_FORBIDDEN)
    return select(model).where(model.tenant_id == principal.tenant_id)
