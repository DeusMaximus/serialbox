import enum

from sqlalchemy import Enum as SAEnum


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


def text_enum(enum_cls: type[enum.StrEnum], name: str) -> SAEnum:
    """Text column + CHECK constraint instead of a native Postgres enum, so future
    taxonomy changes are a data migration rather than an ALTER TYPE dance (rule 19)."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda e: [m.value for m in e],
        length=20,
    )
