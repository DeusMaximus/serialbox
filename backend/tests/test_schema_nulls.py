"""The null case of every check that compares a nullable column (#20; rule 19).

`docs/schema.md` → *Nulls*: a check passes when it evaluates to unknown, so every check
is one of three kinds (cannot be unknown, unknown on purpose, made total), and the rule
map asks for the null case of each in the matrix, with the outcome its kind gives.
`test_schema_vocabularies.py` drives it for every vocabulary column and
`test_schema_dated_facts.py` for every dated fact's shape. This file drives it for the
other checks: every check a table section names with an expression.

The expected outcome is not written here. It is the document's own expression for the
check, evaluated by Postgres over the probe's row in a scratch copy of the table that
has no constraints, so the kind follows from what the document says: unknown means
accepted, false means refused. Because one row can break two checks, the expected
refusal is the first check, in name order (the order Postgres evaluates them in), that
the document's expressions for that table say is false; and the probe is written to the
real table, which must refuse by exactly that name or accept.

`BASES` is a literal: for each check, the rows (overrides of a valid row) whose
nullable columns the probes null one at a time and then all together. A column that
is part of a pair or a dated fact takes its partner with it (`PARTNERS`), unless the
check under test compares the partner too. A test holds `BASES` to both the document
and the catalog, so a new check cannot arrive without its null case. Each check's run
asserts that every nullable column the check compares was nulled from a value, and
that at least one probe with it null speaks for this check: the row is accepted, or
refused by this check's own name. A column with a partner is also nulled alone, so a
check that is made total is driven where it is the first to refuse: a known
precision with a missing date, which its shape check would refuse after it.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests import schema_doc as doc
from tests.db_rows import CHECK, Rows, database

pytestmark = pytest.mark.anyio

Overrides = dict[str, Any] | Callable[[Rows], Awaitable[dict[str, Any]]]

D1, D2 = date(2025, 2, 12), date(2026, 2, 12)
NOW = datetime(2026, 11, 22, 3, 0, tzinfo=UTC)


async def _id(rows: Rows, table: str, **kw: Any) -> uuid.UUID:
    return (await rows.add(table, **kw))["id"]


def closed(table: str) -> Overrides:
    """An interval row closed by a second event of its own item."""

    async def build(rows: Rows) -> dict:
        form = {"role_periods": "device"}.get(table, "part")
        item_id = await _id(rows, "items", form=form)
        if table == "links":
            return {
                "from_item_id": item_id,
                "opened_event_id": (await rows.event(item_id))["id"],
                "closed_event_id": (await rows.event(item_id))["id"],
            }
        return {
            "item_id": item_id,
            "opened_event_id": (await rows.event(item_id))["id"],
            "closed_event_id": (await rows.event(item_id))["id"],
        }

    return build


def target(table: str, column: str, target_table: str, others: tuple[str, ...]) -> Overrides:
    """A row of `table` that points at one `target_table` row through `column`, and at
    nothing through the other target columns."""

    async def build(rows: Rows) -> dict:
        out: dict[str, Any] = {c: None for c in others}
        if target_table == "case_entries":
            case_id = await _id(rows, "cases")
            out[column] = await _id(rows, target_table, case_id=case_id)
        else:
            out[column] = await _id(rows, target_table)
        return out

    return build


def _targets(table: str, columns: dict[str, str]) -> list[Overrides]:
    return [target(table, c, t, tuple(columns)) for c, t in columns.items()]


async def _principal(rows: Rows) -> uuid.UUID:
    return await _id(rows, "principal")


async def _another_item(rows: Rows) -> dict:
    return {"system_item_id": await _id(rows, "items")}


async def _failure_event(rows: Rows) -> dict:
    item_id = await _id(rows, "items")
    return {"item_id": item_id, "failure_event_id": (await rows.event(item_id))["id"]}


async def _section_change(rows: Rows) -> dict:
    return {
        "type": "section_changed",
        "notes": None,
        "from_section_id": (await rows.section())["id"],
        "to_section_id": await _id(rows, "sections"),
    }


async def _ports(rows: Rows) -> dict:
    from_id = await _id(rows, "items", form="expansion")
    to_id = await _id(rows, "items", form="device")
    return {
        "type": "attached_to",
        "from_item_id": from_id,
        "to_item_id": to_id,
        "from_slot_id": await _id(rows, "item_slots", item_id=from_id),
        "to_slot_id": await _id(rows, "item_slots", item_id=to_id),
    }


async def _replacement(rows: Rows) -> dict:
    return {"kind": "warranty_replacement", "claim_id": await _id(rows, "claims")}


async def _place_parent(rows: Rows) -> dict:
    return {"parent_id": await _id(rows, "places")}


async def _item_correction(rows: Rows) -> dict:
    item_id = await _id(rows, "items")
    return {"entity_type": "items", "entity_id": item_id, "item_id": item_id}


async def _confirmed_changeset(rows: Rows) -> dict:
    return {
        "status": "confirmed",
        "confirmed_at": NOW,
        "result": {},
        "confirmed_by_principal_id": await _principal(rows),
    }


async def _reserved_tag(rows: Rows) -> dict:
    return {
        "state": "reserved",
        "item_id": None,
        "changeset_id": await _id(rows, "changesets"),
        "changeset_local_id": "t1",
    }


async def _acknowledged(rows: Rows) -> dict:
    return {"acknowledged_at": NOW, "acknowledged_by_principal_id": await _principal(rows)}


async def _who(rows: Rows) -> dict:
    return {
        "principal_id": await _principal(rows),
        "credential_kind": "session",
        "credential_id": uuid.uuid4(),
    }


async def _host_who(rows: Rows) -> dict:
    """A host-side write that names a principal: the row the check exists to refuse."""
    return {**await _who(rows), "source": "host"}


async def _secondary_place(rows: Rows) -> dict:
    return {"place_id": await _id(rows, "places")}


async def _template_limit(rows: Rows) -> dict:
    return {"template_id": await _id(rows, "coverage_templates"), "coverage_id": None}


async def _assignee_place(rows: Rows) -> dict:
    return {"place_id": await _id(rows, "places"), "person_id": None}


async def _product_and_serial(rows: Rows) -> dict:
    return {"product_id": await _id(rows, "products"), "serial": "SN-0001"}


def _exact(fact: str, on: date) -> dict[str, Any]:
    lower = "occurred_at" if fact == "occurred" else f"{fact}_on"
    return {lower: on, f"{lower}_latest": on, f"{fact}_precision": "exact"}


LINKED = {
    "storage": "linked",
    "filename": None,
    "media_type": None,
    "byte_size": None,
    "sha256": None,
    "external_source": "paperless",
    "external_id": "27",
}
LINE_REF = {"amount_minor": 1500, "ref_minor": 900, "ref_currency": "USD"}
LINE_ZERO = {"amount_minor": 0, "ref_minor": 0, "ref_currency": "USD"}
COST_REF = {"amount_minor": 1200, "ref_minor": 800, "ref_currency": "USD"}
COST_ZERO = {"amount_minor": 0, "ref_minor": 0, "ref_currency": "USD"}
PROCEEDS = {"proceeds_minor": 5000, "proceeds_currency": "AUD"}
PROCEEDS_REF = {**PROCEEDS, "proceeds_ref_minor": 3000, "proceeds_ref_currency": "USD"}
PROCEEDS_ZERO = {
    "proceeds_minor": 0,
    "proceeds_currency": "AUD",
    "proceeds_ref_minor": 0,
    "proceeds_ref_currency": "USD",
}
SUCCEEDED = {"status": "succeeded", "finished_at": NOW, "size_bytes": 4096}
CALCULATED = {
    **_exact("starts", D1),
    **_exact("ends", D2),
    "duration_months": 12,
    "end_basis": "calculated",
}
UPDATE = {"action": "update", "before": {"name": "old"}, "after": {"name": "new"}}
IN_A_CHANGESET = {"changeset_id": uuid.uuid4(), "changeset_status": "confirmed"}
ATTACHMENT_TARGETS = {
    "item_id": "items",
    "product_id": "products",
    "acquisition_id": "acquisitions",
    "coverage_id": "coverages",
    "case_id": "cases",
    "case_entry_id": "case_entries",
}
REFERENCE_TARGETS = {
    "item_id": "items",
    "product_id": "products",
    "place_id": "places",
    "person_id": "people",
    "acquisition_id": "acquisitions",
}

#: check -> the rows its probes start from, as overrides of a valid row of its table.
#: The table's default valid row is always one of them.
BASES: dict[str, list[Overrides]] = {
    "ck_acquisition_line_items_allocated_non_negative": [{"allocated_minor": 900}],
    "ck_acquisition_lines_amount_known_unless_item_or_coverage": [
        {"kind": "shipping", "amount_minor": 1500},
        {"kind": "item", "amount_minor": 1500},
    ],
    "ck_acquisition_lines_amount_non_negative": [LINE_REF],
    "ck_acquisition_lines_ref_currency_code": [LINE_REF],
    "ck_acquisition_lines_ref_needs_amount": [LINE_REF],
    "ck_acquisition_lines_ref_pair": [LINE_REF],
    "ck_acquisition_lines_ref_zero_when_amount_zero": [LINE_REF, LINE_ZERO],
    "ck_acquisitions_claim_for_replacement": [_replacement],
    "ck_alert_states_acknowledged_pair": [_acknowledged],
    "ck_alert_states_subject_pair": [{"subject_type": "item", "subject_id": uuid.uuid4()}],
    "ck_asset_tags_reserved_by_changeset": [_reserved_tag],
    "ck_asset_tags_reserved_has_no_item": [{}],
    "ck_asset_tags_reserved_local_id": [_reserved_tag],
    "ck_asset_tags_retired_has_time": [{"state": "retired", "retired_at": NOW}],
    "ck_assignments_closed_by_another_event": [closed("assignments")],
    "ck_assignments_one_assignee": [_assignee_place],
    "ck_assignments_secondary_is_a_person": [{"kind": "secondary"}],
    "ck_attachment_links_one_target": _targets("attachment_links", ATTACHMENT_TARGETS),
    "ck_attachments_byte_size_non_negative": [LINKED],
    "ck_attachments_linked_shape": [LINKED],
    "ck_attachments_sha256_shape": [LINKED],
    "ck_attachments_stored_has_name": [LINKED],
    "ck_attachments_stored_shape": [LINKED],
    "ck_audit_log_changeset_status_confirmed": [IN_A_CHANGESET],
    "ck_audit_log_changeset_status_pair": [IN_A_CHANGESET],
    "ck_audit_log_create_has_no_before": [UPDATE],
    "ck_audit_log_delete_has_no_after": [{"action": "delete", "before": {"name": "old"}}],
    "ck_audit_log_host_has_no_principal": [_who, _host_who],
    "ck_audit_log_no_draft_images": [UPDATE, IN_A_CHANGESET],
    "ck_audit_log_update_has_both_images": [UPDATE],
    "ck_audit_log_who_is_whole": [_who],
    "ck_backup_runs_finished_not_before_started": [SUCCEEDED],
    "ck_backup_runs_finished_when_done": [SUCCEEDED],
    "ck_backup_runs_no_error_when_succeeded": [
        {"status": "failed", "finished_at": NOW, "error": "The target was full."}
    ],
    "ck_backup_runs_size_non_negative": [SUCCEEDED],
    "ck_backup_runs_size_when_succeeded": [SUCCEEDED],
    "ck_case_costs_amount_non_negative": [COST_REF],
    "ck_case_costs_currency_code": [COST_REF],
    "ck_case_costs_ref_in_another_currency": [COST_REF],
    "ck_case_costs_ref_needs_amount": [COST_REF],
    "ck_case_costs_ref_pair": [COST_REF],
    "ck_case_costs_ref_zero_when_amount_zero": [COST_REF, COST_ZERO],
    "ck_cases_failure_event_for_failure": [_failure_event],
    "ck_cases_resolved_not_before_symptoms": [
        {"status": "resolved", **_exact("first_symptoms", D1), **_exact("resolved", D2)}
    ],
    "ck_cases_system_is_another_item": [_another_item],
    "ck_changesets_confirmed_fields": [_confirmed_changeset],
    "ck_corrections_item_is_itself": [_item_correction],
    "ck_corrections_removed_has_no_after": [{}],
    "ck_claims_outcome_when_resolved": [{"status": "resolved", "outcome": "replaced"}],
    "ck_coverage_templates_duration_positive": [{"duration_months": 12}],
    "ck_coverage_usage_limits_one_owner": [_template_limit],
    "ck_coverages_basis_when_end_known": [{**_exact("ends", D2), "end_basis": "recorded"}],
    "ck_coverages_calculated_matches_inputs": [CALCULATED],
    "ck_coverages_confirmed_has_note": [
        {
            **_exact("ends", D2),
            "end_basis": "provider_confirmed",
            "basis_note": "Confirmed in writing.",
        }
    ],
    "ck_coverages_duration_positive": [{"duration_months": 12}],
    "ck_coverages_ends_not_before_start": [
        {**_exact("starts", D1), **_exact("ends", D2), "end_basis": "recorded"}
    ],
    "ck_disposals_proceeds_currency_code": [PROCEEDS_REF],
    "ck_disposals_proceeds_non_negative": [PROCEEDS_REF],
    "ck_disposals_proceeds_pair": [PROCEEDS],
    "ck_disposals_proceeds_ref_in_another_currency": [PROCEEDS_REF],
    "ck_disposals_proceeds_ref_needs_amount": [PROCEEDS_REF],
    "ck_disposals_proceeds_ref_pair": [PROCEEDS_REF],
    "ck_disposals_proceeds_ref_zero_when_proceeds_zero": [PROCEEDS_REF, PROCEEDS_ZERO],
    "ck_events_condition_change_shape": [
        {"type": "condition_changed", "notes": None, "to_condition": "failed"}
    ],
    "ck_events_condition_fields_only_on_condition_change": [
        {
            "type": "condition_changed",
            "notes": None,
            "from_condition": "working",
            "to_condition": "failed",
        }
    ],
    "ck_events_disposition_with_disposal": [
        {"type": "stage_changed", "notes": None, "to_stage": "disposed", "to_disposition": "sold"}
    ],
    "ck_events_note_has_text": [{}],
    "ck_events_section_change_shape": [_section_change],
    "ck_events_stage_change_shape": [
        {"type": "stage_changed", "notes": None, "to_stage": "in_service"}
    ],
    "ck_events_stage_fields_only_on_stage_change": [
        {
            "type": "stage_changed",
            "notes": None,
            "from_stage": "in_service",
            "to_stage": "disposed",
            "to_disposition": "sold",
        }
    ],
    "ck_events_system_is_another_item": [_another_item],
    "ck_external_references_one_target": _targets("external_references", REFERENCE_TARGETS),
    "ck_fields_options_for_select": [{"data_type": "select", "options": ["one"]}],
    "ck_fields_options_is_a_list": [{"data_type": "select", "options": ["one"]}],
    "ck_fields_unit_for_number": [{"data_type": "number", "unit": "TB"}],
    "ck_installations_closed_by_another_event": [closed("installations")],
    "ck_items_assembly_has_no_identity": [_product_and_serial],
    "ck_items_disposition_matches_stage": [{"stage": "disposed", "disposition": "sold"}],
    "ck_links_closed_by_another_event": [closed("links")],
    "ck_links_ports_by_type": [_ports],
    "ck_oidc_login_reference_currency_code": [{"reference_currency": "EUR"}],
    "ck_ownerships_closed_by_another_event": [closed("ownerships")],
    "ck_placements_closed_by_another_event": [closed("placements")],
    "ck_places_not_own_parent": [_place_parent],
    "ck_principal_login_name_lowercase": [{}],
    "ck_principal_oidc_identity_whole": [
        {"oidc_issuer": "https://id.example.com", "oidc_subject": "subject-1"}
    ],
    "ck_product_field_values_one_value": [
        {"data_type": "number"},
        {"data_type": "yes_no"},
        {"data_type": "date"},
    ],
    "ck_product_field_values_unit_with_number": [{"data_type": "number", "value_unit": "TB"}],
    "ck_product_field_values_value_matches_type": [
        {"data_type": "number"},
        {"data_type": "yes_no"},
        {"data_type": "date"},
    ],
    "ck_role_periods_closed_by_another_event": [closed("role_periods")],
    "ck_support_periods_closed_by_another_event": [closed("support_periods")],
    # The default valid row holds a currency; its null is an unclaimed tenant's (#58).
    "ck_tenant_settings_reference_currency_code": [{"reference_currency": "EUR"}],
}


def _pairs() -> dict[tuple[str, str], dict[str, Any]]:
    """`(table, column)` -> what goes null, or back to unknown, with the column: the
    other half of a pair the document says travel together, and the rest of a dated
    fact. A probe applies these unless the check under test compares the partner."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for fact in doc.dated_facts():
        unknown = {fact.lower: None, fact.upper: None, fact.precision: "unknown"}
        if (fact.table, fact.base) == ("coverages", "ends"):
            unknown["end_basis"] = None
        out[(fact.table, fact.lower)] = unknown
        out[(fact.table, fact.upper)] = unknown
    for table in ("acquisition_lines", "case_costs"):
        out[(table, "amount_minor")] = {"ref_minor": None, "ref_currency": None}
        out[(table, "ref_minor")] = {"ref_currency": None}
        out[(table, "ref_currency")] = {"ref_minor": None}
    proceeds = (
        "proceeds_minor",
        "proceeds_currency",
        "proceeds_ref_minor",
        "proceeds_ref_currency",
    )
    out[("disposals", "proceeds_minor")] = dict.fromkeys(proceeds)
    out[("disposals", "proceeds_currency")] = dict.fromkeys(proceeds)
    out[("disposals", "proceeds_ref_minor")] = {"proceeds_ref_currency": None}
    out[("disposals", "proceeds_ref_currency")] = {"proceeds_ref_minor": None}
    out[("audit_log", "changeset_id")] = {"changeset_status": None}
    out[("audit_log", "changeset_status")] = {"changeset_id": None}
    out[("alert_states", "subject_id")] = {"subject_type": None}
    out[("alert_states", "subject_type")] = {"subject_id": None}
    out[("alert_states", "acknowledged_at")] = {"acknowledged_by_principal_id": None}
    out[("alert_states", "acknowledged_by_principal_id")] = {"acknowledged_at": None}
    out[("principal", "oidc_issuer")] = {"oidc_subject": None}
    out[("principal", "oidc_subject")] = {"oidc_issuer": None}
    return out


PARTNERS = _pairs()

#: Where nulling a column needs something else to stay valid, for this check only:
#: a secondary user with no person is still someone's, so it has a place.
EXTRA: dict[tuple[str, str], Overrides] = {
    ("ck_assignments_secondary_is_a_person", "person_id"): _secondary_place,
    # A write with no principal names no credential either (`ck_audit_log_who_is_whole`).
    ("ck_audit_log_host_has_no_principal", "principal_id"): {
        "credential_kind": None,
        "credential_id": None,
    },
}

#: Run before a table's probes, inside the test's rolled-back transaction. The default
#: tenant's settings row is seeded, and its tenant is its key, so a probe's row for
#: that tenant needs the seeded one out of the way.
PREPARE = {"tenant_settings": "DELETE FROM tenant_settings"}


# --- what the document says --------------------------------------------------------
def _identifiers(expression: str) -> set[str]:
    return set(re.findall(r"\b[a-z_][a-z0-9_]*\b", re.sub(r"'(?:[^']|'')*'", "''", expression)))


def compared_columns(check: str) -> set[str]:
    """The columns of its table that the document's expression for `check` names."""
    table, expression = doc.checks()[check]
    own = {name for (t, name) in doc.columns() if t == table}
    return _identifiers(expression) & own


def nullable_compared(check: str) -> set[str]:
    table, _ = doc.checks()[check]
    return {c for c in compared_columns(check) if doc.columns()[(table, c)].nullable}


def _shape(fact: doc.DatedFact) -> str:
    """A dated fact's shape check, as Conventions → *Dated facts* states it in words:
    unknown is both dates null, exact is both dates equal, approximate is a range whose
    first date is before its second, and every branch names both dates as not null.
    `test_schema_dated_facts.py` holds the database to the same three shapes."""
    p, lo, hi = fact.precision, fact.lower, fact.upper
    return (
        f"({p} = 'unknown' AND {lo} IS NULL AND {hi} IS NULL)"
        f" OR ({p} = 'exact' AND {lo} IS NOT NULL AND {hi} IS NOT NULL AND {lo} = {hi})"
        f" OR ({p} = 'approximate' AND {lo} IS NOT NULL AND {hi} IS NOT NULL AND {lo} < {hi})"
    )


def _table_predicates(table: str) -> dict[str, str]:
    """Every check the document gives `table` an expression for, each of its dated
    facts' shape checks, and its vocabulary checks, as `IN` lists from Appendix A."""
    out = {name: expression for name, (t, expression) in doc.checks().items() if t == table}
    out.update({f.check: _shape(f) for f in doc.dated_facts() if f.table == table})
    values = doc.vocabularies()
    for (t, column), vocabulary in doc.vocabulary_columns().items():
        if t == table and vocabulary != "token_scope":
            listed = ", ".join(f"'{v}'" for v in values[vocabulary])
            out.setdefault(f"ck_{t}_{column}", f"{column} IN ({listed})")
    return out


# --- the probes --------------------------------------------------------------------
async def _resolve(rows: Rows, overrides: Overrides) -> dict[str, Any]:
    return await overrides(rows) if callable(overrides) else dict(overrides)


async def _outcome(conn, sql: str, params: dict) -> str | None:
    """None if the row is accepted, else the name of the constraint that refused it (or
    its SQLSTATE, for a refusal that names none). Nothing is kept either way."""
    savepoint = await conn.begin_nested()
    try:
        await conn.execute(text(sql), params)
    except DBAPIError as exc:
        await savepoint.rollback()
        cause = exc.orig.__cause__ if exc.orig is not None else None
        if not isinstance(cause, asyncpg.PostgresError):
            raise
        if cause.sqlstate != CHECK:
            return f"{cause.sqlstate} {cause.constraint_name or cause.column_name}"
        return cause.constraint_name
    await savepoint.rollback()
    return None


async def _document_says(conn, rows, table, values, predicates) -> dict[str, bool | None]:
    """Each predicate's value over `values`, in a scratch copy of the table with its
    defaults and none of its checks."""
    await conn.execute(text("DELETE FROM null_probe"))
    sql, params = rows.sql(table, values)
    sql = sql.replace(f"INSERT INTO {table} ", "INSERT INTO null_probe ", 1)
    await conn.execute(text(sql), params)
    names = sorted(predicates)
    select = ", ".join(f"({predicates[name]})" for name in names)
    result = (await conn.execute(text(f"SELECT {select} FROM null_probe"))).one()
    return dict(zip(names, result, strict=True))


CHECKS = sorted(BASES)


@pytest.mark.parametrize("check", CHECKS)
async def test_the_null_case_has_the_outcome_the_documents_expression_gives(check):
    table, _ = doc.checks()[check]
    nullable = nullable_compared(check)
    assert nullable, f"{check} compares no nullable column"
    predicates = _table_predicates(table)
    exercised: set[str] = set()
    spoken: set[str] = set()
    mismatches = []
    async with database() as conn:
        await conn.execute(
            text(f"CREATE TEMP TABLE null_probe (LIKE {table} INCLUDING DEFAULTS) ON COMMIT DROP")
        )
        rows = await Rows.default(conn)
        if table in PREPARE:
            await conn.execute(text(PREPARE[table]))
        for base_overrides in [{}, *BASES[check]]:
            base = await rows.values(table, **await _resolve(rows, base_overrides))
            probes: list[tuple[str, dict[str, Any]]] = [("base", base)]
            filled = sorted(c for c in nullable if base.get(c) is not None)
            for column in filled:
                exercised.add(column)
                probe = {**base, column: None}
                partners = PARTNERS.get((table, column), {})
                probe.update({k: v for k, v in partners.items() if k not in nullable})
                if (check, column) in EXTRA:
                    probe.update(await _resolve(rows, EXTRA[(check, column)]))
                probes.append((f"{column}=null", probe))
                if partners:
                    # The same null with its partner left as it was: the row a check
                    # made total (`COALESCE(…, false)`) exists to refuse first.
                    probes.append((f"{column}=null-alone", {**base, column: None}))
            if len(filled) > 1:
                probe = {**base, **dict.fromkeys(filled)}
                for column in filled:
                    partners = PARTNERS.get((table, column), {})
                    probe.update({k: v for k, v in partners.items() if k not in nullable})
                probes.append(("all=null", probe))
            for label, values in probes:
                says = await _document_says(conn, rows, table, values, predicates)
                false = sorted(name for name, value in says.items() if value is False)
                expected = false[0] if false else None
                actual = await _outcome(conn, *rows.sql(table, values))
                if actual != expected:
                    shown = {c: values.get(c) for c in sorted(nullable)}
                    mismatches.append((label, shown, expected, actual))
                if actual is None or actual == check:
                    spoken |= {c for c in nullable if values.get(c) is None}
    assert mismatches == [], "(probe, its columns, the document's refusal, the database's)"
    assert exercised == nullable, "a nullable column no base gave a value to null"
    assert spoken == nullable, "a nullable column whose null case no probe isolated"


async def test_every_check_that_compares_a_nullable_column_has_probes():
    """`BASES` names exactly the checks, among those a table section gives an expression
    for, that compare a nullable column; with the vocabulary and dated-fact matrices it
    covers every such check in the database. So a new check on a nullable column fails
    here until it has its null case."""
    explicit = {name for name in doc.checks() if nullable_compared(name)}
    vocabulary = {
        f"ck_{t}_{c}" for (t, c) in doc.vocabulary_columns() if doc.columns()[(t, c)].nullable
    }
    shapes = {f.check for f in doc.dated_facts()}
    explicit -= vocabulary
    assert set(BASES) == explicit, "checks on a nullable column with no null probe, or extra"
    async with database() as conn:
        catalog = {
            r[0]
            for r in (
                await conn.execute(
                    text(
                        "SELECT co.conname FROM pg_constraint co "
                        "JOIN pg_namespace n ON n.oid = co.connamespace "
                        "WHERE co.contype = 'c' AND n.nspname = current_schema() "
                        "AND EXISTS (SELECT 1 FROM unnest(co.conkey) k JOIN pg_attribute a "
                        "ON a.attrelid = co.conrelid AND a.attnum = k WHERE NOT a.attnotnull)"
                    )
                )
            ).all()
        }
    assert catalog == explicit | vocabulary | shapes


async def test_each_checks_columns_are_the_ones_its_expression_names():
    """The columns each check reads in the database are the ones the document's
    expression for it names, so the nullable columns above are the check's own."""
    async with database() as conn:
        catalog = {
            r[0]: set(r[1])
            for r in (
                await conn.execute(
                    text(
                        "SELECT co.conname, array(SELECT a.attname FROM unnest(co.conkey) k "
                        "JOIN pg_attribute a ON a.attrelid = co.conrelid AND a.attnum = k) "
                        "FROM pg_constraint co JOIN pg_namespace n ON n.oid = co.connamespace "
                        "WHERE co.contype = 'c' AND n.nspname = current_schema()"
                    )
                )
            ).all()
        }
    wrong = {
        name: (compared_columns(name), catalog.get(name))
        for name in doc.checks()
        if catalog.get(name) != compared_columns(name)
    }
    assert wrong == {}, "(the document's expression, the database's check)"
