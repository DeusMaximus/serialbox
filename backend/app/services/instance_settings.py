"""Instance settings: one row, one reader path, one writer path.

Every surface that needs a setting — REST, MCP, the browser via either, and later
the CSV importer — reads the singleton row through here, so a change lands
everywhere at once. Which settings are instance-scoped and which tenant-scoped is
*Schema design*'s call (#3); see `app/models/settings.py` for what the template
carries.

The validators are module-level functions raising plain ``ValueError`` on
purpose: when the importer arrives it is a third writer (rule 16), and its cell
parsers call the same predicates this service does. What the writers share is the
validation, never the mutation path.
"""

import re

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app import error_codes
from app.auth.principal import Principal
from app.exceptions import InvalidInputError
from app.models.enums import DateStyle, HourCycle
from app.models.settings import SINGLETON_ROW_ID, InstanceSettings
from app.schemas.settings import InstanceSettingsUpdate
from app.services import audit
from app.services.write_gate import acquire_write_gate

#: Interface languages this build can actually render. `en-AU` is the canonical
#: source catalogue; additional catalogues arrive through reviewed PRs and extend
#: this tuple when they meet the coverage bar. A membership test, not a shape
#: test: an unknown language is an interface nothing can display.
#:
#: The catalogues themselves live in `frontend/src/i18n/`, registered in
#: `manifest.json` there; `backend/tests/test_settings.py` asserts this tuple
#: equals that manifest's enabled tags, so enabling a language is one PR
#: touching both.
SUPPORTED_INTERFACE_LANGUAGES: tuple[str, ...] = ("en-AU",)

#: What a fresh instance's row holds, seeded by the migration.
DEFAULTS: dict[str, str] = {
    "interface_language": "en-AU",
    "date_style": DateStyle.LOCALE.value,
    "hour_cycle": HourCycle.LOCALE.value,
}

# language(-Script)?(-REGION)?(-variant)* — the shape `Intl` formatters consume
# (UTS 35 unicode_language_id), which is narrower than raw BCP 47 in two ways
# that matter (upstream PR #159 review, P3-2): the language subtag is 2–3 letters or a
# registered 5–8 (four-letter tags are reserved and `Intl` throws on them), and
# a variant may appear once — the duplicate check lives below, since a regex
# can't see it. Extension and private-use subtags (-u-…, -x-…) are refused:
# `-u-hc-` and `-u-ca-` would smuggle in a second hour-cycle or calendar setting
# that fights the explicit columns beside this one.
_LOCALE_RE = re.compile(
    r"^(?P<language>[A-Za-z]{2,3}|[A-Za-z]{5,8})"
    r"(?:-(?P<script>[A-Za-z]{4}))?"
    r"(?:-(?P<region>[A-Za-z]{2}|[0-9]{3}))?"
    r"(?P<variants>(?:-(?:[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*)$"
)


def canonical_locale(raw: str) -> str:
    """A well-formed BCP 47 tag in canonical casing, or a ValueError.

    `en-au`, `EN-AU` and `en-AU` are one locale; storing whichever casing was
    typed would make the same setting diff against itself in an import preview.
    """
    value = raw.strip()
    match = _LOCALE_RE.fullmatch(value)
    if match is None:
        raise ValueError(
            "not a locale tag — use a BCP 47 tag like en-AU, ja or zh-Hans-TW "
            "(extension subtags such as -u-… aren't accepted here)"
        )
    parts = [match["language"].lower()]
    if match["script"]:
        parts.append(match["script"].capitalize())
    if match["region"]:
        parts.append(match["region"].upper())
    if match["variants"]:
        variants = [part.lower() for part in match["variants"].strip("-").split("-")]
        if len(set(variants)) != len(variants):
            # BCP 47 forbids a repeated variant and `Intl` throws on one — a
            # stored tag the formatter refuses is not a formatting preference.
            raise ValueError("the tag repeats a variant subtag — each may appear once")
        # Sorted because that is UTS 35's canonical order — `Intl` sorts them, the
        # order carries no meaning, and 'sl-rozaj-biske' / 'sl-biske-rozaj' must
        # not be storable as two different settings.
        parts.extend(sorted(variants))
    return "-".join(parts)


def validate_interface_language(raw: str) -> str:
    value = canonical_locale(raw)
    if value not in SUPPORTED_INTERFACE_LANGUAGES:
        supported = ", ".join(SUPPORTED_INTERFACE_LANGUAGES)
        raise ValueError(f"not an interface language this build ships — currently: {supported}")
    return value


#: Field -> canonicaliser, for the string fields. The two enum fields are typed
#: as their StrEnum in the schema, so membership is already settled before a
#: value reaches the row.
_VALIDATORS = {
    "interface_language": validate_interface_language,
}

_MISSING_ROW = (
    "the instance_settings row is missing — migrations create it; run `alembic upgrade head`"
)


async def get_instance_settings(session: AsyncSession) -> InstanceSettings:
    row = await session.get(InstanceSettings, SINGLETON_ROW_ID)
    if row is None:
        # Deployment breakage, not client error: a 500 is the honest status.
        raise RuntimeError(_MISSING_ROW)
    return row


async def update_instance_settings(
    session: AsyncSession,
    data: InstanceSettingsUpdate,
    *,
    principal: Principal | None = None,
    request: Request | None = None,
) -> InstanceSettings:
    """Apply the supplied fields to the singleton row.

    Gate before the locked read (rule 18), and the row itself `FOR UPDATE`:
    two concurrent PATCHes serialize, and the second works from what
    the first committed rather than overwriting it with a stale copy.

    Audited in the same transaction (rule 17): who changed it — the principal,
    its credential and its tenant — and which fields, the names only. A PATCH
    that changes nothing writes nothing and records nothing.
    """
    await acquire_write_gate(session)
    row = await session.get(InstanceSettings, SINGLETON_ROW_ID, with_for_update=True)
    if row is None:
        raise RuntimeError(_MISSING_ROW)
    changed: list[str] = []
    for field in data.model_fields_set:
        value = getattr(data, field)
        if value is None:
            # Nothing here is nullable; an explicit null is an instruction the
            # row cannot hold, not shorthand for "reset" or "leave alone".
            raise InvalidInputError(
                f"{field} can't be cleared — every instance setting always has a value. "
                "Leave the field out to keep the current one.",
                code=error_codes.SETTINGS_FIELD_REQUIRED,
                params={"field": field},
            )
        validator = _VALIDATORS.get(field)
        if validator is not None:
            try:
                value = validator(value)
            except ValueError as exc:
                # The validator's words name the rule, never the value (rule 20).
                raise InvalidInputError(
                    f"{field}: {exc}",
                    code=error_codes.SETTINGS_VALUE_INVALID,
                    params={"field": field},
                ) from exc
        if getattr(row, field) != value:
            changed.append(field)
        setattr(row, field, value)
    if changed:
        await audit.record_event(
            session,
            audit.SETTINGS_UPDATED,
            principal=principal,
            request=request,
            target="/settings",
            detail="fields=" + ",".join(sorted(changed)),
        )
    await session.flush()
    # The UPDATE's server-side onupdate expires `updated_at`; load it here, while
    # we can still await, or response serialization trips a sync lazy-load.
    await session.refresh(row)
    await session.commit()
    return row
