import enum

from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator


class DateStyle(enum.StrEnum):
    """How the browser renders dates. `locale` defers to the locale's own
    convention; the rest are the `Intl.DateTimeFormat` dateStyle values, so the
    setting maps straight onto the formatter that consumes it."""

    LOCALE = "locale"
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"
    FULL = "full"


class HourCycle(enum.StrEnum):
    """12- or 24-hour clock. `locale` defers to the locale;
    `h12` and `h23` are the two `Intl.DateTimeFormat` hourCycle values in real-world
    use (h11 and h24 exist in CLDR but no region defaults to them)."""

    LOCALE = "locale"
    H12 = "h12"
    H23 = "h23"


class AuthMode(enum.StrEnum):
    """The credential regime the instance runs in — the operator's `AUTH_MODE`.
    Stamped on every browser session at mint, because a session is authority
    only in the mode that minted it: the resolver refuses one presented under
    the other mode, and a start in a new mode revokes them all."""

    LOCAL = "local"
    OIDC = "oidc"


class Role(enum.StrEnum):
    """The role a principal holds in a tenant, through its membership (brief →
    *Users and permissions*, *Tenancy readiness*). "Administrator" is a role,
    never a singleton account: a second administrator is a row, not a rewrite.
    What a `user` may do is M3's; until then the role grants no scope at all
    (`app.auth.principal.ROLE_SCOPES`), so a user membership fails closed."""

    ADMINISTRATOR = "administrator"
    USER = "user"


class TextEnum(TypeDecorator):
    """A vocabulary column read and written as a Python `StrEnum`: `text` in the
    database, never a native Postgres enum (rule 19). The column's values are held by
    the check constraint `one_of` builds (`app/models/vocabularies.py`), which the
    model declares beside it, so the list a vocabulary allows is stated once per
    table and is the list in `docs/schema.md` → *Appendix A*."""

    impl = Text
    cache_ok = True

    def __init__(self, enum_cls: type[enum.StrEnum]) -> None:
        super().__init__()
        self.enum_cls = enum_cls

    def process_bind_param(self, value, dialect):
        return None if value is None else self.enum_cls(value).value

    def process_result_value(self, value, dialect):
        return None if value is None else self.enum_cls(value)
